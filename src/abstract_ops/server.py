from __future__ import annotations

import os
from typing import Any

from fastmcp import FastMCP

from abstract_ops.cegis import run_policy_cegis
from abstract_ops.contracts import DEFAULT_MAX_ITERS, RuleSetProposal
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


if __name__ == "__main__":
    mcp.run(transport="stdio")
