from __future__ import annotations

import inspect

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
