"""SDET suite for FEAT-035: Z3-bounded PQC/CBOM waiver queue & HITL UI."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from abstract_ops.cbom_contracts import (
    CbomComponent,
    CbomDocument,
    CryptoAlgorithmProperties,
    CryptoProperties,
)
from abstract_ops.pqc_verifier import verify_cbom_pqc_readiness
from abstract_ops.store import PolicyAuditStore
from abstract_ops.waiver_server import create_waiver_server
from abstract_ops.waivers import (
    MAX_WAIVER_DAYS,
    WaiverRequest,
    evaluate_waiver_request,
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _post_form(url: str, fields: dict[str, str]) -> tuple[int, dict[str, str], str]:
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


def _seed_cbom_db(db_path: Path, eval_date: date) -> None:
    doc = CbomDocument(
        bom_format="CycloneDX",
        spec_version="1.6",
        evaluation_date=eval_date,
        min_nist_quantum_level=3,
        components=[
            CbomComponent(
                bom_ref="broken-sha1-01",
                name="SHA-1",
                type="cryptographic-asset",
                crypto_properties=CryptoProperties(
                    asset_type="algorithm",
                    algorithm_properties=CryptoAlgorithmProperties(
                        primitive="hash",
                        classical_security_level=80,
                    ),
                ),
            ),
            CbomComponent(
                bom_ref="rsa-3072-expired-01",
                name="RSA-3072",
                type="cryptographic-asset",
                crypto_properties=CryptoProperties(
                    asset_type="algorithm",
                    algorithm_properties=CryptoAlgorithmProperties(
                        primitive="pke",
                        parameter_set_identifier="3072",
                        classical_security_level=128,
                    ),
                    deprecation_date=eval_date - timedelta(days=10),
                ),
            ),
        ],
    )
    verdict = verify_cbom_pqc_readiness(doc)
    store = PolicyAuditStore(db_path)
    store.record_cbom_audit("audit-feat035-01", verdict)


@pytest.fixture()
def waiver_env(tmp_path: Path) -> Any:
    eval_date = date(2026, 12, 18)
    db_path = tmp_path / "abstract_ops.duckdb"
    waiver_log = tmp_path / "waivers.jsonl"
    _seed_cbom_db(db_path, eval_date)

    server = create_waiver_server(
        db_path=db_path,
        waiver_log=waiver_log,
        evaluation_date=eval_date,
        host="127.0.0.1",
        port=0,
    )
    raw_host, port = server.server_address[:2]
    host = raw_host.decode("ascii") if isinstance(raw_host, bytes) else raw_host
    base_url = f"http://{host}:{port}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield base_url, db_path, waiver_log, eval_date
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


@pytest.mark.ac("AC-01")
def test_z3_rejects_waiver_for_inv_pqc_01_broken_primitive() -> None:
    eval_date = date(2026, 12, 18)
    req = WaiverRequest(
        bom_ref="broken-sha1-01",
        audit_id="audit-feat035-01",
        decision="APPROVED",
        reviewer="Sergei",
        justification="Temporary vendor lag",
        expires_on=eval_date + timedelta(days=30),
    )
    verdict = evaluate_waiver_request(
        req,
        unsat_core=["inv_pqc_01_no_broken_primitives"],
        evaluation_date=eval_date,
    )
    assert verdict.allowed is False
    assert "inv_pqc_waiver_hard_floor" in verdict.unsat_core


@pytest.mark.ac("AC-02")
@pytest.mark.parametrize("delta_days", [-1, 0, MAX_WAIVER_DAYS + 1])
def test_z3_rejects_out_of_bounds_waiver_horizon(delta_days: int) -> None:
    eval_date = date(2026, 12, 18)
    req = WaiverRequest(
        bom_ref="rsa-3072-expired-01",
        audit_id="audit-feat035-01",
        decision="APPROVED",
        reviewer="Sergei",
        justification="Waiting on HSM firmware window",
        expires_on=eval_date + timedelta(days=delta_days),
    )
    verdict = evaluate_waiver_request(
        req,
        unsat_core=["inv_pqc_02_rsa_before_cutover"],
        evaluation_date=eval_date,
    )
    assert verdict.allowed is False
    assert any("horizon" in lbl for lbl in verdict.unsat_core)


@pytest.mark.ac("AC-02")
def test_z3_allows_bounded_legacy_cutover_waiver() -> None:
    eval_date = date(2026, 12, 18)
    req = WaiverRequest(
        bom_ref="rsa-3072-expired-01",
        audit_id="audit-feat035-01",
        decision="APPROVED",
        reviewer="Sergei",
        justification="HSM migration scheduled Q1 2027",
        expires_on=eval_date + timedelta(days=90),
    )
    verdict = evaluate_waiver_request(
        req,
        unsat_core=["inv_pqc_02_rsa_before_cutover"],
        evaluation_date=eval_date,
    )
    assert verdict.allowed is True
    assert verdict.unsat_core == []


@pytest.mark.ac("AC-03")
def test_ui_lists_flagged_assets_and_records_valid_waiver(waiver_env: Any) -> None:
    base_url, _, waiver_log, eval_date = waiver_env
    with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
        body = resp.read().decode("utf-8")
        assert resp.status == 200
    assert "broken-sha1-01" in body
    assert "rsa-3072-expired-01" in body

    status, headers, _ = _post_form(
        f"{base_url}/waivers",
        {
            "bom_ref": "rsa-3072-expired-01",
            "audit_id": "audit-feat035-01",
            "decision": "APPROVED",
            "reviewer": "Sergei",
            "justification": "Cutover approved for Q1 2027",
            "expires_on": (eval_date + timedelta(days=60)).isoformat(),
        },
    )
    assert status == 303
    assert headers.get("Location") == "/"

    lines = waiver_log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["bom_ref"] == "rsa-3072-expired-01"
    assert entry["decision"] == "APPROVED"
    assert "T" in entry["timestamp"]


@pytest.mark.ac("AC-01")
def test_ui_blocks_waiver_on_broken_primitive_with_409(waiver_env: Any) -> None:
    base_url, _, waiver_log, eval_date = waiver_env
    status, _, body = _post_form(
        f"{base_url}/waivers",
        {
            "bom_ref": "broken-sha1-01",
            "audit_id": "audit-feat035-01",
            "decision": "APPROVED",
            "reviewer": "Sergei",
            "justification": "Should be blocked",
            "expires_on": (eval_date + timedelta(days=30)).isoformat(),
        },
    )
    assert status == 409
    assert "inv_pqc_waiver_hard_floor" in body
    assert not waiver_log.exists()


@pytest.mark.ac("AC-04")
def test_ui_rejects_extra_fields_and_escapes_xss(waiver_env: Any) -> None:
    base_url, _, waiver_log, eval_date = waiver_env
    status, _, _ = _post_form(
        f"{base_url}/waivers",
        {
            "bom_ref": "rsa-3072-expired-01",
            "audit_id": "audit-feat035-01",
            "decision": "APPROVED",
            "reviewer": "Sergei",
            "justification": "bad",
            "expires_on": (eval_date + timedelta(days=30)).isoformat(),
            "timestamp": "2026-01-01T00:00:00Z",
        },
    )
    assert status == 400
    assert not waiver_log.exists()

    xss = "<script>alert(1)</script>"
    status, _, _ = _post_form(
        f"{base_url}/waivers",
        {
            "bom_ref": "rsa-3072-expired-01",
            "audit_id": "audit-feat035-01",
            "decision": "REJECTED",
            "reviewer": "Sergei",
            "justification": xss,
            "expires_on": (eval_date + timedelta(days=30)).isoformat(),
        },
    )
    assert status == 303
    with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
        body = resp.read().decode("utf-8")
    assert xss not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
