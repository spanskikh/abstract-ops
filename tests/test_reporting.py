"""Red-phase tests for abstract_ops.reporting (CR-052 / AC-04)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from abstract_ops.cbom_contracts import (
    ComponentPqcAssessment,
    PqcAuditVerdict,
)
from abstract_ops.contracts import PolicyAuditVerdict
from abstract_ops.reporting import (
    ClusterDomainReport,
    export_pqc_posture_report,
)
from abstract_ops.store import PolicyAuditStore


def _make_pqc_verdict(*, compliant: bool) -> PqcAuditVerdict:
    """Create a synthetic PqcAuditVerdict fixture for PolicyAuditStore.

    Args:
        compliant: If True emit ML-KEM-768 SAT; else emit broken MD5 UNSAT.

    Returns:
        Validated PqcAuditVerdict instance.
    """
    if compliant:
        item = ComponentPqcAssessment(
            bom_ref="alg-mlkem-768",
            algorithm="ML-KEM-768",
            family="kem",
            classification="PQC_COMPLIANT",
            status="SAT",
            nist_quantum_security_level=3,
            agile=True,
            violations=[],
        )
        return PqcAuditVerdict(
            status="SAT",
            bom_format="CycloneDX",
            spec_version="1.6",
            evaluation_date="2026-12-15",
            total_components=1,
            compliant_components=1,
            agile_components=1,
            readiness_pct=100.0,
            assessments=[item],
        )

    broken = ComponentPqcAssessment(
        bom_ref="alg-md5",
        algorithm="MD5",
        family="hash",
        classification="BROKEN",
        status="UNSAT",
        nist_quantum_security_level=0,
        agile=False,
        violations=["PQC-INV-01: Broken hash MD5 prohibited"],
    )
    return PqcAuditVerdict(
        status="UNSAT",
        bom_format="CycloneDX",
        spec_version="1.6",
        evaluation_date="2026-12-15",
        total_components=1,
        compliant_components=0,
        agile_components=0,
        readiness_pct=0.0,
        violations=["PQC-INV-01: Broken hash MD5 prohibited"],
        assessments=[broken],
    )


@pytest.mark.ac("AC-04")
def test_pqc_report_schema_forbids_extra_fields() -> None:
    """Verify ClusterDomainReport enforces schema_version 1.0.0 and extra=forbid."""
    report = ClusterDomainReport(
        repo="abstract-ops",
        domain="pqc_eu_ai_act_posture",
        generated_at_utc="2026-12-15T18:00:00Z",
        status="OK",
        metrics={"pqc_readiness_pct": 100.0},
        alerts=[],
    )
    assert report.schema_version == "1.0.0"

    with pytest.raises(ValidationError):
        ClusterDomainReport.model_validate(
            {
                "schema_version": "1.0.0",
                "repo": "abstract-ops",
                "domain": "pqc_eu_ai_act_posture",
                "generated_at_utc": "2026-12-15T18:00:00Z",
                "status": "OK",
                "metrics": {},
                "alerts": [],
                "extra_key": "forbidden",
            }
        )


@pytest.mark.ac("AC-04")
def test_export_pqc_posture_missing_db_safe_fallback(tmp_path: Path) -> None:
    """Verify missing DuckDB returns WARN fallback without creating a file."""
    missing_db = tmp_path / "missing_policy_audit.duckdb"
    report = export_pqc_posture_report(missing_db)
    assert isinstance(report, ClusterDomainReport)
    assert report.schema_version == "1.0.0"
    assert report.repo == "abstract-ops"
    assert report.domain == "pqc_eu_ai_act_posture"
    assert report.status == "WARN"
    assert report.metrics["total_cbom_components"] == 0
    assert report.metrics["eu_ai_act_posture"] == "NO_DATA"
    assert len(report.alerts) >= 1
    assert not missing_db.exists()


@pytest.mark.ac("AC-04")
def test_export_pqc_posture_compliant_read_only(tmp_path: Path) -> None:
    """Verify compliant PQC & policy audits export OK in read-only mode."""
    db_path = tmp_path / "policy_audit_ok.duckdb"
    store = PolicyAuditStore(db_path)
    store.record(
        PolicyAuditVerdict(
            status="SAT",
            policy_name="eu_ai_act_guard",
            rule_count=3,
            violations=[],
        )
    )
    store.record_cbom_audit("audit-ok-1", _make_pqc_verdict(compliant=True))

    before_sha = hashlib.sha256(db_path.read_bytes()).hexdigest()
    report = export_pqc_posture_report(db_path)
    after_sha = hashlib.sha256(db_path.read_bytes()).hexdigest()

    assert before_sha == after_sha
    assert report.repo == "abstract-ops"
    assert report.domain == "pqc_eu_ai_act_posture"
    assert report.status == "OK"
    assert report.metrics["total_cbom_components"] == 1
    assert report.metrics["compliant_components"] == 1
    assert report.metrics["blocking_components"] == 0
    assert report.metrics["pqc_readiness_pct"] == 100.0
    assert report.metrics["policy_audits_total"] == 1
    assert report.metrics["policy_audits_unsat"] == 0
    assert report.metrics["eu_ai_act_posture"] == "COMPLIANT"
    assert report.alerts == []


@pytest.mark.ac("AC-04")
def test_export_pqc_posture_flags_crypto_debt_and_unsat_policy(
    tmp_path: Path,
) -> None:
    """Verify blocking PQC debt and UNSAT policy audits emit alerts."""
    db_path = tmp_path / "policy_audit_debt.duckdb"
    store = PolicyAuditStore(db_path)
    store.record(
        PolicyAuditVerdict(
            status="UNSAT",
            policy_name="unsafe_policy",
            rule_count=2,
            violations=["MFA bypass detected"],
        )
    )
    store.record_cbom_audit("audit-bad-1", _make_pqc_verdict(compliant=False))

    report = export_pqc_posture_report(db_path)
    assert report.status in {"WARN", "ERROR"}
    assert report.metrics["blocking_components"] == 1
    assert report.metrics["policy_audits_unsat"] == 1
    assert report.metrics["eu_ai_act_posture"] != "COMPLIANT"
    assert len(report.alerts) >= 1
