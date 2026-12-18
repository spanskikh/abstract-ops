"""Read-only PQC and EU AI Act posture reporting exporter."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field


class ClusterDomainReport(BaseModel):
    """Standardized v1.0.0 cross-cluster domain health and metrics report."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0.0"] = "1.0.0"
    repo: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    generated_at_utc: str = Field(min_length=1)
    status: Literal["OK", "WARN", "ERROR"]
    metrics: dict[str, Any]
    alerts: list[str] = Field(default_factory=list)


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 Z format."""
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_db_path(db_path: Path | str | None) -> Path:
    """Resolve PolicyAuditStore DuckDB path without creating directories."""
    if db_path is not None and str(db_path).strip():
        return Path(db_path).expanduser()
    env_val = os.environ.get("POLICY_AUDIT_DB_PATH", "").strip()
    if env_val:
        return Path(env_val).expanduser()
    return Path("data/policy_audit.duckdb")


def export_pqc_posture_report(
    db_path: Path | str | None = None,
) -> ClusterDomainReport:
    """Export read-only PQC CBOM and EU AI Act posture metrics from DuckDB.

    Args:
        db_path: Optional path to a PolicyAuditStore DuckDB database file.

    Returns:
        Schema-validated ClusterDomainReport (v1.0.0) without mutating or
        creating any DuckDB file on disk.
    """
    ts = _utc_now_iso()
    target = _resolve_db_path(db_path)
    empty_metrics: dict[str, Any] = {
        "total_cbom_components": 0,
        "compliant_components": 0,
        "blocking_components": 0,
        "pqc_readiness_pct": 0.0,
        "components_by_classification": {},
        "policy_audits_total": 0,
        "policy_audits_unsat": 0,
        "cegis_benchmarks_total": 0,
        "eu_ai_act_posture": "NO_DATA",
    }

    if not target.is_file():
        return ClusterDomainReport(
            repo="abstract-ops",
            domain="pqc_eu_ai_act_posture",
            generated_at_utc=ts,
            status="WARN",
            metrics=empty_metrics,
            alerts=["POLICY_AUDIT_DB_MISSING"],
        )

    # INVARIANT: Open strictly read_only=True to preserve zero-mutation parity.
    conn = duckdb.connect(str(target), read_only=True)
    try:
        table_rows = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main'"
        ).fetchall()
        tables = {str(row[0]) for row in table_rows}

        total_cbom = 0
        compliant_n = 0
        blocking_n = 0
        by_class: dict[str, int] = {}
        policy_total = 0
        policy_unsat = 0
        cegis_total = 0

        if "cbom_pqc_audits" in tables:
            c_row = conn.execute(
                "SELECT COUNT(*), "
                "COALESCE(SUM(CASE WHEN status = 'SAT' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN status = 'UNSAT' THEN 1 ELSE 0 END), 0) "
                "FROM cbom_pqc_audits"
            ).fetchone()
            if c_row is not None:
                total_cbom = int(c_row[0])
                compliant_n = int(c_row[1])
                blocking_n = int(c_row[2])
            cls_rows = conn.execute(
                "SELECT classification, COUNT(*) FROM cbom_pqc_audits "
                "GROUP BY classification ORDER BY classification ASC"
            ).fetchall()
            by_class = {str(row[0]): int(row[1]) for row in cls_rows}

        if "policy_audits" in tables:
            p_row = conn.execute(
                "SELECT COUNT(*), "
                "COALESCE(SUM(CASE WHEN status = 'UNSAT' THEN 1 ELSE 0 END), 0) "
                "FROM policy_audits"
            ).fetchone()
            if p_row is not None:
                policy_total = int(p_row[0])
                policy_unsat = int(p_row[1])

        if "cegis_benchmarks" in tables:
            b_row = conn.execute(
                "SELECT COUNT(*) FROM cegis_benchmarks"
            ).fetchone()
            if b_row is not None:
                cegis_total = int(b_row[0])
    finally:
        conn.close()

    readiness_pct = (
        round((100.0 * compliant_n) / total_cbom, 2) if total_cbom else 0.0
    )

    if total_cbom == 0 and policy_total == 0:
        metrics: dict[str, Any] = {
            "total_cbom_components": 0,
            "compliant_components": 0,
            "blocking_components": 0,
            "pqc_readiness_pct": 0.0,
            "components_by_classification": {},
            "policy_audits_total": 0,
            "policy_audits_unsat": 0,
            "cegis_benchmarks_total": cegis_total,
            "eu_ai_act_posture": "NO_DATA",
        }
        return ClusterDomainReport(
            repo="abstract-ops",
            domain="pqc_eu_ai_act_posture",
            generated_at_utc=ts,
            status="WARN",
            metrics=metrics,
            alerts=["POLICY_AUDIT_EMPTY_DB"],
        )

    alerts: list[str] = []
    if blocking_n > 0:
        alerts.append(f"PQC_CRYPTO_DEBT_BLOCKING:{blocking_n}")
    if policy_unsat > 0:
        alerts.append(f"EU_AI_ACT_UNSAT:{policy_unsat}")

    posture = "NON_COMPLIANT" if alerts else "COMPLIANT"
    status: Literal["OK", "WARN", "ERROR"] = "ERROR" if alerts else "OK"

    metrics = {
        "total_cbom_components": total_cbom,
        "compliant_components": compliant_n,
        "blocking_components": blocking_n,
        "pqc_readiness_pct": readiness_pct,
        "components_by_classification": by_class,
        "policy_audits_total": policy_total,
        "policy_audits_unsat": policy_unsat,
        "cegis_benchmarks_total": cegis_total,
        "eu_ai_act_posture": posture,
    }
    return ClusterDomainReport(
        repo="abstract-ops",
        domain="pqc_eu_ai_act_posture",
        generated_at_utc=ts,
        status=status,
        metrics=metrics,
        alerts=alerts,
    )
