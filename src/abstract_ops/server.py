from __future__ import annotations

import os
from typing import Any

from fastmcp import FastMCP
from pydantic import ValidationError

from abstract_ops.cbom_contracts import (
    DEFAULT_EVALUATION_DATE,
    CbomDocument,
    PqcAuditVerdict,
    PqcInvariantViolation,
)
from abstract_ops.cegis import run_policy_cegis
from abstract_ops.contracts import DEFAULT_MAX_ITERS, RuleSetProposal
from abstract_ops.pqc_verifier import verify_cbom_pqc_readiness
from abstract_ops.store import PolicyAuditStore
from abstract_ops.verifier import verify_policy_ruleset

mcp = FastMCP("abstract-ops-auditor")
DB_PATH = os.getenv("AUDIT_DB_PATH", "data/abstract_audit.duckdb")


@mcp.tool()
def audit_policy_ruleset(ruleset_json: dict[str, Any]) -> dict[str, object]:
    """Formally audit a JSON RuleSetProposal with the Z3 SMT solver."""
    proposal = RuleSetProposal.model_validate(ruleset_json)
    verdict = verify_policy_ruleset(proposal)
    store = PolicyAuditStore(DB_PATH)
    try:
        store.record(verdict)
    finally:
        store.close()
    return verdict.model_dump()


@mcp.tool()
async def synthesize_verified_policy(
    specification: str,
    max_iters: int = DEFAULT_MAX_ITERS,
) -> dict[str, object]:
    """Synthesize a conflict-free policy from a spec via CEGIS (Ollama + Z3)."""
    if isinstance(max_iters, bool) or not (1 <= max_iters <= 20):
        raise ValueError(f"max_iters must be between 1 and 20, got {max_iters}")
    res = await run_policy_cegis(
        specification=specification,
        db_path=DB_PATH,
        max_iters=max_iters,
    )
    return {
        "converged": res.converged,
        "iterations": res.iterations,
        "final_verdict": res.final_verdict.model_dump() if res.final_verdict else None,
        "final_ruleset": res.final_ruleset.model_dump() if res.final_ruleset else None,
    }


@mcp.tool()
def abstract_verify_cbom_pqc_readiness(
    cbom_json: dict[str, Any],
) -> dict[str, object]:
    """Read-only Z3 verification of CycloneDX 1.6+ CBOM PQC crypto-agility."""
    try:
        document = CbomDocument.model_validate(cbom_json)
    except ValidationError as exc:
        reasons = [
            f"CBOM schema error: {err.get('msg', 'invalid')}"
            for err in exc.errors()
        ]
        fail_verdict = PqcAuditVerdict(
            status="UNSAT",
            bom_format=str(cbom_json.get("bomFormat", "CycloneDX")),
            spec_version=str(cbom_json.get("specVersion", "1.6")),
            evaluation_date=str(
                cbom_json.get(
                    "evaluation_date",
                    DEFAULT_EVALUATION_DATE.isoformat(),
                )
            ),
            total_components=0,
            compliant_components=0,
            agile_components=0,
            readiness_pct=0.0,
            violations=reasons,
            invariant_violations=[
                PqcInvariantViolation(
                    invariant_id="PQC-SCHEMA",
                    bom_ref="cbom-root",
                    algorithm="schema",
                    reason=reasons[0] if reasons else "Invalid CBOM payload",
                    unsat_core=["inv_pqc_schema_validation"],
                    witness={"error_count": len(reasons)},
                )
            ],
            unsat_cores=[["inv_pqc_schema_validation"]],
            counterexample={"error_count": len(reasons)},
        )
        return fail_verdict.model_dump(mode="json")

    verdict = verify_cbom_pqc_readiness(document)
    return verdict.model_dump(mode="json")


if __name__ == "__main__":
    mcp.run(transport="stdio")
