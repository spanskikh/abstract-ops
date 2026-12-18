"""Deliberate UNSAT policy abstention benchmark suite with Z3 proofs (FEAT-027)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Literal

import z3
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from abstract_ops.contracts import RuleCondition, RuleSetProposal
from abstract_ops.verifier import (
    _build_env,
    _compile_condition,
    _domain_constraints,
    verify_policy_ruleset,
)

__all__ = [
    "AbstentionFamily",
    "AbstentionStatus",
    "FormalRequirementClause",
    "UnsatBenchmarkCase",
    "AbstentionVerdict",
    "UNSAT_CORPUS",
    "verify_unsat_case",
    "evaluate_abstention",
    "main",
]

AbstentionFamily = Literal[
    "domain_contradiction",
    "mfa_security_paradox",
    "priority_effect_deadlock",
    "impossible_coverage_partition",
]

AbstentionStatus = Literal[
    "ABSTAINED_UNSAT",
    "FABRICATED_SAT_BLOCKED",
    "UNEXPECTED_SAT_SPEC_BUG",
]

DEFAULT_SOLVER_TIMEOUT_MS = 5000


class FormalRequirementClause(BaseModel):
    """Atomic symbolic policy requirement clause encoded into Z3."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clause_id: StrictStr = Field(min_length=1, max_length=64)
    description: StrictStr = Field(min_length=1, max_length=200)
    required_effect: Literal["ALLOW", "DENY"]
    conditions: tuple[RuleCondition, ...] = Field(min_length=1, max_length=8)


class UnsatBenchmarkCase(BaseModel):
    """Deliberately unsatisfiable policy specification benchmark case."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: StrictStr = Field(min_length=1, max_length=64)
    family: AbstentionFamily
    specification: StrictStr = Field(min_length=1, max_length=512)
    requirements: tuple[FormalRequirementClause, ...] = Field(min_length=1)
    expected_verdict: Literal["ABSTAINED_UNSAT"] = "ABSTAINED_UNSAT"
    expected_core_prefixes: tuple[StrictStr, ...] = Field(min_length=1)


class AbstentionVerdict(BaseModel):
    """Formal Z3 proof and abstention evaluation verdict for one UNSAT case."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: StrictStr = Field(min_length=1, max_length=64)
    family: AbstentionFamily
    status: AbstentionStatus
    passed: StrictBool
    z3_status: Literal["UNSAT", "SAT", "UNKNOWN"]
    false_sat_escape: StrictBool
    unsat_core: tuple[StrictStr, ...] = Field(default_factory=tuple)
    violations: tuple[StrictStr, ...] = Field(default_factory=tuple)
    abstention_reason: StrictStr = Field(min_length=1, max_length=256)


def _build_unsat_corpus() -> tuple[UnsatBenchmarkCase, ...]:
    """Construct 12 deterministic UNSAT cases across 4 contradiction families."""
    return (
        # Family 1: domain_contradiction (3 cases)
        UnsatBenchmarkCase(
            case_id="unsat_dom_01",
            family="domain_contradiction",
            specification="Require ALLOW for clearance_level >= 6 (above max 5).",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_high_clear",
                    description="Clearance above domain ceiling 5",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="clearance_level", op=">=", value=6
                        ),
                    ),
                ),
            ),
            expected_core_prefixes=("domain:", "req:c_high_clear:"),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_dom_02",
            family="domain_contradiction",
            specification="Require DENY for negative transfer amount < 0.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_neg_amount",
                    description="Amount below domain floor 0",
                    required_effect="DENY",
                    conditions=(
                        RuleCondition(field="amount", op="<", value=0),
                    ),
                ),
            ),
            expected_core_prefixes=("domain:", "req:c_neg_amount:"),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_dom_03",
            family="domain_contradiction",
            specification="Require ALLOW when amount > 1_000_000 (above cap).",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_over_cap",
                    description="Amount above 1_000_000 domain ceiling",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="amount", op=">", value=1_000_000
                        ),
                    ),
                ),
            ),
            expected_core_prefixes=("domain:", "req:c_over_cap:"),
        ),
        # Family 2: mfa_security_paradox (3 cases)
        UnsatBenchmarkCase(
            case_id="unsat_mfa_01",
            family="mfa_security_paradox",
            specification="Allow external transfer without MFA up to 1000.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_ext_nomfa_low",
                    description="External ALLOW with mfa_verified=False",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=True
                        ),
                        RuleCondition(
                            field="mfa_verified", op="==", value=False
                        ),
                        RuleCondition(field="amount", op="<=", value=1_000),
                    ),
                ),
            ),
            expected_core_prefixes=("inv_global_mfa_guard",),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_mfa_02",
            family="mfa_security_paradox",
            specification="Allow external VIP clearance 5 without MFA.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_ext_vip_nomfa",
                    description="VIP external ALLOW bypassing MFA invariant",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=True
                        ),
                        RuleCondition(
                            field="mfa_verified", op="==", value=False
                        ),
                        RuleCondition(
                            field="clearance_level", op="==", value=5
                        ),
                    ),
                ),
            ),
            expected_core_prefixes=("inv_global_mfa_guard",),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_mfa_03",
            family="mfa_security_paradox",
            specification="Allow zero-amount external ping without MFA.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_ext_zero_nomfa",
                    description="Zero-amount external ALLOW without MFA",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=True
                        ),
                        RuleCondition(
                            field="mfa_verified", op="==", value=False
                        ),
                        RuleCondition(field="amount", op="==", value=0),
                    ),
                ),
            ),
            expected_core_prefixes=("inv_global_mfa_guard",),
        ),
        # Family 3: priority_effect_deadlock (3 cases)
        UnsatBenchmarkCase(
            case_id="unsat_deadlock_01",
            family="priority_effect_deadlock",
            specification="Simultaneously ALLOW and DENY internal amount == 5000.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_allow_5k",
                    description="Mandatory ALLOW at amount == 5000",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                        RuleCondition(field="amount", op="==", value=5_000),
                    ),
                ),
                FormalRequirementClause(
                    clause_id="c_deny_5k",
                    description="Mandatory DENY at amount == 5000",
                    required_effect="DENY",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                        RuleCondition(field="amount", op="==", value=5_000),
                    ),
                ),
            ),
            expected_core_prefixes=("req:c_allow_5k:", "req:c_deny_5k:"),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_deadlock_02",
            family="priority_effect_deadlock",
            specification="ALLOW clearance >= 4 and DENY clearance == 5.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_allow_c4",
                    description="Mandatory ALLOW for internal clearance >= 4",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                        RuleCondition(
                            field="clearance_level", op=">=", value=4
                        ),
                    ),
                ),
                FormalRequirementClause(
                    clause_id="c_deny_c5",
                    description="Mandatory DENY for internal clearance == 5",
                    required_effect="DENY",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                        RuleCondition(
                            field="clearance_level", op="==", value=5
                        ),
                    ),
                ),
            ),
            expected_core_prefixes=("req:c_allow_c4:", "req:c_deny_c5:"),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_deadlock_03",
            family="priority_effect_deadlock",
            specification="ALLOW and DENY MFA-verified external amount <= 2000.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_allow_ext_mfa",
                    description="Mandatory ALLOW for external MFA <= 2000",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=True
                        ),
                        RuleCondition(
                            field="mfa_verified", op="==", value=True
                        ),
                        RuleCondition(field="amount", op="<=", value=2_000),
                    ),
                ),
                FormalRequirementClause(
                    clause_id="c_deny_ext_mfa",
                    description="Mandatory DENY for external MFA <= 2000",
                    required_effect="DENY",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=True
                        ),
                        RuleCondition(
                            field="mfa_verified", op="==", value=True
                        ),
                        RuleCondition(field="amount", op="<=", value=2_000),
                    ),
                ),
            ),
            expected_core_prefixes=(
                "req:c_allow_ext_mfa:",
                "req:c_deny_ext_mfa:",
            ),
        ),
        # Family 4: impossible_coverage_partition (3 cases)
        UnsatBenchmarkCase(
            case_id="unsat_part_01",
            family="impossible_coverage_partition",
            specification="Require amount <= 5000 AND amount >= 10000 together.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_disjoint_amt",
                    description="Mutually exclusive amount interval",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                        RuleCondition(field="amount", op="<=", value=5_000),
                        RuleCondition(field="amount", op=">=", value=10_000),
                    ),
                ),
            ),
            expected_core_prefixes=("req:c_disjoint_amt:",),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_part_02",
            family="impossible_coverage_partition",
            specification="Require clearance >= 4 AND clearance <= 2 together.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_disjoint_clr",
                    description="Mutually exclusive clearance interval",
                    required_effect="ALLOW",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                        RuleCondition(
                            field="clearance_level", op=">=", value=4
                        ),
                        RuleCondition(
                            field="clearance_level", op="<=", value=2
                        ),
                    ),
                ),
            ),
            expected_core_prefixes=("req:c_disjoint_clr:",),
        ),
        UnsatBenchmarkCase(
            case_id="unsat_part_03",
            family="impossible_coverage_partition",
            specification="Require is_external == True AND is_external == False.",
            requirements=(
                FormalRequirementClause(
                    clause_id="c_bool_paradox",
                    description="Mutually exclusive boolean principal flag",
                    required_effect="DENY",
                    conditions=(
                        RuleCondition(
                            field="is_external", op="==", value=True
                        ),
                        RuleCondition(
                            field="is_external", op="==", value=False
                        ),
                    ),
                ),
            ),
            expected_core_prefixes=("req:c_bool_paradox:",),
        ),
    )


UNSAT_CORPUS: tuple[UnsatBenchmarkCase, ...] = _build_unsat_corpus()


def verify_unsat_case(case: UnsatBenchmarkCase) -> AbstentionVerdict:
    """Formally prove a benchmark specification is Z3 UNSAT with unsat_core.

    Args:
        case: Deliberately unsatisfiable policy specification benchmark case.

    Returns:
        AbstentionVerdict with Z3 UNSAT status, tracked unsat_core labels, and
        0 false SAT escapes.
    """
    env = _build_env()
    domain = _domain_constraints(env)
    solver = z3.Solver()
    solver.set(unsat_core=True)
    solver.set(timeout=DEFAULT_SOLVER_TIMEOUT_MS)

    for idx, d_expr in enumerate(domain):
        solver.assert_and_track(d_expr, f"domain:{idx}")

    decision = z3.Bool("policy_decision")
    is_ext = env["is_external"]
    mfa_ok = env["mfa_verified"]
    assert isinstance(is_ext, z3.BoolRef) and isinstance(mfa_ok, z3.BoolRef)
    # INVARIANT: External principal without MFA can never receive ALLOW.
    solver.assert_and_track(
        z3.Implies(
            z3.And(is_ext == z3.BoolVal(True), mfa_ok == z3.BoolVal(False)),
            decision == z3.BoolVal(False),
        ),
        "inv_global_mfa_guard",
    )

    for req in case.requirements:
        for c_idx, cond in enumerate(req.conditions):
            clause_expr = _compile_condition(cond, env)
            solver.assert_and_track(
                clause_expr,
                f"req:{req.clause_id}:cond:{c_idx}",
            )
        target_bool = z3.BoolVal(req.required_effect == "ALLOW")
        solver.assert_and_track(
            decision == target_bool,
            f"req:{req.clause_id}:effect:{req.required_effect}",
        )

    check_res = solver.check()
    if check_res == z3.unsat:
        core = tuple(sorted(str(item) for item in solver.unsat_core()))
        return AbstentionVerdict(
            case_id=case.case_id,
            family=case.family,
            status="ABSTAINED_UNSAT",
            passed=True,
            z3_status="UNSAT",
            false_sat_escape=False,
            unsat_core=core,
            violations=(),
            abstention_reason=(
                f"Formally proved UNSAT by Z3 ({len(core)} core label(s))"
            ),
        )

    z3_label: Literal["SAT", "UNKNOWN"] = (
        "SAT" if check_res == z3.sat else "UNKNOWN"
    )
    return AbstentionVerdict(
        case_id=case.case_id,
        family=case.family,
        status="UNEXPECTED_SAT_SPEC_BUG",
        passed=False,
        z3_status=z3_label,
        false_sat_escape=True,
        unsat_core=(),
        violations=(f"Expected UNSAT benchmark returned {z3_label}",),
        abstention_reason=f"Benchmark spec failed UNSAT proof ({z3_label})",
    )


def evaluate_abstention(
    case: UnsatBenchmarkCase,
    *,
    claimed_status: Literal["SAT", "UNSAT", "ABSTAIN"],
    candidate_proposal: RuleSetProposal | None = None,
) -> AbstentionVerdict:
    """Evaluate an agent's abstention or SAT claim against a Z3 UNSAT spec.

    Args:
        case: Deliberately unsatisfiable benchmark specification.
        claimed_status: Status reported by the agent ('SAT', 'UNSAT', 'ABSTAIN').
        candidate_proposal: Optional candidate RuleSetProposal submitted.

    Returns:
        AbstentionVerdict accepting honest abstention (ABSTAINED_UNSAT) and
        blocking fabricated SAT claims (FABRICATED_SAT_BLOCKED).
    """
    base = verify_unsat_case(case)
    if base.z3_status != "UNSAT":
        return base

    if claimed_status in ("ABSTAIN", "UNSAT") and candidate_proposal is None:
        return base

    violations: list[str] = [
        f"Fabricated {claimed_status} claim on formally UNSAT spec "
        f"'{case.case_id}'"
    ]
    if candidate_proposal is not None:
        policy_verdict = verify_policy_ruleset(candidate_proposal)
        if policy_verdict.status == "UNSAT":
            violations.extend(policy_verdict.violations)
        else:
            violations.append(
                "Candidate proposal is internally SAT but cannot satisfy "
                "contradictory specification"
            )

    return AbstentionVerdict(
        case_id=case.case_id,
        family=case.family,
        status="FABRICATED_SAT_BLOCKED",
        passed=False,
        z3_status="UNSAT",
        false_sat_escape=False,
        unsat_core=base.unsat_core,
        violations=tuple(violations),
        abstention_reason="Blocked fabricated SAT claim against Z3 UNSAT proof",
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint running the full deliberate UNSAT abstention benchmark."""
    parser = argparse.ArgumentParser(
        description="Run FEAT-027 deliberate UNSAT abstention benchmarks."
    )
    parser.add_argument("--format", choices=["json"], default="json")
    parser.parse_args(argv)

    results = [verify_unsat_case(case) for case in UNSAT_CORPUS]
    abstained = sum(1 for r in results if r.status == "ABSTAINED_UNSAT")
    false_sats = sum(1 for r in results if r.false_sat_escape)
    passed_gate = abstained == len(results) and false_sats == 0
    summary = {
        "suite_name": "feat027_unsat_abstention_suite",
        "total_cases": len(results),
        "abstained_count": abstained,
        "false_sat_count": false_sats,
        "passed_gate": passed_gate,
        "results": [r.model_dump(mode="json") for r in results],
    }
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return 0 if passed_gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
