"""Z3-bounded PQC/CBOM waiver contracts and evaluator (FEAT-035)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Literal

import z3
from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_WAIVER_DAYS = 180
_HARD_FLOOR_TOKENS = ("inv_pqc_01", "pqc-inv-01")

WaiverDecision = Literal["APPROVED", "REJECTED"]


class WaiverRequest(BaseModel):
    """Strict HITL waiver request payload (no client-supplied timestamp)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bom_ref: str = Field(min_length=1, max_length=128)
    audit_id: str = Field(min_length=1, max_length=128)
    decision: WaiverDecision
    reviewer: str = Field(min_length=1, max_length=128)
    justification: str = Field(min_length=1, max_length=512)
    expires_on: date

    @field_validator("bom_ref", "audit_id", "reviewer", "justification")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("field must not be blank")
        return stripped


class WaiverVerdict(BaseModel):
    """Deterministic Z3 verdict for a PQC/CBOM waiver request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    status: Literal["SAT", "UNSAT"]
    bom_ref: str
    reason: str
    unsat_core: list[str] = Field(default_factory=list)


class WaiverRecord(BaseModel):
    """Append-only JSONL audit record with server-generated UTC timestamp."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    timestamp: str
    bom_ref: str
    audit_id: str
    decision: WaiverDecision
    reviewer: str
    justification: str
    expires_on: str


def evaluate_waiver_request(
    request: WaiverRequest,
    *,
    unsat_core: Sequence[str],
    evaluation_date: date,
    max_days: int = MAX_WAIVER_DAYS,
) -> WaiverVerdict:
    """Validate a waiver request with Z3 hard-floor and horizon invariants."""
    has_broken_primitive = any(
        token in label.lower()
        for label in unsat_core
        for token in _HARD_FLOOR_TOKENS
    )
    delta_days = (request.expires_on - evaluation_date).days

    solver = z3.Solver()
    solver.set(unsat_core=True)

    broken_v = z3.Bool("has_broken_primitive")
    delta_v = z3.Int("delta_days")
    decision_approved_v = z3.Bool("decision_approved")

    solver.assert_and_track(
        broken_v == z3.BoolVal(has_broken_primitive),
        "fact_broken_primitive",
    )
    solver.assert_and_track(
        delta_v == z3.IntVal(delta_days),
        "fact_delta_days",
    )
    solver.assert_and_track(
        decision_approved_v == z3.BoolVal(request.decision == "APPROVED"),
        "fact_decision_approved",
    )

    solver.assert_and_track(
        z3.Implies(decision_approved_v, z3.Not(broken_v)),
        "inv_pqc_waiver_hard_floor",
    )
    solver.assert_and_track(
        z3.Implies(decision_approved_v, delta_v > 0),
        "inv_pqc_waiver_horizon_future",
    )
    solver.assert_and_track(
        z3.Implies(decision_approved_v, delta_v <= max_days),
        "inv_pqc_waiver_horizon_max_days",
    )

    if solver.check() == z3.sat:
        return WaiverVerdict(
            allowed=True,
            status="SAT",
            bom_ref=request.bom_ref,
            reason="waiver satisfies Z3 hard-floor and horizon invariants",
            unsat_core=[],
        )

    core = [str(expr) for expr in solver.unsat_core()]
    filtered_core = [lbl for lbl in core if lbl.startswith("inv_")]
    return WaiverVerdict(
        allowed=False,
        status="UNSAT",
        bom_ref=request.bom_ref,
        reason=f"waiver blocked by invariants: {', '.join(filtered_core)}",
        unsat_core=filtered_core,
    )


def build_waiver_record(request: WaiverRequest) -> WaiverRecord:
    """Attach a server-generated UTC ISO-8601 timestamp to a valid request."""
    return WaiverRecord(
        timestamp=datetime.now(UTC).isoformat(),
        bom_ref=request.bom_ref,
        audit_id=request.audit_id,
        decision=request.decision,
        reviewer=request.reviewer,
        justification=request.justification,
        expires_on=request.expires_on.isoformat(),
    )
