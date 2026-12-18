# Changelog

All notable changes and formal Change Requests (CRs) for `abstract-ops` are documented in this file.

## [2.5.0] - 2026-12-18 — FEAT-027: Deliberate `UNSAT` Policy Abstention Benchmark Suite

### Added
- `src/abstract_ops/unsat_abstention.py`: Strict Pydantic v2 `UnsatBenchmarkCase` / `AbstentionVerdict` contracts (`extra="forbid"`, `frozen=True`), 12-case `UNSAT_CORPUS` across 4 contradiction families (`domain_contradiction`, `mfa_security_paradox`, `priority_effect_deadlock`, `impossible_coverage_partition`), formal Z3 `unsat_core=True` prover `verify_unsat_case()`, fail-closed evaluator `evaluate_abstention()` (`ABSTAINED_UNSAT` vs. `FABRICATED_SAT_BLOCKED`), and `--format json` CLI entrypoint.
- `tests/test_unsat_abstention.py`: Added 6 offline contract, Z3 `UNSAT` proof, 0 false-`SAT`, and abstention tests (`146` total offline tests; `3` MCP tools unchanged).

### Changed
- `pyproject.toml`, `src/abstract_ops/__init__.py`, & `CHANGELOG.md`: Synchronized `CAPA-025` minor release bump `2.4.0 -> 2.5.0`.

## [2.4.0] - 2026-12-18 — FEAT-022: Clean CEGIS Trajectory Condensation & SFT Exporter

### Added
- `src/abstract_ops/contracts.py`, `src/abstract_ops/store.py`, & `src/abstract_ops/cegis.py` (`f2820b7`): Added `POLICY_SYNTHESIS_SYSTEM_PROMPT`, `CegisAttemptRecord`, idempotent DuckDB `cegis_attempts` persistence, and per-attempt CEGIS trajectory recording for converged runs.
- `src/abstract_ops/sft_exporter.py` (`f2820b7`): Read-only DuckDB CEGIS trajectory condensation (`attempt_1.prompt -> attempt_N.output`) emitting deterministic `ChatML` JSONL datasets and SHA-256 manifests with fail-closed leakage guards (`LEAK_COUNTEREXAMPLE`, `LEAK_SOLVER_DIAGNOSTIC`, `LEAK_HOST_PATH`, `LEAK_SECRET`, `LEAK_STRUCTURAL`).
- `tests/test_sft_exporter.py` (`f2820b7`): Added 50 offline contract, condensation, leakage-guard, and determinism tests (`140` total offline tests).

### Changed
- `pyproject.toml`, `src/abstract_ops/__init__.py`, & `CHANGELOG.md`: Synchronized `CAPA-025` minor release bump `2.3.0 -> 2.4.0`.

## [2.3.0] - 2026-12-18 — FEAT-035: Z3-Bounded PQC/CBOM Waiver Queue & HITL UI

### Added
- `src/abstract_ops/waivers.py`: Strict Pydantic v2 `WaiverRequest`/`WaiverVerdict`/`WaiverRecord` contracts and Z3 evaluator enforcing the `inv_pqc_waiver_hard_floor` rule (unconditionally blocking waivers for `inv_pqc_01` / `PQC-INV-01` broken primitives) and bounded 180-day horizon (`evaluation_date < expires_on <= evaluation_date + 180d`).
- `src/abstract_ops/waiver_server.py`: Zero-dependency stdlib loopback (`127.0.0.1`) HITL queue server reading `cbom_pqc_audits` with `read_only=True`, appending validated decisions to JSONL with server-generated UTC ISO-8601 timestamps, returning `409 Conflict` on hard-floor violations, and HTML-escaping rendered output.
- `tests/test_pqc_waiver_queue.py`: 8 contract/adversarial tests covering Z3 hard-floor, horizon bounds, strict validation, and XSS escaping (`91` total offline tests).

### Changed
- `pyproject.toml`, `src/abstract_ops/__init__.py`, & `CHANGELOG.md`: Minor release bump `2.2.0 -> 2.3.0`.

## [2.2.0] - 2026-12-15 — CR-052: Read-Only PQC & EU AI Act Posture Reporting Surface (FEAT-033)
### Objective & Risk Mitigated
- **Closed Residual Risk:** Added standardized `ClusterDomainReport` v1.0.0 read-only DuckDB exporter (`export_pqc_posture_report`) surfacing PQC crypto-debt and UNSAT policy alerts without mutating `PolicyAuditStore` files or acquiring write locks.
- **Traceability:** Change Request `CR-052` (`FEAT-033`, `CAPA-025`, `CAPA-022`).

### Added & Changed
- `src/abstract_ops/reporting.py` & `tests/test_reporting.py` (`AC-04`): Repo-local `ClusterDomainReport` (`extra="forbid"`, `schema_version="1.0.0"`) and `export_pqc_posture_report()` querying `cbom_pqc_audits`, `policy_audits`, and `cegis_benchmarks` strictly with `read_only=True` and safe `NO_DATA` fallback.
- `pyproject.toml`, `src/abstract_ops/__init__.py`, & `CHANGELOG.md`: Synchronized `CAPA-025` minor bump `2.1.0 -> 2.2.0`.

### Verification Evidence
- `./scripts/run_logged.sh cr052_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh cr052_mypy -- .venv/bin/mypy src tests --strict`: `Success: no issues found in 21 source files` (`EXIT_CODE: 0`).
- `.venv/bin/pytest -v -m "not integration"`: `82 passed, 1 deselected` (`EXIT_CODE: 0`).

## [2.1.0] - 2026-12-14 — CR-050: Manifest-Driven Cluster Version & Contract Sync (`CAPA-026`, `CAPA-025`)
### Objective & Risk Mitigated
- **Closed Residual Risk:** Replaced brittle fallback-vs-live version equality checks and stale `sandbox-init` version assumptions in `tests/test_sbom_and_contracts.py` with stdlib-only dynamic `spanskikh/cluster_manifest.json` resolution paired with a forward-compatible SemVer-floor standalone CI fallback (`>=` on fallback, exact `==` on live manifest), preventing recurring `CAPA-025` minor-bump cascades across sibling repositories.
- **Traceability:** Change Request `CR-050` (`CAPA-026`, `CAPA-025`, `CAPA-020`, `CAPA-022`).

### Added & Changed
- `tests/test_sbom_and_contracts.py`: Added strict SemVer parser `_parse_semver()`, provenance-aware `_load_cluster_manifest_with_source()`, `_assert_version_compatible()`, fail-closed malformed manifest rejection (`AC-03`), forward-compatible fallback floor parity (`AC-02`), and synchronized `_FALLBACK_MANIFEST` floors to `CR-050` (`abstract-ops` `2.1.0`, `sandbox-init` `1.4.0`, `interview-ops` `1.1.0`, `hostel-ops` `1.1.0`, `logistics-ops` `2.1.0`, `telemetry-ops` `0.2.0`).
- `pyproject.toml`, `src/abstract_ops/__init__.py`, & `CHANGELOG.md`: Synchronized `CAPA-025` minor bump `2.0.0 -> 2.1.0`.

### Verification Evidence
- `./scripts/run_logged.sh cr050_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh cr050_mypy -- .venv/bin/mypy src tests --strict`: `Success: no issues found in 19 source files` (`EXIT_CODE: 0`).
- `.venv/bin/pytest -v -m "not integration"`: `78 passed, 1 deselected` (`EXIT_CODE: 0`).

## [Unreleased] - 2026-12-14 — CR-048: Cross-Cluster MCP Tool Baseline Sync (`FEAT-031`)
### Objective & Risk Mitigated
- **Closed Residual Risk:** Replaced stale hardcoded 5-repo / `20`-tool `CLUSTER_CONTRACTS` assertions in `tests/test_sbom_and_contracts.py` with a stdlib-only `spanskikh/cluster_manifest.json` loader and an embedded `28`-tool / `6`-service standalone CI fallback (including `telemetry-ops` `0.2.0` on `rhino` and `logistics-ops` `2.0.0`), eliminating cross-cluster contract drift without adding external dependencies or bumping `[project].version` (`2.0.0`).
- **Traceability:** Change Request `CR-048` (`FEAT-031`, `CAPA-020`, `CAPA-021`, `CAPA-022`), `ADR-ABS-006`.

### Added & Changed
- `tests/test_sbom_and_contracts.py`: Added `_FALLBACK_MANIFEST`, `_CLUSTER_NODE_BUDGETS`, `_load_cluster_manifest()`, `_build_cluster_contracts()`, `@*.tool` AST decorator fallback in `_extract_mcp_tool_names()`, exact sibling `pyproject.toml` version parity assertions, and `@pytest.mark.ac("AC-01".."AC-03")` contract/fallback/AST tests.
- `pyproject.toml`: Registered `"ac: acceptance criteria traceability marker"` under `[tool.pytest.ini_options] markers` (keeping `[project].version = "2.0.0"` unchanged).
- `docs/ARCHITECTURE.md`: Recorded `ADR-ABS-006` for manifest-driven cross-cluster contract parity.

### Verification Evidence
- `./scripts/run_logged.sh cr048_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh cr048_mypy -- .venv/bin/mypy src tests --strict`: `Success: no issues found in 19 source files` (`EXIT_CODE: 0`).
- `.venv/bin/pytest -v -m "not integration"`: `77 passed, 1 deselected` (`EXIT_CODE: 0`).

## [2.0.0] - 2026-12-13 — CR-044: Post-Quantum Cryptography Readiness & Crypto-Agility Verification (`FEAT-018`)
### Objective & Risk Mitigated
- **Closed Residual Risk:** Added deterministic CycloneDX `1.6+` Cryptographic Bill of Materials (`CBOM`) validation and formal `Z3` post-quantum crypto-agility verification (`PQC-INV-01..05`) preventing silent cryptographic downgrades (`SHA-1`/`MD5`/`3DES` standalone or hidden in hybrid chains), expired classical `RSA-3072`/`ECDSA P-256` cutovers, `RSA-2048` NIST quantum level spoofing, understrength PQC primitives (`<` NIST Level 3), and duplicate `bom_ref` collisions while preserving 100% backward compatibility with `audit_policy_ruleset` and `synthesize_verified_policy`.
- **Traceability:** Change Request `CR-044` (`FEAT-018`), `CAPA-002`, `CAPA-008`, `CAPA-011`, `CAPA-019` (`pyproject.toml` and `src/abstract_ops/__init__.py` bumped to `2.0.0`, `uv.lock` synchronized).

### Added & Changed
- `src/abstract_ops/cbom_contracts.py`: Strict `Pydantic v2` (`extra="forbid"`, `frozen=True`) CycloneDX `1.6+` CBOM contracts (`CryptoAlgorithmProperties`, `CryptoProperties`, `CbomComponent`, `CbomDocument` with unique `bom_ref` validator and strict integer NIST level bounds, plus `PqcAuditVerdict` & `MigrationReadinessRow`).
- `src/abstract_ops/pqc_verifier.py`: Formal `Z3` SMT verifier enforcing `PQC-INV-01..05` with tracked `assert_and_track()` `unsat_core()` labels, concrete witnesses, authoritative NIST security level anti-spoofing, hybrid classical+PQC agility proofs, and deterministic per-family readiness matrix computation.
- `src/abstract_ops/store.py`: Extended thread-safe `PolicyAuditStore` with `cbom_pqc_audits` DuckDB table, `record_cbom_audit()`, `count_cbom_audits()`, and SQL `query_migration_readiness_matrix()`.
- `src/abstract_ops/server.py`: Exposed strictly read-only `abstract_verify_cbom_pqc_readiness(cbom_json)` MCP tool failing closed to deterministic `UNSAT` JSON verdicts on schema or Z3 violations.
- `tests/test_pqc_cbom_verification.py`, `tests/test_mcp_contracts.py`, `tests/test_sbom_and_contracts.py`: Added 21 offline tests covering CycloneDX CBOM validation, `PQC-INV-01..05`, DuckDB readiness matrix aggregation, `60`-example `Hypothesis` monotonicity/cutover properties, and read-only FastMCP `stdio` tool contracts.

### Verification Evidence
- `uv run ruff check .`: `All checks passed!` (`EXIT_CODE: 0`).
- `uv run mypy --strict src tests`: `Success: no issues found in 19 source files` (`EXIT_CODE: 0`).
- `uv run pytest -v -m "not integration"`: `75 passed, 1 deselected` (`EXIT_CODE: 0`).

## [1.0.0] - 2026-11-29 — CR-034: Release v1.0.0 Cluster Version Sync & Contract Parity
### Objective & Risk Mitigated
- **Closed Residual Risk:** Synchronized v1.0.0 version freeze and CycloneDX SBOM / MCP contract parity for the spanskikh/sandbox-init Release Evidence Bundle (CR-034).
- **Traceability:** Change Request `CR-034` (`FEAT-008`), `CAPA-011` (`pyproject.toml` bumped to `1.0.0`, `tests/test_sbom_and_contracts.py`, `docs/ENGINEERING_PROFILE.md`, `CHANGELOG.md`).

### Verification Evidence
- `./scripts/run_logged.sh v100_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh v100_mypy -- .venv/bin/mypy src tests --strict`: `Success: no issues found in 16 source files` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh v100_pytest -- .venv/bin/pytest -v -m "not integration"`: `54 passed, 1 deselected` (`EXIT_CODE: 0`).

## [0.10.2] - 2026-11-29 — BUG-013, CAPA-015 & CAPA-016: Unique `rule_id` Validation, Bounded Async CEGIS, Packaging/Docker Hardening & Doc Sync
### Objective & Risk Mitigated
- **Closed Residual Risk (`BUG-013`):** Added a `Pydantic v2` `@model_validator(mode="after")` on `RuleSetProposal` rejecting duplicate `rule_id` values before `Z3` compilation (eliminating unhandled `z3.Z3Exception` duplicate tracking literal crashes in `verify_policy_ruleset`), enforced `1 <= max_iters <= 20` bounds in `server.py::synthesize_verified_policy`, and offloaded synchronous `PolicyAuditStore.record()` writes via `await asyncio.to_thread(store.record, verdict)` in `cegis.py::run_policy_cegis`.
- **Closed Residual Risk (`CAPA-015`):** Added explicit PEP 517 `[build-system]` (`setuptools>=68`, `setuptools.build_meta`) and `[tool.setuptools.packages.find]` (`where = ["src"]`) to `pyproject.toml` (bumped to `0.10.2`), replaced the Linux root-owned `./data:/app/data` bind mount in `docker-compose.yml` with named volume `audit_data:/app/data` plus `extra_hosts: ["host.docker.internal:host-gateway"]`, updated `Dockerfile` to include `CHANGELOG.md`, `docs/`, `scripts/`, and `.github/` for container QA gates, and added a non-`.git` filesystem fallback to `tests/test_release_hygiene.py`.
- **Closed Residual Risk (`CAPA-016`):** Replaced the hardcoded local workstation username regex in `tests/test_release_hygiene.py` with generic `r"/(?:home|Users)/[A-Za-z0-9._-]+/"` tested against synthetic fixtures, standardized `tests/test_docs_quality.py` on `OLLAMA_URL`, added a compact `RuleSetProposal` JSON example, fixed 4-field schema disclosure, and `python -m abstract_ops.server` command to `README.md`, synced `docs/ARCHITECTURE.md`, and corrected MCP tool names, file/test counts, `spanskikh/spanskikh` SSoT links, and the `httpx.MockTransport` vs. live `Ollama` disclaimer in `docs/ENGINEERING_PROFILE.md`.
- **Traceability:** `BUG-013`, `CAPA-015`, `CAPA-016`, `CAPA-011` (`pyproject.toml` bumped to `0.10.2`).

### Added & Changed
- `src/abstract_ops/contracts.py`, `src/abstract_ops/server.py`, `src/abstract_ops/cegis.py`: Unique `rule_id` `@model_validator`, `1 <= max_iters <= 20` guard on `synthesize_verified_policy`, and `asyncio.to_thread(store.record, verdict)` offloading.
- `tests/test_bug008_priority_semantics.py`: Added `BUG-013` regression tests for duplicate `rule_id` rejection, out-of-bounds `max_iters` rejection, and `asyncio.to_thread` offloading.
- `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.github/workflows/ci.yml`: PEP 517 build metadata, `0.10.2` version bump, named Docker volume `audit_data:/app/data`, Linux `host-gateway`, container QA assets, and `/Users/` SBOM hygiene check.
- `tests/test_release_hygiene.py`, `tests/test_docs_quality.py`, `tests/test_sbom_and_contracts.py`: Generic `/(?:home|Users)/[A-Za-z0-9._-]+/` leak regex with synthetic fixtures and non-`.git` fallback, `OLLAMA_URL` alignment, and `0.10.2` version parity assertion.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/ENGINEERING_PROFILE.md`, `CHANGELOG.md`: Compact `RuleSetProposal` JSON example, fixed 4-field domain disclosure, MCP server command, `v0.10.2` ADR sync, accurate MCP tool names/counts, SSoT links, and explicit mock-vs-live disclaimer.

### Verification Evidence
- `./scripts/run_logged.sh v0102_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh v0102_mypy -- .venv/bin/mypy src tests --strict`: `Success: no issues found in 16 source files` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh v0102_pytest -- .venv/bin/pytest -v -m "not integration"`: `54 passed, 1 deselected` (`EXIT_CODE: 0`).
- `PYTHONPATH=src AUDIT_DB_PATH=:memory: .venv/bin/python -m abstract_ops.cegis --offline-demo`: `Converged: True in 2 iteration(s)` (`OFFLINE MOCK-TRANSPORT DEMO`).

## [0.10.1] - 2026-11-29 — BUG-008, BUG-009, CAPA-014 & FEAT-011: Priority-Ordered Z3 Semantics, DuckDB Concurrency, Hygiene & Standalone Onboarding
### Objective & Risk Mitigated
- **Closed Residual Risk (`BUG-008`):** Replaced independent pairwise rule checks with priority-ordered effective activation (`cond_i AND NOT OR_{p_k > p_i} cond_k`) in `src/abstract_ops/verifier.py`, catching unequal-priority `ALLOW`/`DENY` shadowing, intermediate opposite-effect interception, and extracting real `Z3` `unsat_core()` labels alongside concrete counterexamples; aligned `DEFAULT_MAX_ITERS = 5` across `contracts.py`, `cegis.py`, and `server.py`.
- **Closed Residual Risk (`BUG-009`):** Eliminated `duckdb.IOException` under missing nested directories and concurrent `FastMCP` calls by bootstrapping `Path(db_path).parent.mkdir(parents=True, exist_ok=True)` and serializing file-backed `DuckDB` operations with a per-path `threading.Lock` and retry backoff in `src/abstract_ops/store.py`.
- **Closed Residual Risk (`CAPA-014` & `FEAT-011`):** Translated remaining Russian docstrings/comments across `src/` and `tests/` to technical English, extended `tests/test_docs_quality.py` to scan all tracked `*.py` files for Cyrillic (skipping `audits/`) and reject duplicate `CHANGELOG.md` headers, deduplicated repeated `[0.6.0]` sections, modernized standalone `Dockerfile` (`python:3.12-slim`, non-root `USER appuser`) and `docker-compose.yml` with an offline demo entrypoint (`--offline-demo`), and documented honest separation between mock-transport CI metrics and live LLM CEGIS runs in `README.md` and `docs/ARCHITECTURE.md`.
- **Traceability:** `BUG-008`, `BUG-009`, `CAPA-014`, `FEAT-011`, `CAPA-011` (`pyproject.toml` bumped to `0.10.1`).

### Added & Changed
- `src/abstract_ops/contracts.py`, `src/abstract_ops/verifier.py`, `src/abstract_ops/cegis.py`, `src/abstract_ops/server.py`: Priority-ordered effective activation in `Z3`, genuine `unsat_core()` diagnostics (`PolicyAuditVerdict.unsat_cores`), shared `DEFAULT_MAX_ITERS = 5`, `--offline-demo` standalone mode, and English-only docstrings/comments.
- `src/abstract_ops/store.py`: Parent-directory creation for file-backed `DuckDB` paths and per-path `threading.Lock` with retry backoff on transient lock contention.
- `tests/test_bug008_priority_semantics.py` & `tests/test_bug009_duckdb_concurrency.py`: Regression suites covering unequal-priority shadowing, MFA guard precedence, intermediate opposite-effect shadowing, `unsat_core()` extraction, `max_iters` alignment, nested directory bootstrap, and multi-threaded `DuckDB` writes.
- `Dockerfile`, `docker-compose.yml`, `README.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`, `tests/test_docs_quality.py`, `pyproject.toml`, `tests/test_sbom_and_contracts.py`: Standalone `python:3.12-slim` non-root containerization, business-first onboarding docs, full-tree `*.py` Cyrillic & duplicate-header gate, and `0.10.1` version sync.

### Verification Evidence
- `./scripts/run_logged.sh v0101_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh v0101_mypy_src -- .venv/bin/mypy --strict src`: `Success: no issues found in 7 source files` (`EXIT_CODE: 0`); `.venv/bin/mypy src tests --strict`: `Success: no issues found in 16 source files` (`EXIT_CODE: 0`).
- `./scripts/run_logged.sh v0101_pytest -- .venv/bin/pytest -m "not integration"`: `47 passed, 1 deselected` (`EXIT_CODE: 0`).
- `PYTHONPATH=src AUDIT_DB_PATH=:memory: .venv/bin/python -m abstract_ops.cegis --offline-demo`: `Converged: True in 2 iteration(s)` (`OFFLINE MOCK-TRANSPORT DEMO`).

## [0.10.0] - 2026-11-23 — CR-029..CR-031: Cross-Agent Traceability, Red-Teaming, Business UAT & Version Sync
### Objective & Risk Mitigated
- **Closed Residual Risk:** Synchronized `abstract-ops` package metadata and cross-cluster contract assertions to `v0.10.0` (`CAPA-011`) while verifying Hop-2 `FastMCP` `stdio` worker compatibility with W3C `trace_id` propagation (`CR-029` / `FEAT-003`), `PyRIT` MFA/collision/shadowing red-teaming (`CR-030` / `FEAT-004`), and Business UAT workflow `UAT-2` (`CR-031` / `FEAT-005`).
- **Traceability:** Change Requests `CR-029`, `CR-030`, and `CR-031` (`pyproject.toml`, `tests/test_sbom_and_contracts.py`).

### Added & Changed
- `pyproject.toml` & `tests/test_sbom_and_contracts.py` (`CAPA-011`): Updated `[project].version` and cluster contract version assertion to `"0.10.0"`.

### Verification Evidence
- `./scripts/run_logged.sh v0100_verify -- bash -c '.venv/bin/ruff check src tests && .venv/bin/mypy src tests --strict && .venv/bin/pytest -v -m "not integration"'`: `All checks passed!`, `Success: no issues found in 14 source files`, `36 passed, 1 deselected`.

## [0.9.0] - 2026-11-23 — CR-026: Shared `CycloneDX` PEP 610 `file://` Sanitizer CLI Integration
### Objective & Risk Mitigated
- **Closed Residual Risk:** Replaced local inline PEP 610 `file://` SBOM sanitization in `tests/test_sbom_and_contracts.py` with delegation to the shared `sandbox_init.sbom` sanitizer CLI (`CAPA-007`) while retaining an isolated single-repo CI fallback.
- **Traceability:** Change Request `CR-026` (`tests/test_sbom_and_contracts.py`).

### Added & Changed
- `tests/test_sbom_and_contracts.py` (`CR-026` / `CAPA-007`): Invokes `python -m sandbox_init.sbom --input ... --output ... --verify --format summary` from sibling `sandbox-init/src` during two-run `CycloneDX` SBOM reproducibility and host-path hygiene verification.

### Verification Evidence
- `./scripts/run_logged.sh cr026_ruff -- .venv/bin/ruff check src tests`: `All checks passed!` (`0` errors).
- `./scripts/run_logged.sh cr026_mypy -- .venv/bin/mypy src tests --strict`: `Success: no issues found in 14 source files`.
- `./scripts/run_logged.sh cr026_pytest -- .venv/bin/pytest -v -m "not integration"`: `36 passed, 1 deselected`.

## [0.8.0] - 2026-11-23 — CR-022 & CR-023: Cross-Cluster Z3 Contract, SBOM Gate & Rubric Sign-Off
### Objective & Risk Mitigated
- **Closed Residual Risk:** Enforced cross-cluster Z3 RAM budget invariants (`hippo` 24 GiB / `rhino` 16 GiB), 12-tool FastMCP namespace disjointness, deterministic `CycloneDX` SBOM reproducibility, and grammar-constrained live Ollama documentation rubric evaluation (`>= 4/5`).
- **Traceability:** Change Requests `CR-022` and `CR-023` (`BUG-003` / `CAPA-006`) merged via `--no-ff`; release `v0.8.0`.

### Added & Changed
- `pyproject.toml` & `.github/workflows/ci.yml` (`CR-022`): Bump version to `0.8.0`, add `cyclonedx-bom>=7.2.0`, and verify two-run `CycloneDX` SBOM determinism and path hygiene in CI.
- `tests/test_sbom_and_contracts.py` (`CR-022`): Cross-cluster Z3 SAT/UNSAT budget solver, 12-tool FastMCP namespace disjointness check, and `CycloneDX` SBOM reproducibility gate.
- `tests/test_docs_quality.py` (`CR-023` / `BUG-003` / `CAPA-006`): Upgraded `_judge_doc_with_ollama` to JSON Schema grammar-constrained decoding (`DocRubricScore.model_json_schema()`, `temperature=0.0`, `timeout=180.0`).

### Verification Evidence
- `ruff check src tests` & `mypy src tests --strict`: `0` issues across all source and test modules.
- `pytest -m "not integration"`: `36 passed` (including `CR-022` Z3 cluster and `CycloneDX` SBOM gates).
- `pytest -v -m integration`: `1 passed` against live `hippo` Ollama (`qwen2.5-coder:7b`) and `rhino` PostgreSQL.

## [0.7.0] - 2026-11-23 — CR-017..CR-021: Engineering Profiles, SSoT Governance & Auditor Fix
### Objective & Risk Mitigated
- **Closed Residual Risk:** Eliminated cross-repository inconsistency in how theoretical foundations, library versions, workstation environment, SDLC/QA processes, and empirical benchmark metrics are presented to technical reviewers; enforced structural compliance via automated AST/regex quality gates.
- **Traceability:** Change Request `CR-017` implemented across `abstract-ops` (`docs/ENGINEERING_PROFILE.md`, `README.md`, `tests/test_docs_quality.py`, `RELEASES.md`).

### Added
- `docs/ENGINEERING_PROFILE.md`: Standardized 5-section engineering dossier (`1. Concepts and Theories`, `2. Frameworks and Libraries`, `3. Dev Tools and Environment`, `4. Processes and Procedures`, `5. Test Approach, Tools, Environment & Metrics`).
- `README.md`: Added direct navigation link to `docs/ENGINEERING_PROFILE.md`.
- `tests/test_docs_quality.py`: Added mandatory file, 5-heading structural assertions, signal density checks, and `2` new seeded defect counterexamples (`missing_engineering_profile`, `missing_profile_section`).

- `DEVPROCESS.md` & `tests/test_docs_quality.py` (`CR-019` / `CAPA-003`): Enforced `<= 1.5 KiB` PTY paste cap and `logs/` summary cap.

- `README.md` & SSoT Migration (`CR-020` / `CAPA-004`): Consolidated shared governance docs (`DEVPROCESS.md`, `RELEASES.md`, `docs/DEFECTS_AND_CAPA.md`, `docs/releases/*`) into `spanskikh/spanskikh` and linked canonical URLs.
- `tests/test_docs_quality.py` (`CR-021` / `BUG-002` / `CAPA-005`): Fixed Markdown auditor to scan all tracked `*.md` files recursively for Cyrillic/placeholders and enforce `CLUSTER_DOC_DUPLICATE`.

### Verification Evidence
- `ruff check .` & `mypy --strict`: `0` issues across all source and test modules.
- `pytest -m "not integration"`: All unit, contract, hygiene, and documentation quality tests green (`+2` new counterexample cases).

## [0.6.0] - 2026-11-22 — CR-014, CR-015 & CR-016: Pre-Public Hygiene Gate, Portfolio Sync & Public CI / CycloneDX Activation
### Objective & Risk Mitigated
- **Closed Residual Risk:** Enforced automated pre-public secret/PII hygiene checks, synchronized `README.md` and `docs/ARCHITECTURE.md` with adversarial CEGIS verification metrics (`0` false `SAT` across `180` specs, `2`-iteration convergence), and activated GitHub Actions CI + `CycloneDX` SBOM generation.
- **Traceability:** Branches `feat/cr-014-release-hygiene-gate` (`ae63909`), `feat/cr-015-portfolio-landing-sync` (`f1c369f`), and `CR-016` CI promotion merged via `--no-ff`; releases `v0.6.0`.

### Added
- `tests/test_release_hygiene.py`: Pre-public tracked-file secret/PII scanner and CI readiness assertions.
- `docs/ci/ci.yml` -> `.github/workflows/ci.yml` & `scripts/publish_to_github.sh`: Automated CI verification and `CycloneDX` SBOM artifact generation.
- `README.md` & `docs/ARCHITECTURE.md`: Added empirical adversarial and property-fuzzing benchmark table.

### Verification Evidence
- `./scripts/run_logged.sh cr015_ruff`: `All checks passed!`
- `./scripts/run_logged.sh cr015_mypy`: `Success: no issues found in 13 source files`
- `./scripts/run_logged.sh cr015_pytest`: `32 passed, 1 deselected`

## [0.5.0] - 2026-11-22 — CR-010, CR-012 & CR-013: FastMCP `stdio` Contract Harness & Adversarial Policy Fuzzing Gate
### Objective & Risk Mitigated
- **Closed Residual Risk:** Proved that the Z3 policy auditor and CEGIS repair loop reject 100% of adversarial MFA bypasses, priority collisions, boundary off-by-one overlaps, and shadowed rules within bounded CPU iterations (`<= 3`), while enforcing strict MCP `stdio` JSON-RPC contracts.
- **Traceability:** Branches `feat/cr-010-mcp-stdio-contracts` and `feat/cr-012-adversarial-cegis-gate` (`cae824d`) merged via `--no-ff`; releases `v0.5.0`.

### Added
- `tests/test_mcp_contracts.py`: Real `mcp.client.stdio` discovery, JSON schema checks, `SAT`/`UNSAT` Z3 policy audit verification, and malformed payload rejection for `audit_policy_ruleset` and `synthesize_verified_policy`.
- `src/abstract_ops/adversarial.py`, `src/abstract_ops/store.py` & `tests/test_adversarial_cegis.py`: Deterministic adversarial corpus generator (`60` specs across 4 attack categories), `Hypothesis` property fuzzing (`120` randomized MFA-bypass and boundary-collision specs), CEGIS convergence benchmark (`cegis_benchmarks` table in `DuckDB`), and full audit trail (`120` Z3 verdicts persisted in `policy_audits`).
- `DEVPROCESS.md` & `docs/DEFECTS_AND_CAPA.md` (`CAPA-002`): Codified normative SDLC and English-only Git governance.

### Verification Evidence
- `./scripts/run_logged.sh cr012_ruff` (`logs/20261122-160233_cr012_ruff.log`): `All checks passed!`
- `./scripts/run_logged.sh cr012_mypy` (`logs/20261122-160233_cr012_mypy.log`): `Success: no issues found in 12 source files`
- `./scripts/run_logged.sh cr012_pytest` (`logs/20261122-160234_cr012_pytest.log`): `24 passed, 1 deselected` (`0` false `SAT` across `60` adversarial + `120` Hypothesis specs; CEGIS convergence in `2` iterations).

## [0.4.0] - 2026-11-22 — CR-009: Dev-Process Auditability, Execution Logging & Release Retrospectives
### Objective & Risk Mitigated
- **Closed Residual Risk:** Eliminated loss of iterative engineering history, unlogged local execution runs, and missing post-release retrospectives across `abstract-ops` by introducing deterministic `.stdout`/`.stderr`/`.log` capture, versioned `docs/dev-log/` artifacts, and mandatory release retrospectives enforced by automated mutation tests.
- **Traceability:** Branch `feat/cr-009-dev-process-auditability` merged via `--no-ff`; releases `v0.4.0`.

### Added
- `scripts/run_logged.sh` & `tests/test_run_logged.py`: POSIX execution wrapper capturing ISO-8601 start/end timestamps, duration, exit codes, and split `.stdout`, `.stderr`, and `.log` artifacts in gitignored `logs/`.
- `docs/dev-log/`: Versioned raw patch/script artifact history (`20261122-130500_cr-009_install-run-logged.sh`, `20261122-130800_cr-009_enforce-release-retrospectives.py`).
- `docs/releases/v0.3.0-retrospective.md` & `tests/test_docs_quality.py`: Post-release retrospective capturing Lessons Learned, Rejected Ideas, Unlucky Probe-Runs, and Release Chat Digest, enforced by an 8th seeded mutation counterexample (`missing_retrospective_section`).

### Verification Evidence
- `./scripts/run_logged.sh cr009_final_gate`: `ruff check src tests` (`All checks passed!`), `mypy src tests --strict` (`Success: no issues found`), `pytest -v -m "not integration"` (`16 passed, 1 deselected`).

## [0.3.0] - 2026-11-22 — CR-008: Documentation Quality Gates, Mutation Counterexamples & Live Rubric Evaluation
### Objective & Risk Mitigated
- **Closed Residual Risk:** Eliminated documentation drift, broken relative links, unclosed Mermaid diagrams, unresolved placeholders, and hollow marketing claims across `abstract-ops` through deterministic structural/style/market-value checks, 7 seeded negative mutation counterexamples, and live `Ollama` rubric grading.
- **Traceability:** Branch `feat/cr-008-docs-quality-tests` merged via `--no-ff`; releases `v0.3.0`.

### Added
- `docs/ARCHITECTURE.md`: Added Level-2 domain architecture with Mermaid topology, ADRs, and trade-off/risk control matrix.
- `tests/test_docs_quality.py`: `DocQualityAuditor` (`Pydantic v2`), 7 parametrized negative mutation counterexamples (`MISSING_REQUIRED_FILE`, `LANGUAGE_DRIFT_CYRILLIC`, `MISSING_REQUIRED_SECTION`, `PLACEHOLDER_LEAK`, `BROKEN_MERMAID_BLOCK`, `BROKEN_RELATIVE_LINK`, `LOW_MARKET_SIGNAL_OR_HYPE`), and `@pytest.mark.integration` live `Ollama` rubric test (`num_ctx=2048`, `num_predict=160`, `timeout=180.0` tuned for CPU inference on `hippo`).
- `pyproject.toml`: Standardized version `0.3.0`, `[project.optional-dependencies] dev`, `pythonpath = ["src"]`, and `@pytest.mark.integration` marker.

### Verification Evidence
- `ruff check src tests`: `All checks passed!`
- `mypy src tests --strict`: `Success: no issues found`
- `pytest -v -m "not integration"`: `14 passed, 1 deselected` (including all 7 seeded mutation counterexamples)
- `pytest -v -m "integration"`: `1 passed, 14 deselected` (live `Ollama` rubric >= 4/5 on real docs and <= 2/5 on weak counterexample)

## [0.3.0-cr006] - 2026-11-22 — CR-006: Offline GitHub Actions CI & CycloneDX SBOM Blueprints
### Objective & Risk Mitigated
- **Closed Residual Risk:** Standardized pre-release verification (`ruff`, `mypy --strict`, `pytest -m "not integration"`) and supply-chain `CycloneDX` SBOM generation across `abstract-ops` without triggering premature CI runs while the repository remains private.
- **Traceability:** Branch `feat/cr-006-ci-blueprints` merged via `--no-ff`.

### Added
- `docs/ci/ci.yml`: Staged GitHub Actions workflow (`uv`, `ruff`, `mypy --strict`, `pytest`, `cyclonedx-py` SBOM artifact upload).
- `scripts/publish_to_github.sh`: Deterministic pre-flight and promotion script (`git mv docs/ci/ci.yml .github/workflows/ci.yml` + `gh repo edit --visibility public`).

### Verification Evidence
- `docs/ci/ci.yml` YAML indentation validated and staged cleanly; `.github/workflows/` kept absent until public release.

## [0.2.0] - 2026-11-21 — CR-002: Z3 Rule Dominance & Shadowing Detection
### Objective & Risk Mitigated
* **Closed Residual Risk:** Prevented silent policy bloat and unobservable logic masking where a specific rule is completely subsumed by a broader rule with the same `ALLOW`/`DENY` effect (`UNSAT(e_2 and not e_1)`).
* **Traceability:** Branch `feat/cr-002-rule-shadowing-detection` merged via `--no-ff` (`c364e28`).

### Added
* `src/abstract_ops/verifier.py`: Formal Z3 subsumption/shadowing check across all reachable same-effect rule pairs (`priority_1 >= priority_2`), extracting concrete witness vectors on violation.
* `tests/test_policy_auditor.py`: `test_detects_shadowed_redundant_rule` verifying detection of subsumed lower-priority rules.

### Verification Evidence
* `ruff check src tests`: `All checks passed!`
* `mypy src tests` (`--strict`): `0` issues across `7` source files.
* `pytest -v`: `6 passed` (100% detection of dead rules, `ALLOW`/`DENY` collisions, MFA breaches, and shadowed rules).

## [0.1.0] - 2026-11-21 — Policy Auditor & CEGIS Baseline
* Initial Z3 SMT rule-set compiler, reachability/disjointness/MFA security invariant checks, CEGIS repair loop, and `DuckDB` audit trail.
