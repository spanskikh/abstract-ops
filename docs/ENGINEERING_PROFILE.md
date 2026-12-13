# Engineering Profile — `abstract-ops`

> **Architectural Role:** Formal Policy & Rule-Set Auditor with Counterexample-Guided Inductive Synthesis (`CEGIS`) (`B1` Maturity Tier)

## 1. Concepts and Theories
- **Satisfiability Modulo Theories (`SMT`):** Translates declarative access/operational policy rules into first-order logic formulas over finite and unbounded domains to prove consistency (`SAT`) or detect contradictions (`UNSAT`).
- **Counterexample-Guided Inductive Synthesis (`CEGIS`):** Iteratively pairs a candidate rule synthesizer with a `Z3` deductive verifier; whenever `Z3` returns `UNSAT` or detects rule shadowing/conflict, the extracted minimal counterexample guides automated rule repair until convergence.
- **Static Policy Anomaly Taxonomy:** Formally detects unreachable/shadowed rules, overlapping contradictory actions, and missing default-deny invariants without relying on heuristic string matching.
- **Property-Based Adversarial Fuzzing:** Uses `Hypothesis` state/strategy generators to synthesize malformed, boundary, and adversarial rule sets, asserting zero false `SAT` verdicts.

## 2. Frameworks and Libraries
| Layer | Technology | Version / Spec | Role in `abstract-ops` |
| :--- | :--- | :--- | :--- |
| **Formal Solver** | `z3-solver` | `>=4.13.0` | Encodes priority-ordered effective activation, proves rule subsumption/conflict, extracts `unsat_core()` labels and counterexample models. |
| **Contracts & AST** | `pydantic` | `>=2.9.0` (v2) | Typed 4-field policy AST nodes, unique `rule_id` (`BUG-013`), strict CycloneDX `1.6+` CBOM models (`extra="forbid"`, unique `bom_ref`), and structured verdict payloads. |
| **Agent Protocol** | `fastmcp` | `>=2.0.0` | Exposes `audit_policy_ruleset`, `synthesize_verified_policy`, and read-only `abstract_verify_cbom_pqc_readiness` over `stdio` JSON-RPC (`python -m abstract_ops.server`). |
| **Telemetry Store** | `duckdb` | `>=1.1.0` | Thread-safe, `asyncio.to_thread`-offloaded audit log for `Z3` verdicts, `CEGIS` benchmarks, and `cbom_pqc_audits` migration readiness matrices. |
| **Fuzzing & QA** | `hypothesis`, `pytest`, `mypy`, `ruff` | Python `>=3.12` | Property-based adversarial policy (`180` specs) and PQC CBOM (`60` specs) generation, `--strict` typing across `19` source files (`src/` + `tests/`). |

## 3. Dev Tools and Environment
- **Workstation & Cluster Runtime:** Calculate Linux Desktop (KDE, Kernel `6.18+`) on Intel Core i5-9500 (6C/6T, AVX2, `24 GiB` / `16 GiB` RAM), executing deterministic offline verification loops; standalone `python:3.12-slim` non-root Docker Compose packaging with named volume `audit_data:/app/data`.
- **Local LLM & Diagnostic Tooling:** Local `Ollama` runtime (`OLLAMA_URL`, default `http://127.0.0.1:11434`) for live policy synthesis and documentation rubric checks; `Mermaid` state/flow diagrams for `CEGIS` loop visualization.
- **CI/CD & Supply Chain:** GitHub Actions pipeline (`.github/workflows/ci.yml`) running `ruff check src tests`, `mypy src tests --strict`, `pytest -v -m "not integration"`, and PEP 610-sanitized `CycloneDX` SBOM artifact export.

## 4. Processes and Procedures
- **Explicit Goals, Implicit Constraints & Non-Claims (`CAPA-018` / `FEAT-012`):** Guarantees mathematically sound RBAC and underwriting rule-set verification (dead rules, priority shadowing, `ALLOW`/`DENY` collisions, external MFA enforcement) within a fixed 4-field schema (`1..32` rules, `1 <= max_iters <= 20`, local-first zero paid cloud APIs, `< 50 ms` solver envelope). Explicit non-claims: custom attribute schemas are out of scope for `v1.0.0`, and offline `MockTransport` CI harnesses verify solver/loop plumbing rather than live LLM accuracy.
- **Success Criteria, Risks & Mitigations:** Exit gates enforce `0` false `SAT` across `180` adversarial + `Hypothesis` specs, `0` `ruff`/`mypy --strict` errors, and deterministic `unsat_core()` witnesses. Failure modes (priority shadowing, duplicate `rule_id` solver crashes, unbounded synthesis loops, concurrent `DuckDB` lock conflicts) are mitigated deterministically via effective-activation Z3 encoding, Pydantic uniqueness validators, bounded `max_iters`, and thread-locked `asyncio.to_thread` writes (dual-audience demos in [`README.md`](../README.md)).
- **Closed-Loop `CEGIS` Audit Protocol:** Every policy synthesis request runs inside a bounded `CEGIS` loop (`DEFAULT_MAX_ITERS = 5`, MCP guard `1 <= max_iters <= 20`) and requires a `Z3` `SAT` verdict before promotion; unverified candidates fail closed (`converged=False`).
- **Zero-Trust LLM Boundary:** Any LLM-proposed `RuleSetProposal` is treated strictly as an untrusted candidate and must pass `Pydantic v2` schema + unique `rule_id` validation plus `Z3` priority-ordered verification.
- **Traceable CR & SSoT Release Governance:** Local release history (`CHANGELOG.md`) and design records (`docs/ARCHITECTURE.md`) synchronize with the central cluster Single Source of Truth in [`spanskikh/spanskikh`](https://github.com/spanskikh/spanskikh) ([`DEVPROCESS.md`](https://github.com/spanskikh/spanskikh/blob/main/DEVPROCESS.md), [`RELEASES.md`](https://github.com/spanskikh/spanskikh/blob/main/RELEASES.md), [`docs/DEFECTS_AND_CAPA.md`](https://github.com/spanskikh/spanskikh/blob/main/docs/DEFECTS_AND_CAPA.md), [`docs/releases/`](https://github.com/spanskikh/spanskikh/tree/main/docs/releases)), enforced by `tests/test_docs_quality.py` and `tests/test_release_hygiene.py`.

## 5. Test Approach, Tools, Environment & Metrics
- **Tests & Metrics — Verification Pyramid:**
  1. *Adversarial & Property Fuzzing:* `60` deterministic adversarial specs (`src/abstract_ops/adversarial.py`) + `120` `Hypothesis` property fuzzing cases (`tests/test_adversarial_cegis.py`) + `80` threshold-disjointness property cases (`tests/test_policy_auditor.py`).
  2. *Priority Semantics, Input Guards & Concurrency:* Regression suites (`test_bug008_priority_semantics.py`, `test_bug009_duckdb_concurrency.py`) verifying effective activation, `unsat_core()` labels, duplicate `rule_id` rejection, `max_iters` bounds, `asyncio.to_thread` offloading, and multi-threaded `DuckDB` writes.
  3. *MCP `stdio`, SBOM & Doc Quality Gates:* End-to-end `FastMCP` `stdio` JSON-RPC contracts, two-run `CycloneDX` SBOM reproducibility, full-tree `*.md`/`*.py` Cyrillic/hygiene checks, and generic path-leak scanning.
- **Empirical Baseline Metrics (`v2.0.0`):**
  - **Deterministic `Z3` False `SAT` Rate:** `0` false `SAT` verdicts across `180` adversarial/Hypothesis policy specs and `60` Hypothesis CBOM PQC monotonicity/cutover specs (`PQC-INV-01..05`, `0.0%` escape rate against the real `Z3` SMT verifier).
  - **Mock-Transport CI vs. Live `Ollama` Disclaimer:** The `2`-iteration `CEGIS` repair metric in `test_adversarial_cegis.py` and `--offline-demo` executes against deterministic `httpx.MockTransport` fixtures to verify verifier soundness, counterexample feedback injection, and `DuckDB` persistence in CI — it does **not** measure live LLM synthesis accuracy. Live local `Ollama` (`qwen2.5-coder:7b`, `temperature=0.0`, `DEFAULT_MAX_ITERS = 5`) runs are stochastic (`1..5` iterations or fail-closed `converged=False`).
  - **Offline Fast Suite:** `75 passed, 1 deselected`, `0` `ruff` errors, `0` `mypy --strict` errors across `19` source files (`src/` + `tests/`).
