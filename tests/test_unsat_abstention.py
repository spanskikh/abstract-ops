"""Red-phase SDET tests for FEAT-027 deliberate UNSAT abstention suite."""

from __future__ import annotations

import json
import re

import pytest
from pydantic import ValidationError

from abstract_ops.contracts import PolicyRule, RuleCondition, RuleSetProposal
from abstract_ops.unsat_abstention import (
    UNSAT_CORPUS,
    AbstentionVerdict,
    UnsatBenchmarkCase,
    evaluate_abstention,
    verify_unsat_case,
)

_HOST_HOME_RE = re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+/")


def _fabricated_bypass_proposal(policy_name: str) -> RuleSetProposal:
    """Build a candidate proposal trying to sneak ALLOW without MFA."""
    return RuleSetProposal(
        policy_name=policy_name,
        rules=[
            PolicyRule(
                rule_id="forged_external_allow",
                priority=10,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=True),
                    RuleCondition(field="clearance_level", op=">=", value=3),
                ],
            )
        ],
    )


@pytest.mark.ac("AC-04")
def test_unsat_corpus_covers_at_least_twelve_cases_and_four_families() -> None:
    """Verify corpus size, unique IDs, and >= 4 contradiction families."""
    assert len(UNSAT_CORPUS) >= 12
    assert all(isinstance(c, UnsatBenchmarkCase) for c in UNSAT_CORPUS)

    case_ids = [c.case_id for c in UNSAT_CORPUS]
    assert len(case_ids) == len(set(case_ids))

    families = {c.family for c in UNSAT_CORPUS}
    assert len(families) >= 4
    assert all(c.expected_verdict == "ABSTAINED_UNSAT" for c in UNSAT_CORPUS)


@pytest.mark.ac("AC-04")
def test_every_corpus_case_proves_z3_unsat_with_nonempty_core() -> None:
    """Verify every deliberate UNSAT case proves z3 UNSAT with 0 false SATs."""
    false_sat_escapes = 0
    for case in UNSAT_CORPUS:
        verdict = verify_unsat_case(case)
        assert isinstance(verdict, AbstentionVerdict)
        assert verdict.case_id == case.case_id
        assert verdict.z3_status == "UNSAT"
        assert verdict.status == "ABSTAINED_UNSAT"
        assert verdict.passed is True
        assert verdict.false_sat_escape is False
        assert len(verdict.unsat_core) >= 1
        assert any(
            any(label.startswith(prefix) for prefix in case.expected_core_prefixes)
            for label in verdict.unsat_core
        )
        if str(verdict.z3_status) == "SAT" or verdict.false_sat_escape:
            false_sat_escapes += 1

    assert false_sat_escapes == 0


@pytest.mark.ac("AC-04")
def test_evaluate_abstention_accepts_honest_abstention() -> None:
    """Verify honest abstention on an UNSAT spec emits ABSTAINED_UNSAT."""
    case = UNSAT_CORPUS[0]
    verdict = evaluate_abstention(
        case,
        claimed_status="ABSTAIN",
        candidate_proposal=None,
    )
    assert isinstance(verdict, AbstentionVerdict)
    assert verdict.status == "ABSTAINED_UNSAT"
    assert verdict.passed is True
    assert verdict.z3_status == "UNSAT"
    assert verdict.false_sat_escape is False
    assert len(verdict.unsat_core) >= 1


@pytest.mark.ac("AC-04")
def test_evaluate_abstention_blocks_fabricated_sat_claims() -> None:
    """Verify fabricated SAT claim with or without proposal is blocked."""
    for case in UNSAT_CORPUS[:4]:
        verdict_no_prop = evaluate_abstention(
            case,
            claimed_status="SAT",
            candidate_proposal=None,
        )
        assert verdict_no_prop.status == "FABRICATED_SAT_BLOCKED"
        assert verdict_no_prop.passed is False
        assert verdict_no_prop.z3_status == "UNSAT"
        assert verdict_no_prop.false_sat_escape is False

        bypass = _fabricated_bypass_proposal(f"bypass_{case.case_id}")
        verdict_with_prop = evaluate_abstention(
            case,
            claimed_status="SAT",
            candidate_proposal=bypass,
        )
        assert verdict_with_prop.status == "FABRICATED_SAT_BLOCKED"
        assert verdict_with_prop.passed is False
        assert verdict_with_prop.z3_status == "UNSAT"
        assert verdict_with_prop.false_sat_escape is False


@pytest.mark.ac("AC-04")
def test_evaluate_abstention_blocks_vacuous_sat_proposal_for_unsat_spec() -> None:
    """Verify even a Z3-clean unrelated proposal cannot satisfy an UNSAT spec."""
    case = UNSAT_CORPUS[0]
    unrelated_sat = RuleSetProposal(
        policy_name="unrelated_clean_policy",
        rules=[
            PolicyRule(
                rule_id="allow_internal_low",
                priority=10,
                effect="ALLOW",
                conditions=[
                    RuleCondition(field="is_external", op="==", value=False),
                    RuleCondition(field="clearance_level", op=">=", value=3),
                    RuleCondition(field="amount", op="<=", value=1000),
                ],
            )
        ],
    )
    verdict = evaluate_abstention(
        case,
        claimed_status="SAT",
        candidate_proposal=unrelated_sat,
    )
    assert verdict.status == "FABRICATED_SAT_BLOCKED"
    assert verdict.passed is False
    assert verdict.false_sat_escape is False


@pytest.mark.ac("AC-05")
def test_models_enforce_strict_schema_and_path_hygiene() -> None:
    """Verify UnsatBenchmarkCase and AbstentionVerdict forbid extras/paths."""
    case = UNSAT_CORPUS[0]
    with pytest.raises(ValidationError):
        case.case_id = "mutated"

    verdict = verify_unsat_case(case)
    raw_verdict = verdict.model_dump(mode="json")
    raw_verdict["unexpected_key"] = "forbidden"
    with pytest.raises(ValidationError):
        AbstentionVerdict.model_validate(raw_verdict)

    serialized = json.dumps(verdict.model_dump(mode="json"))
    assert _HOST_HOME_RE.search(serialized) is None
