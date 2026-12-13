"""Formal Z3 Post-Quantum Cryptography (PQC) & Crypto-Agility CBOM Verifier."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence

import z3

from abstract_ops.cbom_contracts import (
    CbomComponent,
    CbomDocument,
    ComponentClassification,
    ComponentPqcAssessment,
    MigrationReadinessRow,
    PqcAuditVerdict,
    PqcInvariantViolation,
)

_BROKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SHA-1", re.compile(r"(?:^|[^A-Z0-9])SHA[-_]?1(?:[^0-9]|$)")),
    ("MD5", re.compile(r"(?:^|[^A-Z0-9])MD5(?:[^A-Z0-9]|$)")),
    ("3DES", re.compile(r"(?:^|[^A-Z0-9])(?:3DES|TDES|DES[-_]?EDE3?)(?:[^A-Z0-9]|$)")),
    ("RC4", re.compile(r"(?:^|[^A-Z0-9])RC4(?:[^A-Z0-9]|$)")),
    ("DES", re.compile(r"(?:^|[^A-Z0-9])DES(?:[^A-Z0-9]|$)")),
)

_PQC_LEVEL_PATTERNS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"ML[-_]?KEM[-_]?1024|KYBER[-_]?1024"), 5),
    (re.compile(r"ML[-_]?KEM[-_]?768|KYBER[-_]?768"), 3),
    (re.compile(r"ML[-_]?KEM[-_]?512|KYBER[-_]?512"), 1),
    (re.compile(r"ML[-_]?DSA[-_]?87|DILITHIUM[-_]?5"), 5),
    (re.compile(r"ML[-_]?DSA[-_]?65|DILITHIUM[-_]?3"), 3),
    (re.compile(r"ML[-_]?DSA[-_]?44|DILITHIUM[-_]?2"), 2),
    (re.compile(r"(?:SLH[-_]?DSA|SPHINCS\+?).*256"), 5),
    (re.compile(r"(?:SLH[-_]?DSA|SPHINCS\+?).*192"), 3),
    (re.compile(r"(?:SLH[-_]?DSA|SPHINCS\+?).*128"), 1),
    (re.compile(r"(?:FN[-_]?DSA|FALCON)[-_]?1024"), 5),
    (re.compile(r"(?:FN[-_]?DSA|FALCON)[-_]?512"), 1),
)

_RSA_BITS_RE = re.compile(r"RSA[^0-9]*(\d{3,4})")
_CLASSICAL_ECC_RE = re.compile(
    r"ECDSA|ECDH|X25519|X448|ED25519|ED448|SECP256|SECP384|P[-_]?256|P[-_]?384"
)
_CLASSICAL_DSA_RE = re.compile(r"(?:^|[^A-Z0-9-])DSA(?:[^A-Z0-9]|$)")


def _collect_tokens(comp: CbomComponent) -> list[str]:
    tokens = [comp.name]
    alg = comp.crypto_properties.algorithm_properties
    if alg.parameter_set_identifier:
        tokens.append(alg.parameter_set_identifier)
    tokens.extend(comp.crypto_properties.hybrid_components)
    return [tok.strip().upper() for tok in tokens if tok.strip()]


def _detect_broken_token(tokens: Sequence[str]) -> str | None:
    for raw in tokens:
        for label, pattern in _BROKEN_PATTERNS:
            if pattern.search(raw):
                return label
    return None


def _detect_pqc_level(tokens: Sequence[str]) -> int | None:
    best: int | None = None
    for raw in tokens:
        for pattern, level in _PQC_LEVEL_PATTERNS:
            if pattern.search(raw):
                best = level if best is None else min(best, level)
    return best


def _detect_rsa_bits(comp: CbomComponent, tokens: Sequence[str]) -> int | None:
    for raw in tokens:
        match = _RSA_BITS_RE.search(raw)
        if match:
            return int(match.group(1))
    if any("RSA" in tok for tok in tokens):
        cls_lvl = comp.crypto_properties.algorithm_properties.classical_security_level
        if cls_lvl is not None and cls_lvl >= 128:
            return 3072
        return 2048
    return None


def _has_classical_asymmetric_leg(tokens: Sequence[str]) -> bool:
    for raw in tokens:
        if "RSA" in raw:
            return True
        if _CLASSICAL_ECC_RE.search(raw):
            return True
        if _CLASSICAL_DSA_RE.search(raw):
            return True
    return False


def _solve_tracked(
    tracked: Sequence[tuple[str, z3.BoolRef]],
) -> list[str] | None:
    """Return sorted Z3 unsat_core labels when tracked constraints are UNSAT."""
    solver = z3.Solver()
    for label, expr in tracked:
        solver.assert_and_track(expr, label)
    if solver.check() == z3.sat:
        return None
    return sorted(str(item) for item in solver.unsat_core())


def compute_readiness_matrix(
    assessments: Sequence[ComponentPqcAssessment],
) -> list[MigrationReadinessRow]:
    """Compute deterministic per-family migration readiness matrix."""
    grouped: dict[str, list[ComponentPqcAssessment]] = defaultdict(list)
    for item in assessments:
        grouped[item.family].append(item)

    rows: list[MigrationReadinessRow] = []
    for family in sorted(grouped):
        items = grouped[family]
        total = len(items)
        compliant = sum(1 for it in items if it.status == "SAT")
        blocking = total - compliant
        pct = round((100.0 * compliant) / total, 2) if total else 0.0
        rows.append(
            MigrationReadinessRow(
                family=family,
                total_components=total,
                compliant_components=compliant,
                blocking_components=blocking,
                readiness_pct=pct,
            )
        )
    return rows


def _verify_single_component(
    comp: CbomComponent,
    doc: CbomDocument,
) -> tuple[ComponentPqcAssessment, list[PqcInvariantViolation]]:
    tokens = _collect_tokens(comp)
    alg = comp.crypto_properties.algorithm_properties
    family = alg.primitive.upper()
    claimed_nist = alg.nist_quantum_security_level
    eval_ord = doc.evaluation_date.toordinal()
    dep_date = comp.crypto_properties.deprecation_date
    has_dep = dep_date is not None
    dep_ord = dep_date.toordinal() if dep_date is not None else 0

    broken_label = _detect_broken_token(tokens)
    pqc_auth_level = _detect_pqc_level(tokens)
    rsa_bits = _detect_rsa_bits(comp, tokens)
    has_classical = _has_classical_asymmetric_leg(tokens)
    is_hybrid = (
        comp.crypto_properties.is_hybrid
        or len(comp.crypto_properties.hybrid_components) >= 2
        or (has_classical and pqc_auth_level is not None)
    )

    comp_violations: list[PqcInvariantViolation] = []

    # PQC-INV-01: Broken primitives (SHA-1, MD5, 3DES, DES, RC4) forbidden
    is_broken_v = z3.Bool("is_broken")
    core_01 = _solve_tracked(
        [
            ("inv_pqc_01_no_broken_primitives", z3.Not(is_broken_v)),
            ("fact_broken_primitive", is_broken_v == z3.BoolVal(broken_label is not None)),
        ]
    )
    if core_01 is not None:
        reason = (
            f"PQC-INV-01 violation on '{comp.bom_ref}' ({comp.name}): "
            f"broken primitive '{broken_label}' is forbidden"
        )
        comp_violations.append(
            PqcInvariantViolation(
                invariant_id="PQC-INV-01",
                bom_ref=comp.bom_ref,
                algorithm=comp.name,
                reason=reason,
                unsat_core=core_01,
                witness={
                    "bom_ref": comp.bom_ref,
                    "broken_primitive": str(broken_label),
                    "is_hybrid": is_hybrid,
                },
            )
        )
        return (
            ComponentPqcAssessment(
                bom_ref=comp.bom_ref,
                algorithm=comp.name,
                family=family,
                classification="BROKEN",
                status="UNSAT",
                nist_quantum_security_level=0,
                agile=False,
                violations=[reason],
            ),
            comp_violations,
        )

    # PQC-INV-04 / PQC-INV-05: Hybrid classical+PQC or pure PQC verification
    if is_hybrid or pqc_auth_level is not None:
        has_pqc_v = z3.Bool("has_pqc_leg")
        has_cls_v = z3.Bool("has_classical_leg")
        if is_hybrid:
            core_05 = _solve_tracked(
                [
                    ("inv_pqc_05_hybrid_requires_pqc", has_pqc_v),
                    ("inv_pqc_05_hybrid_requires_classical", has_cls_v),
                    ("fact_has_pqc_leg", has_pqc_v == z3.BoolVal(pqc_auth_level is not None)),
                    ("fact_has_classical_leg", has_cls_v == z3.BoolVal(has_classical)),
                ]
            )
            if core_05 is not None:
                reason = (
                    f"PQC-INV-05 violation on '{comp.bom_ref}' ({comp.name}): "
                    "hybrid asset requires both classical and PQC legs"
                )
                comp_violations.append(
                    PqcInvariantViolation(
                        invariant_id="PQC-INV-05",
                        bom_ref=comp.bom_ref,
                        algorithm=comp.name,
                        reason=reason,
                        unsat_core=core_05,
                        witness={
                            "bom_ref": comp.bom_ref,
                            "has_classical_leg": has_classical,
                            "has_pqc_leg": pqc_auth_level is not None,
                        },
                    )
                )
                return (
                    ComponentPqcAssessment(
                        bom_ref=comp.bom_ref,
                        algorithm=comp.name,
                        family=family,
                        classification="PQC_UNDERSTRENGTH",
                        status="UNSAT",
                        nist_quantum_security_level=0,
                        agile=False,
                        violations=[reason],
                    ),
                    comp_violations,
                )

        assert pqc_auth_level is not None
        eff_level = (
            min(claimed_nist, pqc_auth_level)
            if claimed_nist is not None
            else pqc_auth_level
        )
        claimed_val = pqc_auth_level if claimed_nist is None else claimed_nist

        claimed_v = z3.Int("claimed_nist_level")
        auth_v = z3.Int("auth_nist_level")
        eff_v = z3.Int("effective_nist_level")
        min_v = z3.Int("policy_min_nist_level")
        core_04 = _solve_tracked(
            [
                ("inv_pqc_04_no_spoofed_nist_level", claimed_v <= auth_v),
                ("inv_pqc_04_min_quantum_level", eff_v >= min_v),
                ("fact_claimed_nist", claimed_v == z3.IntVal(claimed_val)),
                ("fact_auth_nist", auth_v == z3.IntVal(pqc_auth_level)),
                ("fact_effective_nist", eff_v == z3.IntVal(eff_level)),
                ("fact_policy_min", min_v == z3.IntVal(doc.min_nist_quantum_level)),
            ]
        )
        if core_04 is not None:
            reason = (
                f"PQC-INV-04 violation on '{comp.bom_ref}' ({comp.name}): "
                f"NIST level {eff_level} (claimed={claimed_val}, "
                f"auth={pqc_auth_level}) fails floor {doc.min_nist_quantum_level}"
            )
            comp_violations.append(
                PqcInvariantViolation(
                    invariant_id="PQC-INV-04",
                    bom_ref=comp.bom_ref,
                    algorithm=comp.name,
                    reason=reason,
                    unsat_core=core_04,
                    witness={
                        "bom_ref": comp.bom_ref,
                        "claimed_nist_level": claimed_val,
                        "authoritative_nist_level": pqc_auth_level,
                        "min_nist_quantum_level": doc.min_nist_quantum_level,
                    },
                )
            )
            return (
                ComponentPqcAssessment(
                    bom_ref=comp.bom_ref,
                    algorithm=comp.name,
                    family=family,
                    classification="PQC_UNDERSTRENGTH",
                    status="UNSAT",
                    nist_quantum_security_level=eff_level,
                    agile=False,
                    violations=[reason],
                ),
                comp_violations,
            )

        classification: ComponentClassification = (
            "HYBRID_AGILE" if is_hybrid else "PQC_COMPLIANT"
        )
        return (
            ComponentPqcAssessment(
                bom_ref=comp.bom_ref,
                algorithm=comp.name,
                family=family,
                classification=classification,
                status="SAT",
                nist_quantum_security_level=eff_level,
                agile=True,
                violations=[],
            ),
            [],
        )

    # PQC-INV-02: RSA key length >= 3072, cutover date, and no NIST spoofing
    if rsa_bits is not None:
        bits_v = z3.Int("rsa_bits")
        eval_v = z3.Int("eval_ord")
        dep_v = z3.Int("dep_ord")
        has_dep_v = z3.Bool("has_deprecation_date")
        claimed_v = z3.Int("claimed_nist_level")
        claimed_val = 0 if claimed_nist is None else claimed_nist

        core_02 = _solve_tracked(
            [
                ("inv_pqc_02_rsa_min_3072", bits_v >= z3.IntVal(3072)),
                ("inv_pqc_02_rsa_has_cutover", has_dep_v),
                ("inv_pqc_02_rsa_before_cutover", eval_v <= dep_v),
                ("inv_pqc_02_no_spoofed_nist_level", claimed_v <= z3.IntVal(0)),
                ("fact_rsa_bits", bits_v == z3.IntVal(rsa_bits)),
                ("fact_has_dep", has_dep_v == z3.BoolVal(has_dep)),
                ("fact_eval_ord", eval_v == z3.IntVal(eval_ord)),
                ("fact_dep_ord", dep_v == z3.IntVal(dep_ord)),
                ("fact_claimed_nist", claimed_v == z3.IntVal(claimed_val)),
            ]
        )
        if core_02 is not None:
            dep_str = dep_date.isoformat() if dep_date else "NONE"
            reason = (
                f"PQC-INV-02 violation on '{comp.bom_ref}' ({comp.name}): "
                f"bits={rsa_bits}, eval={doc.evaluation_date.isoformat()}, "
                f"cutover={dep_str}, claimed_nist={claimed_val}"
            )
            comp_violations.append(
                PqcInvariantViolation(
                    invariant_id="PQC-INV-02",
                    bom_ref=comp.bom_ref,
                    algorithm=comp.name,
                    reason=reason,
                    unsat_core=core_02,
                    witness={
                        "bom_ref": comp.bom_ref,
                        "rsa_bits": rsa_bits,
                        "evaluation_date": doc.evaluation_date.isoformat(),
                        "deprecation_date": dep_str,
                        "claimed_nist_level": claimed_val,
                    },
                )
            )
            return (
                ComponentPqcAssessment(
                    bom_ref=comp.bom_ref,
                    algorithm=comp.name,
                    family=family,
                    classification="CLASSICAL_EXPIRED",
                    status="UNSAT",
                    nist_quantum_security_level=0,
                    agile=False,
                    violations=[reason],
                ),
                comp_violations,
            )

        return (
            ComponentPqcAssessment(
                bom_ref=comp.bom_ref,
                algorithm=comp.name,
                family=family,
                classification="CLASSICAL_PRE_CUTOVER",
                status="SAT",
                nist_quantum_security_level=0,
                agile=False,
                violations=[],
            ),
            [],
        )

    # PQC-INV-03: Classical ECC / ECDSA / EdDSA / DH cutover & anti-spoofing
    if has_classical:
        eval_v = z3.Int("eval_ord")
        dep_v = z3.Int("dep_ord")
        has_dep_v = z3.Bool("has_deprecation_date")
        claimed_v = z3.Int("claimed_nist_level")
        claimed_val = 0 if claimed_nist is None else claimed_nist

        core_03 = _solve_tracked(
            [
                ("inv_pqc_03_ecc_has_cutover", has_dep_v),
                ("inv_pqc_03_ecc_before_cutover", eval_v <= dep_v),
                ("inv_pqc_03_no_spoofed_nist_level", claimed_v <= z3.IntVal(0)),
                ("fact_has_dep", has_dep_v == z3.BoolVal(has_dep)),
                ("fact_eval_ord", eval_v == z3.IntVal(eval_ord)),
                ("fact_dep_ord", dep_v == z3.IntVal(dep_ord)),
                ("fact_claimed_nist", claimed_v == z3.IntVal(claimed_val)),
            ]
        )
        if core_03 is not None:
            dep_str = dep_date.isoformat() if dep_date else "NONE"
            reason = (
                f"PQC-INV-03 violation on '{comp.bom_ref}' ({comp.name}): "
                f"eval={doc.evaluation_date.isoformat()} past cutover={dep_str}, "
                f"claimed_nist={claimed_val}"
            )
            comp_violations.append(
                PqcInvariantViolation(
                    invariant_id="PQC-INV-03",
                    bom_ref=comp.bom_ref,
                    algorithm=comp.name,
                    reason=reason,
                    unsat_core=core_03,
                    witness={
                        "bom_ref": comp.bom_ref,
                        "evaluation_date": doc.evaluation_date.isoformat(),
                        "deprecation_date": dep_str,
                        "claimed_nist_level": claimed_val,
                    },
                )
            )
            return (
                ComponentPqcAssessment(
                    bom_ref=comp.bom_ref,
                    algorithm=comp.name,
                    family=family,
                    classification="CLASSICAL_EXPIRED",
                    status="UNSAT",
                    nist_quantum_security_level=0,
                    agile=False,
                    violations=[reason],
                ),
                comp_violations,
            )

        return (
            ComponentPqcAssessment(
                bom_ref=comp.bom_ref,
                algorithm=comp.name,
                family=family,
                classification="CLASSICAL_PRE_CUTOVER",
                status="SAT",
                nist_quantum_security_level=0,
                agile=False,
                violations=[],
            ),
            [],
        )

    # Modern non-broken symmetric / hash primitives (e.g., AES-256, SHA-256+)
    eff_sym = 0 if claimed_nist is None else claimed_nist
    return (
        ComponentPqcAssessment(
            bom_ref=comp.bom_ref,
            algorithm=comp.name,
            family=family,
            classification="SYMMETRIC_COMPLIANT",
            status="SAT",
            nist_quantum_security_level=eff_sym,
            agile=True,
            violations=[],
        ),
        [],
    )


def verify_cbom_pqc_readiness(document: CbomDocument) -> PqcAuditVerdict:
    """Formally verify CycloneDX CBOM against Z3 PQC-INV-01..05 policy gates."""
    assessments: list[ComponentPqcAssessment] = []
    invariant_violations: list[PqcInvariantViolation] = []
    violations: list[str] = []
    unsat_cores: list[list[str]] = []
    first_ce: dict[str, int | bool | str] | None = None

    for comp in document.components:
        assessment, inv_v = _verify_single_component(comp, document)
        assessments.append(assessment)
        for item in inv_v:
            invariant_violations.append(item)
            violations.append(item.reason)
            if item.unsat_core:
                unsat_cores.append(item.unsat_core)
            if first_ce is None and item.witness is not None:
                first_ce = item.witness

    total = len(assessments)
    compliant = sum(1 for item in assessments if item.status == "SAT")
    agile = sum(1 for item in assessments if item.agile)
    readiness_pct = round((100.0 * compliant) / total, 2) if total else 0.0
    matrix = compute_readiness_matrix(assessments)

    return PqcAuditVerdict(
        status="UNSAT" if invariant_violations else "SAT",
        bom_format=document.bom_format,
        spec_version=document.spec_version,
        evaluation_date=document.evaluation_date.isoformat(),
        total_components=total,
        compliant_components=compliant,
        agile_components=agile,
        readiness_pct=readiness_pct,
        violations=violations,
        invariant_violations=invariant_violations,
        unsat_cores=unsat_cores,
        counterexample=first_ce,
        assessments=assessments,
        readiness_matrix=matrix,
    )
