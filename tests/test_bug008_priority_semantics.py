from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from abstract_ops import cegis, contracts, server
from abstract_ops.contracts import PolicyRule, RuleCondition, RuleSetProposal
from abstract_ops.verifier import verify_policy_ruleset


def test_unequal_priority_allow_shadows_lower_deny() -> None:
    """BUG-008(a): higher-priority ALLOW completely overrides lower-priority DENY."""
    ruleset = RuleSetProposal(
        policy_name="unequal-priority-shadow",
        rules=[
            PolicyRule(
                rule_id="allow_broad_internal",
                priority=50,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=False),
                    RuleCondition(field="clearance_level", op=">=", value=2),
                ],
            ),
            PolicyRule(
                rule_id="deny_high_amount_internal",
                priority=10,
                effect="DENY",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=False),
                    RuleCondition(field="clearance_level", op=">=", value=3),
                    RuleCondition(field="amount", op=">", value=50_000),
                ],
            ),
        ],
    )
    verdict = verify_policy_ruleset(ruleset)
    assert verdict.status == "UNSAT"
    assert verdict.counterexample is not None
    assert any("deny_high_amount_internal" in v for v in verdict.violations)
    assert any("allow_broad_internal" in v for v in verdict.violations)
    assert verdict.unsat_cores
    assert any(any("allow_broad_internal" in lbl for lbl in core) for core in verdict.unsat_cores)


def test_high_priority_deny_guards_lower_allow_mfa_invariant() -> None:
    """BUG-008(a): higher-priority DENY enforces MFA guardrail for lower ALLOW."""
    ruleset = RuleSetProposal(
        policy_name="priority-guarded-mfa",
        rules=[
            PolicyRule(
                rule_id="deny_ext_without_mfa",
                priority=50,
                effect="DENY",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=True),
                    RuleCondition(field="mfa_verified", op="==", value=False),
                ],
            ),
            PolicyRule(
                rule_id="allow_cleared_users",
                priority=10,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="clearance_level", op=">=", value=3),
                ],
            ),
        ],
    )
    verdict = verify_policy_ruleset(ruleset)
    assert verdict.status == "SAT", f"Unexpected violations: {verdict.violations}"


def test_unguarded_priority_precedence_high_allow_bypasses_low_deny() -> None:
    """BUG-008(a): inverted priorities let high ALLOW bypass low MFA DENY."""
    ruleset = RuleSetProposal(
        policy_name="inverted-priority-mfa-bypass",
        rules=[
            PolicyRule(
                rule_id="allow_cleared_users",
                priority=50,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="clearance_level", op=">=", value=3),
                ],
            ),
            PolicyRule(
                rule_id="deny_ext_without_mfa",
                priority=10,
                effect="DENY",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=True),
                    RuleCondition(field="mfa_verified", op="==", value=False),
                ],
            ),
        ],
    )
    verdict = verify_policy_ruleset(ruleset)
    assert verdict.status == "UNSAT"
    assert verdict.counterexample is not None
    assert verdict.counterexample["is_external"] is True
    assert verdict.counterexample["mfa_verified"] is False


def test_intermediate_opposite_effect_rule_shadows_lower_rule() -> None:
    """BUG-008(b): intermediate DENY + higher ALLOW partition and shadow low ALLOW."""
    ruleset = RuleSetProposal(
        policy_name="intermediate-opposite-shadow",
        rules=[
            PolicyRule(
                rule_id="allow_small_internal",
                priority=30,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=False),
                    RuleCondition(field="clearance_level", op=">=", value=3),
                    RuleCondition(field="amount", op="<=", value=10_000),
                ],
            ),
            PolicyRule(
                rule_id="deny_above_ten_k",
                priority=20,
                effect="DENY",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=False),
                    RuleCondition(field="amount", op=">", value=10_000),
                ],
            ),
            PolicyRule(
                rule_id="allow_senior_internal",
                priority=10,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=False),
                    RuleCondition(field="clearance_level", op=">=", value=4),
                ],
            ),
        ],
    )
    verdict = verify_policy_ruleset(ruleset)
    assert verdict.status == "UNSAT"
    assert verdict.counterexample is not None
    assert any("allow_senior_internal" in v for v in verdict.violations)
    flat_core = {lbl for core in verdict.unsat_cores for lbl in core}
    assert any("allow_small_internal" in lbl for lbl in flat_core)
    assert any("deny_above_ten_k" in lbl for lbl in flat_core)


def test_dead_rule_exposes_real_z3_unsat_core() -> None:
    """BUG-008: contradictory rule reports genuine Z3 unsat_core labels."""
    ruleset = RuleSetProposal(
        policy_name="dead-core-check",
        rules=[
            PolicyRule(
                rule_id="impossible_band",
                priority=10,
                effect="DENY",
                conditions=[
                    RuleCondition(field="amount", op=">", value=50_000),
                    RuleCondition(field="amount", op="<", value=10_000),
                ],
            )
        ],
    )
    verdict = verify_policy_ruleset(ruleset)
    assert verdict.status == "UNSAT"
    assert verdict.unsat_cores
    core = verdict.unsat_cores[0]
    assert len(core) >= 2
    assert any("amount>50000" in lbl for lbl in core)
    assert any("amount<10000" in lbl for lbl in core)


def test_max_iters_default_consistent_across_modules() -> None:
    """BUG-008(c): contracts, cegis, and server share the same max_iters default."""
    expected = contracts.DEFAULT_MAX_ITERS
    cegis_default = inspect.signature(cegis.run_policy_cegis).parameters["max_iters"].default
    server_fn = getattr(server.synthesize_verified_policy, "fn", server.synthesize_verified_policy)
    server_default = inspect.signature(server_fn).parameters["max_iters"].default

    assert expected == cegis_default == server_default
    main_src = inspect.getsource(cegis.main)
    assert "max_iters=4" not in main_src


def test_duplicate_rule_id_rejected_before_z3() -> None:
    """BUG-013: duplicate rule_id fails Pydantic validation instead of Z3 crash."""
    payload: dict[str, Any] = {
        "policy_name": "duplicate-id-policy",
        "rules": [
            {
                "rule_id": "dup_rule",
                "priority": 30,
                "effect": "ALLOW",
                "conditions": [
                    {"field": "is_external", "op": "==", "value": False},
                    {"field": "clearance_level", "op": ">=", "value": 3},
                ],
            },
            {
                "rule_id": "dup_rule",
                "priority": 20,
                "effect": "DENY",
                "conditions": [
                    {"field": "amount", "op": ">", "value": 100_000},
                ],
            },
            {
                "rule_id": "lower_rule",
                "priority": 10,
                "effect": "ALLOW",
                "conditions": [
                    {"field": "is_external", "op": "==", "value": False},
                    {"field": "clearance_level", "op": ">=", "value": 4},
                ],
            },
        ],
    }
    with pytest.raises(ValidationError, match="Duplicate rule_id"):
        RuleSetProposal.model_validate(payload)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_iters", [-5, 0, 21, 100])
async def test_synthesize_verified_policy_rejects_out_of_bounds_max_iters(
    bad_iters: int,
) -> None:
    """BUG-013: synthesize_verified_policy enforces 1 <= max_iters <= 20."""
    server_fn = getattr(
        server.synthesize_verified_policy,
        "fn",
        server.synthesize_verified_policy,
    )
    with pytest.raises(ValueError, match="max_iters must be between 1 and 20"):
        await server_fn(specification="Allow internal level 3", max_iters=bad_iters)


@pytest.mark.asyncio
async def test_run_policy_cegis_offloads_store_record_to_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BUG-013: run_policy_cegis offloads DuckDB record() via asyncio.to_thread."""
    recorded_via_thread: list[str] = []
    real_to_thread = asyncio.to_thread

    async def _spy_to_thread(
        func: Callable[..., Any],
        /,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        recorded_via_thread.append(getattr(func, "__name__", str(func)))
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", _spy_to_thread)

    sat_payload = {
        "policy_name": "thread-offload-check",
        "rules": [
            {
                "rule_id": "allow_internal_mfa",
                "priority": 10,
                "effect": "ALLOW",
                "conditions": [
                    {"field": "is_external", "op": "==", "value": False},
                    {"field": "mfa_verified", "op": "==", "value": True},
                ],
            }
        ],
    }

    def _handler(_request: httpx.Request) -> httpx.Response:
        content = RuleSetProposal.model_validate(sat_payload).model_dump_json()
        return httpx.Response(200, json={"message": {"content": content}})

    res = await cegis.run_policy_cegis(
        specification="Allow internal MFA",
        db_path=":memory:",
        max_iters=2,
        transport=httpx.MockTransport(_handler),
    )
    assert res.converged is True
    assert "record" in recorded_via_thread
