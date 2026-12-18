from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import ValidationError

from abstract_ops.contracts import (
    DEFAULT_MAX_ITERS,
    POLICY_SYNTHESIS_SYSTEM_PROMPT,
    CegisAttemptRecord,
    PolicyAuditVerdict,
    RuleSetProposal,
)
from abstract_ops.store import PolicyAuditStore
from abstract_ops.verifier import verify_policy_ruleset

DEFAULT_OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")


@dataclass(frozen=True)
class PolicyCegisResult:
    converged: bool
    iterations: int
    final_verdict: PolicyAuditVerdict | None
    final_ruleset: RuleSetProposal | None
    history: list[PolicyAuditVerdict]


def _build_user_prompt(specification: str, feedback: list[str]) -> str:
    """Build deterministic CEGIS user prompt from specification and Z3 feedback."""
    user_prompt = f"Specification:\n{specification}\n"
    if feedback:
        joined = "\n".join(
            f"- Iteration {i + 1}: {msg}" for i, msg in enumerate(feedback)
        )
        user_prompt += f"\nZ3 Formal Counterexamples to fix:\n{joined}\n"
    return user_prompt


async def _request_ruleset_content(
    client: httpx.AsyncClient,
    ollama_url: str,
    model: str,
    user_prompt: str,
    seed: int = 42,
) -> str:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": POLICY_SYNTHESIS_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "format": RuleSetProposal.model_json_schema(),
        "options": {"temperature": 0.0, "seed": seed, "num_ctx": 4096},
    }
    resp = await client.post(f"{ollama_url}/api/chat", json=payload, timeout=120.0)
    resp.raise_for_status()
    content = resp.json()["message"]["content"]
    if not isinstance(content, str):
        raise TypeError(f"Expected string message content, got {type(content).__name__}")
    return content


async def _synthesize_ruleset(
    client: httpx.AsyncClient,
    ollama_url: str,
    model: str,
    specification: str,
    feedback: list[str],
    seed: int = 42,
) -> RuleSetProposal:
    user_prompt = _build_user_prompt(specification, feedback)
    raw_content = await _request_ruleset_content(
        client=client,
        ollama_url=ollama_url,
        model=model,
        user_prompt=user_prompt,
        seed=seed,
    )
    return RuleSetProposal.model_validate_json(raw_content)


async def run_policy_cegis(
    specification: str,
    db_path: str = ":memory:",
    max_iters: int = DEFAULT_MAX_ITERS,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    model: str = DEFAULT_MODEL,
    transport: httpx.AsyncBaseTransport | None = None,
    run_id: str | None = None,
) -> PolicyCegisResult:
    """Run bounded CEGIS policy synthesis and persist audits plus attempt traces."""
    active_run_id = run_id if run_id else uuid.uuid4().hex
    feedback: list[str] = []
    history: list[PolicyAuditVerdict] = []
    last_ruleset: RuleSetProposal | None = None
    store = PolicyAuditStore(db_path)

    try:
        async with httpx.AsyncClient(transport=transport) as client:
            for step in range(max_iters):
                attempt_index = step + 1
                user_prompt = _build_user_prompt(specification, feedback)
                raw_content: str | None = None
                try:
                    raw_content = await _request_ruleset_content(
                        client=client,
                        ollama_url=ollama_url,
                        model=model,
                        user_prompt=user_prompt,
                        seed=42 + step,
                    )
                    ruleset = RuleSetProposal.model_validate_json(raw_content)
                except (
                    ValidationError,
                    json.JSONDecodeError,
                    KeyError,
                    TypeError,
                ) as exc:
                    await asyncio.to_thread(
                        store.record_cegis_attempt,
                        CegisAttemptRecord(
                            run_id=active_run_id,
                            attempt_index=attempt_index,
                            policy_name="unknown",
                            model_name=model,
                            system_prompt=POLICY_SYNTHESIS_SYSTEM_PROMPT,
                            prompt=user_prompt,
                            output_json=raw_content,
                            status="SCHEMA_ERROR",
                            converged=False,
                        ),
                    )
                    feedback.append(f"Schema/JSON error: {exc}")
                    continue

                last_ruleset = ruleset
                verdict = verify_policy_ruleset(ruleset)
                await asyncio.to_thread(store.record, verdict)
                converged = verdict.status == "SAT"
                await asyncio.to_thread(
                    store.record_cegis_attempt,
                    CegisAttemptRecord(
                        run_id=active_run_id,
                        attempt_index=attempt_index,
                        policy_name=ruleset.policy_name,
                        model_name=model,
                        system_prompt=POLICY_SYNTHESIS_SYSTEM_PROMPT,
                        prompt=user_prompt,
                        output_json=raw_content,
                        status=verdict.status,
                        converged=converged,
                    ),
                )
                history.append(verdict)

                if converged:
                    return PolicyCegisResult(
                        converged=True,
                        iterations=attempt_index,
                        final_verdict=verdict,
                        final_ruleset=ruleset,
                        history=history,
                    )

                feedback.append("; ".join(verdict.violations))

        return PolicyCegisResult(
            converged=False,
            iterations=max_iters,
            final_verdict=history[-1] if history else None,
            final_ruleset=last_ruleset,
            history=history,
        )
    finally:
        store.close()


def _build_offline_demo_transport() -> httpx.MockTransport:
    """Deterministic mock transport for standalone offline quickstart demos."""

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_msg = str(body["messages"][-1]["content"])
        if "Z3 Formal Counterexamples to fix:" not in user_msg:
            proposal: dict[str, Any] = {
                "policy_name": "treasury-transfer",
                "rules": [
                    {
                        "rule_id": "allow_internal_ops",
                        "priority": 10,
                        "effect": "ALLOW",
                        "conditions": [
                            {"field": "is_external", "op": "==", "value": False},
                            {"field": "clearance_level", "op": ">=", "value": 3},
                            {"field": "amount", "op": "<=", "value": 50_000},
                        ],
                    },
                    {
                        "rule_id": "allow_external_missing_mfa",
                        "priority": 10,
                        "effect": "ALLOW",
                        "conditions": [
                            {"field": "is_external", "op": "==", "value": True},
                            {"field": "clearance_level", "op": ">=", "value": 4},
                            {"field": "amount", "op": "<=", "value": 10_000},
                        ],
                    },
                    {
                        "rule_id": "deny_high_amount",
                        "priority": 10,
                        "effect": "DENY",
                        "conditions": [
                            {"field": "amount", "op": ">", "value": 50_000},
                        ],
                    },
                ],
            }
        else:
            proposal = {
                "policy_name": "treasury-transfer",
                "rules": [
                    {
                        "rule_id": "allow_internal_ops",
                        "priority": 10,
                        "effect": "ALLOW",
                        "conditions": [
                            {"field": "is_external", "op": "==", "value": False},
                            {"field": "clearance_level", "op": ">=", "value": 3},
                            {"field": "amount", "op": "<=", "value": 50_000},
                        ],
                    },
                    {
                        "rule_id": "allow_external_mfa",
                        "priority": 10,
                        "effect": "ALLOW",
                        "conditions": [
                            {"field": "is_external", "op": "==", "value": True},
                            {"field": "mfa_verified", "op": "==", "value": True},
                            {"field": "clearance_level", "op": ">=", "value": 4},
                            {"field": "amount", "op": "<=", "value": 10_000},
                        ],
                    },
                    {
                        "rule_id": "deny_high_amount",
                        "priority": 10,
                        "effect": "DENY",
                        "conditions": [
                            {"field": "amount", "op": ">", "value": 50_000},
                        ],
                    },
                ],
            }
        return httpx.Response(200, json={"message": {"content": json.dumps(proposal)}})

    return httpx.MockTransport(_handler)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Run CEGIS formal policy synthesis with Z3 verification."
    )
    parser.add_argument(
        "--offline-demo",
        action="store_true",
        help="Run deterministic offline mock-transport demo (no Ollama required).",
    )
    args = parser.parse_args(argv)
    offline = args.offline_demo or os.getenv("OFFLINE_DEMO", "0") == "1"

    spec = (
        "Create policy 'treasury-transfer': "
        "1) Internal users: clearance_level >= 3 and amount <= 50000 -> ALLOW "
        "(priority 10). "
        "2) External users with mfa_verified == true, clearance_level >= 4, "
        "and amount <= 10000 are ALLOWED (priority 10). "
        "3) Any transfer with amount > 50000 is DENIED (priority 10)."
    )
    db = os.getenv("AUDIT_DB_PATH", "data/abstract_audit.duckdb")
    ollama_url = os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL)
    model = os.getenv("OLLAMA_MODEL", DEFAULT_MODEL)
    transport = _build_offline_demo_transport() if offline else None
    mode = "OFFLINE MOCK-TRANSPORT DEMO" if offline else f"LIVE OLLAMA ({model})"
    res = asyncio.run(
        run_policy_cegis(
            spec,
            db_path=db,
            max_iters=DEFAULT_MAX_ITERS,
            ollama_url=ollama_url,
            model=model,
            transport=transport,
        )
    )
    print(f"Mode: {mode}")
    print(f"Converged: {res.converged} in {res.iterations} iteration(s)")
    for idx, verdict in enumerate(res.history, 1):
        print(
            f"  Iter {idx}: status={verdict.status} "
            f"rules={verdict.rule_count} violations={verdict.violations}"
        )


if __name__ == "__main__":
    main()
