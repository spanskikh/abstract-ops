"""CycloneDX 1.6+ CBOM Pydantic v2 contracts for PQC crypto-agility audits."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

CryptoAssetType = Literal[
    "algorithm",
    "certificate",
    "protocol",
    "related-crypto-material",
]

CryptoPrimitive = Literal[
    "kem",
    "signature",
    "ae",
    "hash",
    "block-cipher",
    "stream-cipher",
    "key-agree",
    "pke",
    "mac",
    "kdf",
    "other",
]

PqcInvariantId = Literal[
    "PQC-INV-01",
    "PQC-INV-02",
    "PQC-INV-03",
    "PQC-INV-04",
    "PQC-INV-05",
    "PQC-SCHEMA",
]

ComponentClassification = Literal[
    "BROKEN",
    "CLASSICAL_PRE_CUTOVER",
    "CLASSICAL_EXPIRED",
    "PQC_UNDERSTRENGTH",
    "PQC_COMPLIANT",
    "HYBRID_AGILE",
    "SYMMETRIC_COMPLIANT",
]

DEFAULT_EVALUATION_DATE = date(2026, 12, 13)


class CryptoAlgorithmProperties(BaseModel):
    """CycloneDX 1.6+ algorithmProperties schema with strict validation."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    primitive: CryptoPrimitive
    parameter_set_identifier: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "parameter_set_identifier", "parameterSetIdentifier"
        ),
    )
    execution_environment: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "execution_environment", "executionEnvironment"
        ),
    )
    implementation_platform: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "implementation_platform", "implementationPlatform"
        ),
    )
    certification_level: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices(
            "certification_level", "certificationLevel"
        ),
    )
    mode: str | None = None
    padding: str | None = None
    crypto_functions: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("crypto_functions", "cryptoFunctions"),
    )
    classical_security_level: int | None = Field(
        default=None,
        ge=0,
        le=512,
        validation_alias=AliasChoices(
            "classical_security_level", "classicalSecurityLevel"
        ),
    )
    nist_quantum_security_level: int | None = Field(
        default=None,
        ge=0,
        le=5,
        validation_alias=AliasChoices(
            "nist_quantum_security_level", "nistQuantumSecurityLevel"
        ),
    )

    @field_validator(
        "classical_security_level",
        "nist_quantum_security_level",
        mode="before",
    )
    @classmethod
    def _reject_bool_for_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Security level must be an integer, not bool")
        return value


class CryptoProperties(BaseModel):
    """CycloneDX 1.6+ cryptoProperties block for a cryptographic asset."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    asset_type: CryptoAssetType = Field(
        default="algorithm",
        validation_alias=AliasChoices("asset_type", "assetType"),
    )
    algorithm_properties: CryptoAlgorithmProperties = Field(
        validation_alias=AliasChoices(
            "algorithm_properties", "algorithmProperties"
        )
    )
    oid: str | None = None
    is_hybrid: bool = Field(
        default=False,
        validation_alias=AliasChoices("is_hybrid", "isHybrid"),
    )
    hybrid_components: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("hybrid_components", "hybridComponents"),
    )
    deprecation_date: date | None = Field(
        default=None,
        validation_alias=AliasChoices("deprecation_date", "deprecationDate"),
    )


class CbomComponent(BaseModel):
    """Single CycloneDX 1.6+ cryptographic-asset component entry."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    bom_ref: str = Field(
        min_length=1,
        max_length=128,
        validation_alias=AliasChoices("bom_ref", "bom-ref"),
    )
    name: str = Field(min_length=1, max_length=128)
    version: str | None = None
    type: Literal["cryptographic-asset"] = "cryptographic-asset"
    crypto_properties: CryptoProperties = Field(
        validation_alias=AliasChoices("crypto_properties", "cryptoProperties")
    )


class CbomDocument(BaseModel):
    """CycloneDX 1.6+ Cryptographic Bill of Materials (CBOM) payload."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    bom_format: Literal["CycloneDX"] = Field(
        default="CycloneDX",
        validation_alias=AliasChoices("bom_format", "bomFormat"),
    )
    spec_version: str = Field(
        default="1.6",
        validation_alias=AliasChoices("spec_version", "specVersion"),
    )
    serial_number: str | None = Field(
        default=None,
        validation_alias=AliasChoices("serial_number", "serialNumber"),
    )
    evaluation_date: date = Field(
        default=DEFAULT_EVALUATION_DATE,
        validation_alias=AliasChoices("evaluation_date", "evaluationDate"),
    )
    min_nist_quantum_level: int = Field(
        default=3,
        ge=1,
        le=5,
        validation_alias=AliasChoices(
            "min_nist_quantum_level", "minNistQuantumLevel"
        ),
    )
    components: list[CbomComponent] = Field(min_length=1, max_length=128)

    @field_validator("min_nist_quantum_level", mode="before")
    @classmethod
    def _reject_bool_min_level(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("min_nist_quantum_level must be int, not bool")
        return value

    @field_validator("spec_version")
    @classmethod
    def _validate_spec_version(cls, value: str) -> str:
        parts = value.split(".")
        if len(parts) < 2 or not all(p.isdigit() for p in parts[:2]):
            raise ValueError(f"Invalid CycloneDX spec_version: {value!r}")
        major, minor = int(parts[0]), int(parts[1])
        if (major, minor) < (1, 6):
            raise ValueError(
                f"CBOM requires CycloneDX >= 1.6, got {value!r}"
            )
        return value

    @model_validator(mode="after")
    def _ensure_unique_bom_refs(self) -> CbomDocument:
        seen: set[str] = set()
        duplicates: list[str] = []
        for comp in self.components:
            if comp.bom_ref in seen and comp.bom_ref not in duplicates:
                duplicates.append(comp.bom_ref)
            seen.add(comp.bom_ref)
        if duplicates:
            joined = ", ".join(duplicates)
            raise ValueError(f"Duplicate bom_ref values: {joined}")
        return self


class PqcInvariantViolation(BaseModel):
    """Structured Z3 invariant violation record with unsat_core and witness."""

    model_config = ConfigDict(frozen=True)

    invariant_id: PqcInvariantId
    bom_ref: str
    algorithm: str
    reason: str
    unsat_core: list[str] = Field(default_factory=list)
    witness: dict[str, int | bool | str] | None = None


class ComponentPqcAssessment(BaseModel):
    """Per-component PQC readiness and crypto-agility verdict."""

    model_config = ConfigDict(frozen=True)

    bom_ref: str
    algorithm: str
    family: str
    classification: ComponentClassification
    status: Literal["SAT", "UNSAT"]
    nist_quantum_security_level: int = Field(ge=0, le=5)
    agile: bool
    violations: list[str] = Field(default_factory=list)


class MigrationReadinessRow(BaseModel):
    """Deterministic readiness aggregation row grouped by primitive family."""

    model_config = ConfigDict(frozen=True)

    family: str
    total_components: int = Field(ge=0)
    compliant_components: int = Field(ge=0)
    blocking_components: int = Field(ge=0)
    readiness_pct: float = Field(ge=0.0, le=100.0)


class PqcAuditVerdict(BaseModel):
    """Deterministic Z3 CBOM PQC readiness & crypto-agility audit report."""

    model_config = ConfigDict(frozen=True)

    status: Literal["SAT", "UNSAT"]
    bom_format: str
    spec_version: str
    evaluation_date: str
    total_components: int = Field(ge=0)
    compliant_components: int = Field(ge=0)
    agile_components: int = Field(ge=0)
    readiness_pct: float = Field(ge=0.0, le=100.0)
    violations: list[str] = Field(default_factory=list)
    invariant_violations: list[PqcInvariantViolation] = Field(
        default_factory=list
    )
    unsat_cores: list[list[str]] = Field(default_factory=list)
    counterexample: dict[str, int | bool | str] | None = None
    assessments: list[ComponentPqcAssessment] = Field(default_factory=list)
    readiness_matrix: list[MigrationReadinessRow] = Field(default_factory=list)
