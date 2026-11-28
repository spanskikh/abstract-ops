from __future__ import annotations

import z3

from abstract_ops.contracts import (
    PolicyAuditVerdict,
    PolicyRule,
    RuleCondition,
    RuleSetProposal,
)


def _build_env() -> dict[str, z3.ExprRef]:
    return {
        "clearance_level": z3.Int("clearance_level"),
        "is_external": z3.Bool("is_external"),
        "amount": z3.Int("amount"),
        "mfa_verified": z3.Bool("mfa_verified"),
    }


def _domain_constraints(env: dict[str, z3.ExprRef]) -> list[z3.BoolRef]:
    clearance = env["clearance_level"]
    amount = env["amount"]
    assert isinstance(clearance, z3.ArithRef)
    assert isinstance(amount, z3.ArithRef)
    return [
        clearance >= 1,
        clearance <= 5,
        amount >= 0,
        amount <= 1_000_000,
    ]


def _compile_condition(cond: RuleCondition, env: dict[str, z3.ExprRef]) -> z3.BoolRef:
    var = env[cond.field]
    if cond.field in ("is_external", "mfa_verified"):
        if not isinstance(cond.value, bool):
            raise ValueError(f"Boolean field '{cond.field}' requires bool, got {cond.value!r}")
        assert isinstance(var, z3.BoolRef)
        if cond.op == "==":
            return var == z3.BoolVal(cond.value)
        if cond.op == "!=":
            return var != z3.BoolVal(cond.value)
        raise ValueError(f"Unsupported operator '{cond.op}' for boolean field '{cond.field}'")

    if isinstance(cond.value, bool) or not isinstance(cond.value, int):
        raise ValueError(f"Integer field '{cond.field}' requires int, got {cond.value!r}")
    assert isinstance(var, z3.ArithRef)
    val = z3.IntVal(cond.value)
    ops: dict[str, z3.BoolRef] = {
        "==": var == val,
        "!=": var != val,
        "<": var < val,
        "<=": var <= val,
        ">": var > val,
        ">=": var >= val,
    }
    return ops[cond.op]


def _compile_rule_clauses(
    rule: PolicyRule,
    env: dict[str, z3.ExprRef],
) -> tuple[z3.BoolRef, list[tuple[str, z3.BoolRef]]]:
    labeled: list[tuple[str, z3.BoolRef]] = []
    for idx, cond in enumerate(rule.conditions):
        label = f"cond:{rule.rule_id}:{idx}:{cond.field}{cond.op}{cond.value}"
        labeled.append((label, _compile_condition(cond, env)))
    expr = z3.And(*[clause for _, clause in labeled])
    return expr, labeled


def _extract_model(
    model: z3.ModelRef,
    env: dict[str, z3.ExprRef],
) -> dict[str, int | bool]:
    out: dict[str, int | bool] = {}
    for name, expr in env.items():
        val = model.evaluate(expr, model_completion=True)
        if z3.is_bool(val):
            out[name] = z3.is_true(val)
        elif z3.is_int_value(val):
            out[name] = val.as_long()
    return out


def _effective_activation(
    expr: z3.BoolRef,
    higher_blockers: list[tuple[PolicyRule, z3.BoolRef]],
) -> z3.BoolRef:
    """Encode priority-ordered activation: cond_i AND NOT OR_{p_k > p_i} cond_k."""
    if not higher_blockers:
        return expr
    higher_any = z3.Or(*[blocker_expr for _, blocker_expr in higher_blockers])
    return z3.And(expr, z3.Not(higher_any))


def _check_intrinsic_reachability(
    domain: list[z3.BoolRef],
    labeled_clauses: list[tuple[str, z3.BoolRef]],
) -> list[str] | None:
    """Return Z3 unsat_core labels if rule conditions contradict domain/each other."""
    solver = z3.Solver()
    for d_idx, d_expr in enumerate(domain):
        solver.assert_and_track(d_expr, f"domain:{d_idx}")
    for label, clause in labeled_clauses:
        solver.assert_and_track(clause, label)
    if solver.check() == z3.sat:
        return None
    return sorted(str(item) for item in solver.unsat_core())


def _check_effective_reachability(
    domain: list[z3.BoolRef],
    rule: PolicyRule,
    expr: z3.BoolRef,
    higher_blockers: list[tuple[PolicyRule, z3.BoolRef]],
) -> list[str] | None:
    """Return Z3 unsat_core labels if higher-priority rules completely shadow rule."""
    solver = z3.Solver()
    for d_idx, d_expr in enumerate(domain):
        solver.assert_and_track(d_expr, f"domain:{d_idx}")
    solver.assert_and_track(expr, f"rule:{rule.rule_id}")
    for blocker_rule, blocker_expr in higher_blockers:
        solver.assert_and_track(z3.Not(blocker_expr), f"block:{blocker_rule.rule_id}")
    if solver.check() == z3.sat:
        return None
    return sorted(str(item) for item in solver.unsat_core())


def _find_witness(
    domain: list[z3.BoolRef],
    expr: z3.BoolRef,
    env: dict[str, z3.ExprRef],
) -> dict[str, int | bool] | None:
    solver = z3.Solver()
    solver.add(*domain, expr)
    if solver.check() == z3.sat:
        return _extract_model(solver.model(), env)
    return None


def verify_policy_ruleset(proposal: RuleSetProposal) -> PolicyAuditVerdict:
    """Formal Z3 policy audit under priority-ordered effective activation semantics."""
    env = _build_env()
    domain = _domain_constraints(env)
    compiled: list[tuple[PolicyRule, z3.BoolRef, list[tuple[str, z3.BoolRef]]]] = []

    try:
        for rule in proposal.rules:
            expr, labeled = _compile_rule_clauses(rule, env)
            compiled.append((rule, expr, labeled))
    except ValueError as exc:
        return PolicyAuditVerdict(
            status="UNSAT",
            policy_name=proposal.policy_name,
            rule_count=len(proposal.rules),
            violations=[f"Type/operator error: {exc}"],
        )

    violations: list[str] = []
    unsat_cores: list[list[str]] = []
    first_ce: dict[str, int | bool] | None = None
    rules_by_id = {rule.rule_id: rule for rule, _, _ in compiled}

    # 1. Intrinsic reachability check with Z3 unsat_core extraction
    intrinsically_reachable: list[tuple[PolicyRule, z3.BoolRef]] = []
    for rule, expr, labeled in compiled:
        core = _check_intrinsic_reachability(domain, labeled)
        if core is not None:
            unsat_cores.append(core)
            violations.append(
                f"Unreachable (dead) rule '{rule.rule_id}': "
                f"contradictory conditions (unsat_core={core})"
            )
        else:
            intrinsically_reachable.append((rule, expr))

    # 2. Priority-ordered effective activation and cross-effect shadowing check
    effective_rules: list[tuple[PolicyRule, z3.BoolRef]] = []
    for idx, (rule, expr) in enumerate(intrinsically_reachable):
        higher = [
            (other_rule, other_expr)
            for k, (other_rule, other_expr) in enumerate(intrinsically_reachable)
            if k != idx and other_rule.priority > rule.priority
        ]
        shadow_core = _check_effective_reachability(domain, rule, expr, higher)
        if shadow_core is not None:
            unsat_cores.append(shadow_core)
            if first_ce is None:
                first_ce = _find_witness(domain, expr, env)
            blockers = [
                lbl.removeprefix("block:") for lbl in shadow_core if lbl.startswith("block:")
            ]
            all_same_effect = bool(blockers) and all(
                rules_by_id[bid].effect == rule.effect for bid in blockers if bid in rules_by_id
            )
            if all_same_effect:
                violations.append(
                    f"Shadowed redundant rule '{rule.rule_id}' "
                    f"(priority={rule.priority}) is completely subsumed by "
                    f"higher-priority rules {blockers} (unsat_core={shadow_core})"
                )
            else:
                violations.append(
                    f"Shadowed unreachable rule '{rule.rule_id}' "
                    f"(priority={rule.priority}, effect={rule.effect}) is intercepted "
                    f"by higher-priority rules {blockers} (unsat_core={shadow_core})"
                )
        else:
            effective_rules.append((rule, _effective_activation(expr, higher)))

    # 3. Pairwise ALLOW vs DENY conflict check on effective activation at equal priority
    for i in range(len(effective_rules)):
        r1, eff1 = effective_rules[i]
        for j in range(i + 1, len(effective_rules)):
            r2, eff2 = effective_rules[j]
            if r1.priority == r2.priority and r1.effect != r2.effect:
                s_conflict = z3.Solver()
                s_conflict.add(*domain, eff1, eff2)
                if s_conflict.check() == z3.sat:
                    ce = _extract_model(s_conflict.model(), env)
                    if first_ce is None:
                        first_ce = ce
                    violations.append(
                        f"Ambiguous conflict at priority={r1.priority} between "
                        f"'{r1.rule_id}' ({r1.effect}) and "
                        f"'{r2.rule_id}' ({r2.effect}) on {ce}"
                    )

    # 4. Security invariant: external user without MFA cannot receive effective ALLOW
    is_ext = env["is_external"]
    mfa_ok = env["mfa_verified"]
    assert isinstance(is_ext, z3.BoolRef) and isinstance(mfa_ok, z3.BoolRef)
    for rule, eff_expr in effective_rules:
        if rule.effect == "ALLOW":
            s_sec = z3.Solver()
            s_sec.add(
                *domain,
                eff_expr,
                is_ext == z3.BoolVal(True),
                mfa_ok == z3.BoolVal(False),
            )
            if s_sec.check() == z3.sat:
                ce = _extract_model(s_sec.model(), env)
                if first_ce is None:
                    first_ce = ce
                violations.append(
                    f"Security invariant violated by '{rule.rule_id}': "
                    f"external user without MFA granted ALLOW on {ce}"
                )

    # 5. Same-priority same-effect subsumption check on effective activation
    for i, (r1, eff1) in enumerate(effective_rules):
        for j, (r2, eff2) in enumerate(effective_rules):
            if i == j or r1.effect != r2.effect or r1.priority != r2.priority:
                continue
            s_sub = z3.Solver()
            for d_idx, d_expr in enumerate(domain):
                s_sub.assert_and_track(d_expr, f"domain:{d_idx}")
            s_sub.assert_and_track(eff2, f"rule:{r2.rule_id}")
            s_sub.assert_and_track(z3.Not(eff1), f"block:{r1.rule_id}")
            if s_sub.check() == z3.unsat:
                # Break symmetry for logically equivalent equal-priority rules
                s_rev = z3.Solver()
                s_rev.add(*domain, eff1, z3.Not(eff2))
                if s_rev.check() == z3.unsat and i > j:
                    continue
                core = sorted(str(item) for item in s_sub.unsat_core())
                unsat_cores.append(core)
                if first_ce is None:
                    first_ce = _find_witness(domain, eff2, env)
                violations.append(
                    f"Shadowed redundant rule '{r2.rule_id}' "
                    f"(priority={r2.priority}) is completely subsumed by "
                    f"'{r1.rule_id}' (priority={r1.priority}, unsat_core={core})"
                )

    if violations:
        return PolicyAuditVerdict(
            status="UNSAT",
            policy_name=proposal.policy_name,
            rule_count=len(proposal.rules),
            violations=violations,
            counterexample=first_ce,
            unsat_cores=unsat_cores,
        )

    return PolicyAuditVerdict(
        status="SAT",
        policy_name=proposal.policy_name,
        rule_count=len(proposal.rules),
    )
