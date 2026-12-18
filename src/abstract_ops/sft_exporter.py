"""Clean CEGIS trajectory condensation and deterministic ChatML SFT exporter."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import duckdb
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    model_validator,
)

from abstract_ops.contracts import RuleSetProposal

LeakageCode = Literal[
    "LEAK_COUNTEREXAMPLE",
    "LEAK_SOLVER_DIAGNOSTIC",
    "LEAK_HOST_PATH",
    "LEAK_SECRET",
    "LEAK_STRUCTURAL",
]

_ALLOWED_PROPOSAL_KEYS: frozenset[str] = frozenset({"policy_name", "rules"})
_ALLOWED_RULE_KEYS: frozenset[str] = frozenset(
    {"rule_id", "priority", "effect", "conditions"}
)
_ALLOWED_CONDITION_KEYS: frozenset[str] = frozenset({"field", "op", "value"})

_LEAKAGE_PATTERNS: tuple[tuple[LeakageCode, re.Pattern[str]], ...] = (
    (
        "LEAK_COUNTEREXAMPLE",
        re.compile(r"Z3\s+Formal\s+Counterexamples", re.IGNORECASE),
    ),
    (
        "LEAK_COUNTEREXAMPLE",
        re.compile(r"counterexample(?:_json)?", re.IGNORECASE),
    ),
    (
        "LEAK_SOLVER_DIAGNOSTIC",
        re.compile(r"unsat_cores?\s*=", re.IGNORECASE),
    ),
    (
        "LEAK_SOLVER_DIAGNOSTIC",
        re.compile(r"Security invariant violated", re.IGNORECASE),
    ),
    (
        "LEAK_SOLVER_DIAGNOSTIC",
        re.compile(r"Ambiguous conflict at priority=", re.IGNORECASE),
    ),
    (
        "LEAK_SOLVER_DIAGNOSTIC",
        re.compile(r"Unreachable \(dead\) rule", re.IGNORECASE),
    ),
    (
        "LEAK_SOLVER_DIAGNOSTIC",
        re.compile(r"Shadowed (?:redundant|unreachable) rule", re.IGNORECASE),
    ),
    (
        "LEAK_SOLVER_DIAGNOSTIC",
        re.compile(r"Schema/JSON error:", re.IGNORECASE),
    ),
    (
        "LEAK_HOST_PATH",
        re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+(?:/[^\s\"'`,;)}\]]*)*"),
    ),
    (
        "LEAK_HOST_PATH",
        re.compile(
            r"(?<![A-Za-z0-9._-])/(?:tmp|var/tmp|private/tmp)/[^\s\"'`,;)}\]]+"
        ),
    ),
    (
        "LEAK_HOST_PATH",
        re.compile(
            r"[A-Za-z]:\\{1,2}(?:Users|Windows|Program Files)"
            r"\\{1,2}[^\s\"'`,;)}\]]*"
        ),
    ),
    (
        "LEAK_HOST_PATH",
        re.compile(r"file://[^\s\"'`,;)}\]]+", re.IGNORECASE),
    ),
    (
        "LEAK_SECRET",
        re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    ),
    (
        "LEAK_SECRET",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{16,}\b"),
    ),
    (
        "LEAK_SECRET",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "LEAK_SECRET",
        re.compile(
            r"-{5}BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-{5}"
        ),
    ),
    (
        "LEAK_SECRET",
        re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
        ),
    ),
    (
        "LEAK_STRUCTURAL",
        re.compile(
            r"<\|(?:im_start|im_end|endoftext|system|user|assistant|eot_id)\|>"
        ),
    ),
)

_REDACT_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    pat for _, pat in _LEAKAGE_PATTERNS
)


class ChatMLMessage(BaseModel):
    """Single role-scoped message inside a ChatML SFT record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatMLRecord(BaseModel):
    """Condensed single-turn ChatML training record (2 or 3 messages)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    messages: list[ChatMLMessage] = Field(min_length=2, max_length=3)

    @model_validator(mode="after")
    def _validate_role_sequence(self) -> ChatMLRecord:
        roles = [msg.role for msg in self.messages]
        if roles not in (["user", "assistant"], ["system", "user", "assistant"]):
            raise ValueError(
                "ChatMLRecord roles must be ['user', 'assistant'] or "
                "['system', 'user', 'assistant']"
            )
        return self


class ExportConfig(BaseModel):
    """Strict Pydantic v2 configuration for read-only SFT trajectory export."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    db_path: Path
    output_path: Path
    manifest_path: Path
    include_system_prompt: StrictBool = True
    policy_name: str | None = None
    model_name: str | None = None
    min_iterations: StrictInt | None = Field(default=None, ge=1)
    max_iterations: StrictInt | None = Field(default=None, ge=1)
    run_ids: list[str] | None = None
    batch_size: StrictInt = Field(default=256, ge=1)
    strict_integrity: StrictBool = True
    quarantine_report_path: Path | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> ExportConfig:
        if (
            self.min_iterations is not None
            and self.max_iterations is not None
            and self.min_iterations > self.max_iterations
        ):
            raise ValueError("min_iterations must be <= max_iterations")
        if self.run_ids is not None:
            for item in self.run_ids:
                if not item.strip():
                    raise ValueError("run_ids entries must be non-empty strings")
        return self


class ExportManifest(BaseModel):
    """Deterministic, timestamp-free SHA-256 export integrity manifest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = "1.0"
    output_file: str = Field(min_length=1)
    source_db: str = Field(min_length=1)
    record_count: int = Field(ge=0)
    jsonl_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    filter_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    first_run_id: str | None = None
    last_run_id: str | None = None
    rejected_count: int = Field(default=0, ge=0)
    rejected_reason_counts: dict[str, int] = Field(default_factory=dict)
    include_system_prompt: bool = True
    strict_integrity: bool = True

    @model_validator(mode="after")
    def _validate_basename_hygiene(self) -> ExportManifest:
        for attr in ("output_file", "source_db"):
            value = getattr(self, attr)
            if "/" in value or "\\" in value or Path(value).name != value:
                raise ValueError(f"{attr} must be a basename without separators")
        return self


class LeakageViolation(BaseModel):
    """Redacted description of a detected zero-leakage policy violation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    code: LeakageCode
    field: str
    redacted_excerpt: str


class LeakageViolationError(ValueError):
    """Raised fail-closed when exported records or manifests violate hygiene."""

    def __init__(self, violations: list[LeakageViolation]) -> None:
        self.violations = list(violations)
        summary = "; ".join(
            f"{v.code} (run_id={v.run_id}, field={v.field}: {v.redacted_excerpt})"
            for v in self.violations
        )
        super().__init__(
            f"Export blocked by {len(self.violations)} leakage violation(s): "
            f"{summary}"
        )


class TrajectoryIntegrityError(ValueError):
    """Raised in strict mode when a converged CEGIS trajectory is malformed."""

    def __init__(self, code: str, run_id: str, detail: str) -> None:
        self.code = code
        self.run_id = run_id
        self.detail = detail
        super().__init__(f"{code}: run_id={run_id} ({detail})")


@dataclass(frozen=True)
class _RawAttemptRow:
    run_id: str
    attempt_index: int
    policy_name: str
    model_name: str
    system_prompt: str
    prompt: str
    output_json: str | None
    status: str
    converged: bool


def _canonical_json(payload: Any) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _compute_filter_fingerprint(config: ExportConfig) -> str:
    canonical_filters = {
        "include_system_prompt": config.include_system_prompt,
        "max_iterations": config.max_iterations,
        "min_iterations": config.min_iterations,
        "model_name": config.model_name,
        "policy_name": config.policy_name,
        "run_ids": (
            sorted(set(config.run_ids)) if config.run_ids is not None else None
        ),
        "strict_integrity": config.strict_integrity,
    }
    return hashlib.sha256(_canonical_json(canonical_filters).encode("utf-8")).hexdigest()


def _has_invalid_utf8_or_nul(text: str) -> bool:
    if "\x00" in text:
        return True
    try:
        text.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return True
    return False


def _redact_excerpt(text: str, match: re.Match[str]) -> str:
    # INVARIANT: Matched sensitive span and any adjacent secrets/paths are scrubbed.
    start = max(0, match.start() - 16)
    end = min(len(text), match.end() + 16)
    prefix = text[start : match.start()]
    suffix = text[match.end() : end]
    snippet = f"{prefix}[REDACTED]{suffix}"
    for pattern in _REDACT_PATTERNS:
        snippet = pattern.sub("[REDACTED]", snippet)
    cleaned = " ".join(snippet.split())
    return cleaned[:96] if len(cleaned) > 96 else cleaned


def _scan_text_for_leakage(
    run_id: str,
    field: str,
    text: str,
) -> list[LeakageViolation]:
    found: list[LeakageViolation] = []
    seen_codes: set[LeakageCode] = set()
    for code, pattern in _LEAKAGE_PATTERNS:
        if code in seen_codes:
            continue
        match = pattern.search(text)
        if match is not None:
            seen_codes.add(code)
            found.append(
                LeakageViolation(
                    run_id=run_id,
                    code=code,
                    field=field,
                    redacted_excerpt=_redact_excerpt(text, match),
                )
            )
    return found


def _find_extra_ruleset_keys(raw_obj: dict[str, Any]) -> bool:
    if set(raw_obj.keys()) - _ALLOWED_PROPOSAL_KEYS:
        return True
    rules = raw_obj.get("rules")
    if isinstance(rules, list):
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            if set(rule.keys()) - _ALLOWED_RULE_KEYS:
                return True
            conds = rule.get("conditions")
            if isinstance(conds, list):
                for cond in conds:
                    if isinstance(cond, dict) and (
                        set(cond.keys()) - _ALLOWED_CONDITION_KEYS
                    ):
                        return True
    return False


def _iter_ruleset_strings(proposal: RuleSetProposal) -> Iterator[str]:
    yield proposal.policy_name
    for rule in proposal.rules:
        yield rule.rule_id


def _scan_condensed_record(
    run_id: str,
    include_system_prompt: bool,
    system_prompt: str,
    user_prompt: str,
    raw_output_obj: dict[str, Any],
    proposal: RuleSetProposal,
    canonical_output: str,
) -> list[LeakageViolation]:
    violations: list[LeakageViolation] = []
    if include_system_prompt:
        violations.extend(
            _scan_text_for_leakage(run_id, "system_prompt", system_prompt)
        )
    violations.extend(_scan_text_for_leakage(run_id, "prompt", user_prompt))

    if _find_extra_ruleset_keys(raw_output_obj):
        violations.append(
            LeakageViolation(
                run_id=run_id,
                code="LEAK_STRUCTURAL",
                field="output_json",
                redacted_excerpt="Unexpected extra JSON key(s) in RuleSetProposal",
            )
        )

    output_seen: set[LeakageCode] = {
        v.code for v in violations if v.field == "output_json"
    }
    for candidate_str in (*_iter_ruleset_strings(proposal), canonical_output):
        for item in _scan_text_for_leakage(run_id, "output_json", candidate_str):
            if item.code not in output_seen:
                output_seen.add(item.code)
                violations.append(item)

    return violations


def _write_bytes_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f"{target.name}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _write_quarantine_report(
    quarantine_path: Path,
    violations: list[LeakageViolation],
) -> None:
    payload = {
        "violation_count": len(violations),
        "violations": [v.model_dump(mode="json") for v in violations],
    }
    encoded = _canonical_json(payload).encode("utf-8")
    _write_bytes_atomic(quarantine_path, encoded)


def _stream_converged_run_groups(
    conn: duckdb.DuckDBPyConnection,
    batch_size: int,
    run_ids: list[str] | None,
) -> Iterator[tuple[str, list[_RawAttemptRow]]]:
    tables = {
        str(row[0])
        for row in conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main'"
        ).fetchall()
    }
    if "cegis_attempts" not in tables:
        return

    params: list[object] = []
    run_filter = ""
    if run_ids is not None:
        unique_ids = sorted(set(run_ids))
        if not unique_ids:
            return
        placeholders = ", ".join("?" for _ in unique_ids)
        run_filter = f" AND a.run_id IN ({placeholders})"
        params.extend(unique_ids)

    sql = f"""
    SELECT
        a.run_id,
        a.attempt_index,
        a.policy_name,
        a.model_name,
        a.system_prompt,
        a.prompt,
        a.output_json,
        a.status,
        a.converged
    FROM cegis_attempts AS a
    WHERE a.run_id IN (
        SELECT DISTINCT run_id
        FROM cegis_attempts
        WHERE converged = TRUE
    ){run_filter}
    ORDER BY a.run_id ASC, a.attempt_index ASC
    """
    cursor = conn.execute(sql, params)
    current_run_id: str | None = None
    current_rows: list[_RawAttemptRow] = []

    while True:
        batch = cursor.fetchmany(batch_size)
        if not batch:
            break
        for raw in batch:
            row = _RawAttemptRow(
                run_id=str(raw[0]),
                attempt_index=int(raw[1]),
                policy_name=str(raw[2]),
                model_name=str(raw[3]),
                system_prompt=str(raw[4]),
                prompt=str(raw[5]),
                output_json=None if raw[6] is None else str(raw[6]),
                status=str(raw[7]),
                converged=bool(raw[8]),
            )
            if current_run_id is None:
                current_run_id = row.run_id
                current_rows = [row]
            elif row.run_id == current_run_id:
                current_rows.append(row)
            else:
                yield current_run_id, current_rows
                current_run_id = row.run_id
                current_rows = [row]

    if current_run_id is not None and current_rows:
        yield current_run_id, current_rows


def _matches_filters(
    config: ExportConfig,
    terminal: _RawAttemptRow,
) -> bool:
    if config.policy_name is not None and terminal.policy_name != config.policy_name:
        return False
    if config.model_name is not None and terminal.model_name != config.model_name:
        return False
    if (
        config.min_iterations is not None
        and terminal.attempt_index < config.min_iterations
    ):
        return False
    if (
        config.max_iterations is not None
        and terminal.attempt_index > config.max_iterations
    ):
        return False
    return True


def _validate_and_condense_run(
    run_id: str,
    rows: list[_RawAttemptRow],
    config: ExportConfig,
) -> tuple[
    ChatMLRecord | None,
    list[LeakageViolation],
    tuple[str, str] | None,
]:
    """Validate trajectory integrity, apply filters, and condense one run.

    Returns:
        Tuple of (record_or_none, leakage_violations, integrity_error_or_none).
    """
    converged_rows = [r for r in rows if r.converged]
    attempt_indices = [r.attempt_index for r in rows]
    if len(converged_rows) != 1 or len(attempt_indices) != len(set(attempt_indices)):
        return (
            None,
            [],
            ("DUPLICATE_RUN_ID", "Multiple converged rows or duplicate attempts"),
        )

    terminal = converged_rows[0]
    if not _matches_filters(config, terminal):
        return None, [], None

    if terminal.status != "SAT":
        return (
            None,
            [],
            (
                "CONVERGED_NON_SAT_CONFLICT",
                f"Converged attempt has status={terminal.status}",
            ),
        )

    attempt_1 = next((r for r in rows if r.attempt_index == 1), None)
    if attempt_1 is None:
        return (
            None,
            [],
            ("INCOMPLETE_PAIR_MISSING_ATTEMPT_1", "Missing attempt_index=1"),
        )

    if terminal.output_json is None:
        return (
            None,
            [],
            (
                "INCOMPLETE_PAIR_MISSING_TERMINAL_OUTPUT",
                "Terminal converged attempt has NULL output_json",
            ),
        )

    if terminal.output_json.strip() == "":
        return (
            None,
            [],
            ("EMPTY_OUTPUT", "Terminal converged attempt has blank output_json"),
        )

    text_fields = [
        run_id,
        terminal.policy_name,
        terminal.model_name,
        attempt_1.prompt,
        attempt_1.system_prompt,
        terminal.output_json,
    ]
    if any(_has_invalid_utf8_or_nul(item) for item in text_fields):
        return (
            None,
            [],
            ("INVALID_UTF8", "NUL byte or invalid UTF-8 sequence in trajectory"),
        )

    try:
        raw_output_obj = json.loads(terminal.output_json)
    except json.JSONDecodeError as exc:
        return (
            None,
            [],
            ("INVALID_RULESET_JSON", f"Malformed JSON payload: {exc.msg}"),
        )

    if not isinstance(raw_output_obj, dict):
        return (
            None,
            [],
            ("INVALID_RULESET_JSON", "Terminal output_json must be a JSON object"),
        )

    try:
        proposal = RuleSetProposal.model_validate(raw_output_obj)
    except ValidationError:
        return (
            None,
            [],
            ("INVALID_RULESET_JSON", "Terminal output failed RuleSetProposal schema"),
        )

    canonical_output = _canonical_json(proposal.model_dump(mode="json"))
    violations = _scan_condensed_record(
        run_id=run_id,
        include_system_prompt=config.include_system_prompt,
        system_prompt=attempt_1.system_prompt,
        user_prompt=attempt_1.prompt,
        raw_output_obj=raw_output_obj,
        proposal=proposal,
        canonical_output=canonical_output,
    )
    if violations:
        return None, violations, None

    messages: list[ChatMLMessage] = []
    if config.include_system_prompt:
        messages.append(
            ChatMLMessage(role="system", content=attempt_1.system_prompt)
        )
    messages.append(ChatMLMessage(role="user", content=attempt_1.prompt))
    messages.append(ChatMLMessage(role="assistant", content=canonical_output))
    return ChatMLRecord(messages=messages), [], None


def export_sft_dataset(config: ExportConfig) -> ExportManifest:
    """Stream converged CEGIS trajectories into ChatML JSONL + SHA-256 manifest.

    Args:
        config: Validated ``ExportConfig`` specifying source DuckDB, target
            JSONL/manifest paths, filters, batch size, and integrity mode.

    Returns:
        Deterministic ``ExportManifest`` describing the atomically written
        JSONL dataset.

    Raises:
        FileNotFoundError: If ``config.db_path`` does not exist (never creates
            the database file).
        TrajectoryIntegrityError: If ``strict_integrity=True`` and any
            converged run fails trajectory integrity checks.
        LeakageViolationError: If any record or manifest triggers the
            fail-closed zero-leakage scanner.
    """
    if not config.db_path.is_file():
        raise FileNotFoundError(
            f"Source DuckDB file does not exist: {config.db_path.name}"
        )

    config.output_path.parent.mkdir(parents=True, exist_ok=True)
    config.manifest_path.parent.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    tmp_jsonl = config.output_path.parent / f"{config.output_path.name}.tmp.{pid}"
    tmp_manifest = (
        config.manifest_path.parent / f"{config.manifest_path.name}.tmp.{pid}"
    )

    hasher = hashlib.sha256()
    record_count = 0
    first_run_id: str | None = None
    last_run_id: str | None = None
    rejected_count = 0
    rejected_reasons: dict[str, int] = {}
    all_violations: list[LeakageViolation] = []

    conn = duckdb.connect(str(config.db_path), read_only=True)
    try:
        with open(tmp_jsonl, "wb") as out_fh:
            for run_id, rows in _stream_converged_run_groups(
                conn=conn,
                batch_size=config.batch_size,
                run_ids=config.run_ids,
            ):
                record, violations, integrity_err = _validate_and_condense_run(
                    run_id=run_id,
                    rows=rows,
                    config=config,
                )
                if integrity_err is not None:
                    code, detail = integrity_err
                    if config.strict_integrity:
                        raise TrajectoryIntegrityError(code, run_id, detail)
                    rejected_count += 1
                    rejected_reasons[code] = rejected_reasons.get(code, 0) + 1
                    continue

                if violations:
                    all_violations.extend(violations)
                    continue

                if record is None:
                    continue

                if not all_violations:
                    line_bytes = (
                        _canonical_json(record.model_dump(mode="json")) + "\n"
                    ).encode("utf-8")
                    hasher.update(line_bytes)
                    out_fh.write(line_bytes)
                    if first_run_id is None:
                        first_run_id = run_id
                    last_run_id = run_id
                    record_count += 1

            out_fh.flush()
            os.fsync(out_fh.fileno())

        if all_violations:
            if config.quarantine_report_path is not None:
                _write_quarantine_report(
                    config.quarantine_report_path,
                    all_violations,
                )
            raise LeakageViolationError(all_violations)

        manifest = ExportManifest(
            output_file=config.output_path.name,
            source_db=config.db_path.name,
            record_count=record_count,
            jsonl_sha256=hasher.hexdigest(),
            filter_fingerprint=_compute_filter_fingerprint(config),
            first_run_id=first_run_id,
            last_run_id=last_run_id,
            rejected_count=rejected_count,
            rejected_reason_counts=dict(sorted(rejected_reasons.items())),
            include_system_prompt=config.include_system_prompt,
            strict_integrity=config.strict_integrity,
        )
        manifest_text = _canonical_json(manifest.model_dump(mode="json"))
        manifest_leaks = _scan_text_for_leakage(
            "manifest",
            "manifest",
            manifest_text,
        )
        if manifest_leaks:
            if config.quarantine_report_path is not None:
                _write_quarantine_report(
                    config.quarantine_report_path,
                    manifest_leaks,
                )
            raise LeakageViolationError(manifest_leaks)

        with open(tmp_manifest, "wb") as man_fh:
            man_fh.write(manifest_text.encode("utf-8"))
            man_fh.flush()
            os.fsync(man_fh.fileno())

        # INVARIANT: Promote dataset before manifest; cleanup on any failure.
        os.replace(tmp_jsonl, config.output_path)
        os.replace(tmp_manifest, config.manifest_path)
        return manifest
    except BaseException:
        tmp_jsonl.unlink(missing_ok=True)
        tmp_manifest.unlink(missing_ok=True)
        raise
    finally:
        conn.close()


def verify_export_manifest(manifest_path: Path) -> ExportManifest:
    """Verify a JSONL export against its SHA-256 ``ExportManifest``.

    Args:
        manifest_path: Path to the ``*.manifest.json`` file.

    Returns:
        The verified ``ExportManifest``.

    Raises:
        FileNotFoundError: If the manifest or referenced JSONL file is missing.
        ValueError: If manifest schema, hygiene, SHA-256 digest, or record
            count verification fails.
    """
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Manifest file does not exist: {manifest_path.name}"
        )

    raw_manifest = manifest_path.read_text(encoding="utf-8")
    manifest_leaks = _scan_text_for_leakage("manifest", "manifest", raw_manifest)
    if manifest_leaks:
        raise LeakageViolationError(manifest_leaks)

    manifest = ExportManifest.model_validate_json(raw_manifest)
    jsonl_path = manifest_path.parent / manifest.output_file
    if not jsonl_path.is_file():
        raise FileNotFoundError(
            f"Referenced JSONL file does not exist: {manifest.output_file}"
        )

    hasher = hashlib.sha256()
    actual_records = 0
    with open(jsonl_path, "rb") as fh:
        for raw_line in fh:
            hasher.update(raw_line)
            decoded = raw_line.decode("utf-8")
            stripped = decoded.rstrip("\r\n")
            if not stripped:
                raise ValueError("Unexpected blank line in exported JSONL file")
            ChatMLRecord.model_validate_json(stripped)
            actual_records += 1

    actual_sha256 = hasher.hexdigest()
    if actual_sha256 != manifest.jsonl_sha256:
        raise ValueError(
            "JSONL SHA-256 mismatch: "
            f"expected {manifest.jsonl_sha256}, got {actual_sha256}"
        )
    if actual_records != manifest.record_count:
        raise ValueError(
            "JSONL record_count mismatch: "
            f"expected {manifest.record_count}, got {actual_records}"
        )
    return manifest


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Condense converged CEGIS trajectories from DuckDB into "
            "deterministic ChatML JSONL + SHA-256 manifest."
        )
    )
    parser.add_argument(
        "--verify-manifest",
        type=Path,
        default=None,
        help="Verify an existing manifest.json and its JSONL SHA-256 digest.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Path to read-only DuckDB audit database.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Target ChatML JSONL output path.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Target SHA-256 manifest JSON output path.",
    )
    parser.add_argument(
        "--no-system-prompt",
        action="store_true",
        help="Omit system message and export user/assistant pairs only.",
    )
    parser.add_argument("--policy-name", type=str, default=None)
    parser.add_argument("--model-name", type=str, default=None)
    parser.add_argument("--min-iterations", type=int, default=None)
    parser.add_argument("--max-iterations", type=int, default=None)
    parser.add_argument(
        "--run-id",
        dest="run_ids",
        action="append",
        default=None,
        help="Filter to specific run_id (repeatable).",
    )
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument(
        "--lenient",
        action="store_true",
        help="Skip malformed converged runs instead of aborting.",
    )
    parser.add_argument(
        "--quarantine-report",
        type=Path,
        default=None,
        help="Optional path for redacted JSON leakage quarantine report.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for exporting or verifying CEGIS SFT datasets."""
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    try:
        if args.verify_manifest is not None:
            manifest = verify_export_manifest(args.verify_manifest)
            print(
                f"OK: verified {manifest.output_file} "
                f"({manifest.record_count} records, "
                f"sha256={manifest.jsonl_sha256[:12]}...)"
            )
            return 0

        if args.db_path is None or args.output is None:
            parser.error(
                "--db-path and --output are required unless "
                "--verify-manifest is specified"
            )

        manifest_path = (
            args.manifest
            if args.manifest is not None
            else args.output.with_suffix(".manifest.json")
        )
        config = ExportConfig(
            db_path=args.db_path,
            output_path=args.output,
            manifest_path=manifest_path,
            include_system_prompt=not args.no_system_prompt,
            policy_name=args.policy_name,
            model_name=args.model_name,
            min_iterations=args.min_iterations,
            max_iterations=args.max_iterations,
            run_ids=args.run_ids,
            batch_size=args.batch_size,
            strict_integrity=not args.lenient,
            quarantine_report_path=args.quarantine_report,
        )
        manifest = export_sft_dataset(config)
        print(
            f"Exported {manifest.record_count} record(s) to "
            f"{manifest.output_file} (sha256={manifest.jsonl_sha256[:12]}...)"
        )
        return 0
    except (
        FileNotFoundError,
        LeakageViolationError,
        TrajectoryIntegrityError,
        ValidationError,
        ValueError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
