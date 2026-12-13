"""SDET suite for CR-044: CycloneDX CBOM & Z3 PQC crypto-agility verification."""

from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError

from abstract_ops.cbom_contracts import (
    CbomComponent,
    CbomDocument,
    CryptoAlgorithmProperties,
    CryptoProperties,
)
from abstract_ops.pqc_verifier import verify_cbom_pqc_readiness
from abstract_ops.store import PolicyAuditStore

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_component(
    *,
    bom_ref: str,
    name: str,
    primitive: str = "kem",
    classical_level: int | None = None,
    nist_level: int | None = None,
    is_hybrid: bool = False,
    hybrid_components: list[str] | None = None,
    deprecation_date: str | None = None,
) -> dict[str, Any]:
    alg_props: dict[str, Any] = {"primitive": primitive}
    if classical_level is not None:
        alg_props["classical_security_level"] = classical_level
    if nist_level is not None:
        alg_props["nist_quantum_security_level"] = nist_level
    crypto_props: dict[str, Any] = {
        "asset_type": "algorithm",
        "algorithm_properties": alg_props,
        "is_hybrid": is_hybrid,
        "hybrid_components": list(hybrid_components or []),
    }
    if deprecation_date is not None:
        crypto_props["deprecation_date"] = deprecation_date
    return {
        "bom_ref": bom_ref,
        "name": name,
        "type": "cryptographic-asset",
        "crypto_properties": crypto_props,
    }


def _make_cbom(
    components: list[dict[str, Any]],
    *,
    evaluation_date: str = "2026-12-13",
    min_nist_quantum_level: int = 3,
) -> dict[str, Any]:
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "evaluation_date": evaluation_date,
        "min_nist_quantum_level": min_nist_quantum_level,
        "components": components,
    }


def _extract_payload(result: CallToolResult) -> dict[str, Any]:
    assert not result.is_error, f"Unexpected MCP error: {result.content}"
    if isinstance(result.structured_content, dict):
        return result.structured_content
    first = result.content[0]
    assert isinstance(first, TextContent)
    parsed = json.loads(first.text)
    assert isinstance(parsed, dict)
    return parsed


# ---------------------------------------------------------------------------
# 1. Pydantic v2 CycloneDX 1.6+ CBOM contract tests
# ---------------------------------------------------------------------------


def test_cbom_pydantic_valid_hybrid_and_pre_cutover_rsa3072() -> None:
    payload = _make_cbom(
        [
            _make_component(
                bom_ref="crypto-kem-hybrid-01",
                name="X25519MLKEM768",
                primitive="kem",
                classical_level=128,
                nist_level=3,
                is_hybrid=True,
                hybrid_components=["X25519", "ML-KEM-768"],
            ),
            _make_component(
                bom_ref="crypto-sig-pqc-01",
                name="ML-DSA-65",
                primitive="signature",
                nist_level=3,
            ),
            _make_component(
                bom_ref="crypto-rsa-pre-01",
                name="RSA-3072",
                primitive="pke",
                classical_level=128,
                nist_level=0,
                deprecation_date="2030-12-31",
            ),
        ]
    )
    doc = CbomDocument.model_validate(payload)
    assert doc.bom_format == "CycloneDX"
    assert doc.spec_version == "1.6"
    assert len(doc.components) == 3
    assert doc.components[0].crypto_properties.is_hybrid is True
    assert doc.components[2].crypto_properties.deprecation_date == date(2030, 12, 31)


def test_cbom_pydantic_rejects_extra_fields() -> None:
    bad_payload = _make_cbom(
        [
            {
                **_make_component(
                    bom_ref="crypto-01",
                    name="ML-DSA-65",
                    primitive="signature",
                    nist_level=3,
                ),
                "unexpected_spoof_field": "bypass",
            }
        ]
    )
    with pytest.raises(ValidationError):
        CbomDocument.model_validate(bad_payload)

    with pytest.raises(ValidationError):
        CbomDocument.model_validate({**_make_cbom([]), "unknown_root": True})


def test_cbom_pydantic_rejects_duplicate_bom_ref() -> None:
    comp_a = _make_component(
        bom_ref="dup-ref-01",
        name="ML-KEM-768",
        primitive="kem",
        nist_level=3,
    )
    comp_b = _make_component(
        bom_ref="dup-ref-01",
        name="ML-DSA-65",
        primitive="signature",
        nist_level=3,
    )
    with pytest.raises(ValidationError, match="Duplicate bom_ref"):
        CbomDocument.model_validate(_make_cbom([comp_a, comp_b]))


@pytest.mark.parametrize("bad_level", [-1, 6, 99, True, False])
def test_cbom_pydantic_rejects_invalid_nist_quantum_level(
    bad_level: int | bool,
) -> None:
    comp = _make_component(
        bom_ref="crypto-bad-lvl",
        name="ML-KEM-768",
        primitive="kem",
        nist_level=bad_level,
    )
    with pytest.raises(ValidationError):
        CbomDocument.model_validate(_make_cbom([comp]))


# ---------------------------------------------------------------------------
# 2. Z3 Formal Policy Gates (PQC-INV-01..05)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("alg_name", "primitive"),
    [
        ("SHA-1", "hash"),
        ("MD5", "hash"),
        ("3DES", "block-cipher"),
    ],
)
def test_pqc_inv01_rejects_broken_primitives(alg_name: str, primitive: str) -> None:
    doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref=f"broken-{alg_name.lower()}",
                    name=alg_name,
                    primitive=primitive,
                    nist_level=0,
                )
            ]
        )
    )
    verdict = verify_cbom_pqc_readiness(doc)
    assert verdict.status == "UNSAT"
    assert any(v.invariant_id == "PQC-INV-01" for v in verdict.invariant_violations)
    assert verdict.unsat_cores
    assert any("inv_pqc_01" in lbl for core in verdict.unsat_cores for lbl in core)


def test_pqc_inv01_rejects_hidden_sha1_in_hybrid_chain() -> None:
    doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="hybrid-sha1-chain",
                    name="X25519MLKEM768",
                    primitive="kem",
                    nist_level=3,
                    is_hybrid=True,
                    hybrid_components=["X25519", "ML-KEM-768", "SHA-1"],
                )
            ]
        )
    )
    verdict = verify_cbom_pqc_readiness(doc)
    assert verdict.status == "UNSAT"
    assert any(v.invariant_id == "PQC-INV-01" for v in verdict.invariant_violations)


def test_pqc_inv02_rsa2048_rejected_even_with_spoofed_nist_level() -> None:
    doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="rsa-2048-spoof",
                    name="RSA-2048",
                    primitive="pke",
                    classical_level=112,
                    nist_level=5,
                    deprecation_date="2030-12-31",
                )
            ]
        )
    )
    verdict = verify_cbom_pqc_readiness(doc)
    assert verdict.status == "UNSAT"
    assert any(v.invariant_id == "PQC-INV-02" for v in verdict.invariant_violations)
    assert verdict.counterexample is not None


def test_pqc_inv02_rsa3072_pre_vs_post_cutover() -> None:
    pre_doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="rsa-3072-pre",
                    name="RSA-3072",
                    primitive="pke",
                    classical_level=128,
                    nist_level=0,
                    deprecation_date="2030-12-31",
                )
            ],
            evaluation_date="2030-12-31",
        )
    )
    pre_verdict = verify_cbom_pqc_readiness(pre_doc)
    assert pre_verdict.status == "SAT"
    assert pre_verdict.assessments[0].classification == "CLASSICAL_PRE_CUTOVER"

    post_doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="rsa-3072-post",
                    name="RSA-3072",
                    primitive="pke",
                    classical_level=128,
                    nist_level=0,
                    deprecation_date="2030-12-31",
                )
            ],
            evaluation_date="2031-01-01",
        )
    )
    post_verdict = verify_cbom_pqc_readiness(post_doc)
    assert post_verdict.status == "UNSAT"
    assert any(
        v.invariant_id == "PQC-INV-02" for v in post_verdict.invariant_violations
    )


def test_pqc_inv03_ecdsa_p256_rejected_past_deprecation_date() -> None:
    pre_doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="ecdsa-p256-pre",
                    name="ECDSA-P256",
                    primitive="signature",
                    classical_level=128,
                    nist_level=0,
                    deprecation_date="2030-12-31",
                )
            ],
            evaluation_date="2026-12-13",
        )
    )
    assert verify_cbom_pqc_readiness(pre_doc).status == "SAT"

    post_doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="ecdsa-p256-post",
                    name="ECDSA-P256",
                    primitive="signature",
                    classical_level=128,
                    nist_level=0,
                    deprecation_date="2026-01-01",
                )
            ],
            evaluation_date="2026-12-13",
        )
    )
    post_verdict = verify_cbom_pqc_readiness(post_doc)
    assert post_verdict.status == "UNSAT"
    assert any(
        v.invariant_id == "PQC-INV-03" for v in post_verdict.invariant_violations
    )


@pytest.mark.parametrize(
    ("alg_name", "primitive", "level"),
    [
        ("ML-KEM-512", "kem", 1),
        ("ML-DSA-44", "signature", 2),
    ],
)
def test_pqc_inv04_flags_understrength_pqc_below_level_3(
    alg_name: str,
    primitive: str,
    level: int,
) -> None:
    doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref=f"pqc-low-{alg_name.lower()}",
                    name=alg_name,
                    primitive=primitive,
                    nist_level=level,
                )
            ],
            min_nist_quantum_level=3,
        )
    )
    verdict = verify_cbom_pqc_readiness(doc)
    assert verdict.status == "UNSAT"
    assert any(v.invariant_id == "PQC-INV-04" for v in verdict.invariant_violations)


def test_pqc_inv05_hybrid_and_pqc_proven_agile_and_compliant() -> None:
    doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="hybrid-kem-01",
                    name="X25519MLKEM768",
                    primitive="kem",
                    classical_level=128,
                    nist_level=3,
                    is_hybrid=True,
                    hybrid_components=["X25519", "ML-KEM-768"],
                ),
                _make_component(
                    bom_ref="pqc-sig-01",
                    name="ML-DSA-65",
                    primitive="signature",
                    nist_level=3,
                ),
                _make_component(
                    bom_ref="pqc-kem-01",
                    name="ML-KEM-768",
                    primitive="kem",
                    nist_level=3,
                ),
            ]
        )
    )
    verdict = verify_cbom_pqc_readiness(doc)
    assert verdict.status == "SAT"
    assert verdict.violations == []
    assert verdict.agile_components == 3
    assert verdict.readiness_pct == 100.0
    assert verdict.assessments[0].classification == "HYBRID_AGILE"
    assert verdict.assessments[0].agile is True
    assert verdict.assessments[1].classification == "PQC_COMPLIANT"
    assert verdict.assessments[2].classification == "PQC_COMPLIANT"


# ---------------------------------------------------------------------------
# 3. DuckDB Migration Readiness Matrix Tests
# ---------------------------------------------------------------------------


def test_duckdb_cbom_persistence_and_readiness_matrix(tmp_path: Path) -> None:
    doc = CbomDocument.model_validate(
        _make_cbom(
            [
                _make_component(
                    bom_ref="kem-ok",
                    name="X25519MLKEM768",
                    primitive="kem",
                    nist_level=3,
                    is_hybrid=True,
                    hybrid_components=["X25519", "ML-KEM-768"],
                ),
                _make_component(
                    bom_ref="sig-ok",
                    name="ML-DSA-65",
                    primitive="signature",
                    nist_level=3,
                ),
                _make_component(
                    bom_ref="sig-bad",
                    name="ECDSA-P256",
                    primitive="signature",
                    classical_level=128,
                    nist_level=0,
                    deprecation_date="2025-01-01",
                ),
                _make_component(
                    bom_ref="hash-bad",
                    name="SHA-1",
                    primitive="hash",
                    nist_level=0,
                ),
            ]
        )
    )
    verdict = verify_cbom_pqc_readiness(doc)
    assert verdict.status == "UNSAT"
    assert verdict.total_components == 4
    assert verdict.compliant_components == 2
    assert verdict.readiness_pct == 50.0

    db_file = tmp_path / "cbom_readiness.duckdb"
    store = PolicyAuditStore(db_file)
    try:
        store.record_cbom_audit("audit-cr044-01", verdict)
        assert store.count_cbom_audits("audit-cr044-01") == 4
        matrix = store.query_migration_readiness_matrix("audit-cr044-01")
    finally:
        store.close()

    by_family = {row.family: row for row in matrix}
    assert set(by_family) == {"HASH", "KEM", "SIGNATURE"}
    assert by_family["KEM"].readiness_pct == 100.0
    assert by_family["KEM"].blocking_components == 0
    assert by_family["SIGNATURE"].total_components == 2
    assert by_family["SIGNATURE"].compliant_components == 1
    assert by_family["SIGNATURE"].blocking_components == 1
    assert by_family["SIGNATURE"].readiness_pct == 50.0
    assert by_family["HASH"].blocking_components == 1
    assert by_family["HASH"].readiness_pct == 0.0
    assert matrix == verdict.readiness_matrix


# ---------------------------------------------------------------------------
# 4. Hypothesis Property-Based Tests (60 generated CBOM examples)
# ---------------------------------------------------------------------------


_PQC_CANDIDATES = (
    ("ML-KEM-512", "kem", 1),
    ("ML-KEM-768", "kem", 3),
    ("ML-KEM-1024", "kem", 5),
    ("ML-DSA-44", "signature", 2),
    ("ML-DSA-65", "signature", 3),
    ("ML-DSA-87", "signature", 5),
)


@settings(max_examples=60, deadline=None)
@given(
    pqc_spec=st.sampled_from(_PQC_CANDIDATES),
    min_level=st.integers(min_value=1, max_value=5),
    cutover_delta_days=st.integers(min_value=-365, max_value=365),
)
def test_hypothesis_pqc_monotonicity_and_cutover_determinism(
    pqc_spec: tuple[str, str, int],
    min_level: int,
    cutover_delta_days: int,
) -> None:
    alg_name, primitive, auth_level = pqc_spec
    eval_dt = date(2026, 12, 13)
    dep_dt = eval_dt + timedelta(days=cutover_delta_days)

    comp_pqc = CbomComponent(
        bom_ref="hyp-pqc-1",
        name=alg_name,
        crypto_properties=CryptoProperties(
            algorithm_properties=CryptoAlgorithmProperties(
                primitive=primitive,  # type: ignore[arg-type]
                nist_quantum_security_level=auth_level,
            )
        ),
    )
    comp_rsa = CbomComponent(
        bom_ref="hyp-rsa-1",
        name="RSA-3072",
        crypto_properties=CryptoProperties(
            algorithm_properties=CryptoAlgorithmProperties(
                primitive="pke",
                classical_security_level=128,
                nist_quantum_security_level=0,
            ),
            deprecation_date=dep_dt,
        ),
    )
    doc = CbomDocument(
        evaluation_date=eval_dt,
        min_nist_quantum_level=min_level,
        components=[comp_pqc, comp_rsa],
    )
    v1 = verify_cbom_pqc_readiness(doc)
    v2 = verify_cbom_pqc_readiness(doc)
    assert v1 == v2

    expected_sat = (auth_level >= min_level) and (cutover_delta_days >= 0)
    assert v1.status == ("SAT" if expected_sat else "UNSAT")


# ---------------------------------------------------------------------------
# 5. Read-Only FastMCP Tool Contract Test
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_tool_abstract_verify_cbom_pqc_readiness_readonly(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "readonly_check.duckdb"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["AUDIT_DB_PATH"] = str(db_file)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "abstract_ops.server"],
        env=env,
    )

    sat_cbom = _make_cbom(
        [
            _make_component(
                bom_ref="mcp-hybrid-01",
                name="X25519MLKEM768",
                primitive="kem",
                classical_level=128,
                nist_level=3,
                is_hybrid=True,
                hybrid_components=["X25519", "ML-KEM-768"],
            ),
            _make_component(
                bom_ref="mcp-sig-01",
                name="ML-DSA-65",
                primitive="signature",
                nist_level=3,
            ),
        ]
    )
    unsat_cbom = _make_cbom(
        [
            _make_component(
                bom_ref="mcp-dup-01",
                name="ML-KEM-768",
                primitive="kem",
                nist_level=3,
            ),
            _make_component(
                bom_ref="mcp-dup-01",
                name="ML-DSA-65",
                primitive="signature",
                nist_level=3,
            ),
        ]
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            names = {t.name for t in listed.tools}
            assert "abstract_verify_cbom_pqc_readiness" in names

            res_a = await session.call_tool(
                "abstract_verify_cbom_pqc_readiness",
                {"cbom_json": sat_cbom},
            )
            res_b = await session.call_tool(
                "abstract_verify_cbom_pqc_readiness",
                {"cbom_json": sat_cbom},
            )
            data_a = _extract_payload(res_a)
            data_b = _extract_payload(res_b)
            assert data_a == data_b
            assert data_a["status"] == "SAT"
            assert data_a["readiness_pct"] == 100.0

            res_dup = await session.call_tool(
                "abstract_verify_cbom_pqc_readiness",
                {"cbom_json": unsat_cbom},
            )
            data_dup = _extract_payload(res_dup)
            assert data_dup["status"] == "UNSAT"
            assert len(data_dup["violations"]) >= 1

    # Tool is strictly read-only: must not create or mutate AUDIT_DB_PATH
    assert not db_file.exists()
