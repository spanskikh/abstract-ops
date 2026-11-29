from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

DEFAULT_MAX_ITERS: int = 5

FeatureName = Literal["clearance_level", "is_external", "amount", "mfa_verified"]
CompareOp = Literal["==", "!=", "<", "<=", ">", ">="]


class RuleCondition(BaseModel):
    """Atomic predicate over the input policy evaluation context."""

    field: FeatureName
    op: CompareOp
    value: int | bool


class PolicyRule(BaseModel):
    """Declarative access-control or financial underwriting rule."""

    rule_id: str = Field(min_length=1, max_length=64)
    priority: int = Field(ge=1, le=100, default=10)
    effect: Literal["ALLOW", "DENY"]
    conditions: list[RuleCondition] = Field(min_length=1, max_length=8)


class RuleSetProposal(BaseModel):
    """Candidate policy rule set synthesized by an LLM or submitted for audit."""

    policy_name: str = Field(min_length=1, max_length=64)
    rules: list[PolicyRule] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _ensure_unique_rule_ids(self) -> RuleSetProposal:
        seen: set[str] = set()
        duplicates: list[str] = []
        for rule in self.rules:
            if rule.rule_id in seen and rule.rule_id not in duplicates:
                duplicates.append(rule.rule_id)
            seen.add(rule.rule_id)
        if duplicates:
            joined = ", ".join(duplicates)
            raise ValueError(f"Duplicate rule_id values are not allowed: {joined}")
        return self


class PolicyAuditVerdict(BaseModel):
    """Deterministic Z3 auditor report with concrete counterexamples and unsat cores."""

    status: Literal["SAT", "UNSAT"]
    policy_name: str
    rule_count: int
    violations: list[str] = Field(default_factory=list)
    counterexample: dict[str, int | bool] | None = None
    unsat_cores: list[list[str]] = Field(default_factory=list)
