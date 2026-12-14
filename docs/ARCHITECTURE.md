# Architecture & Formal Verification Design — `abstract-ops`

Domain-level architecture for declarative RBAC / financial underwriting policy auditing (CEGIS) and CycloneDX `1.6+` Post-Quantum Cryptography (`PQC`) readiness verification (`v2.0.0`) via `Z3` SMT. Part of the [`spanskikh`](https://github.com/spanskikh/spanskikh) neuro-symbolic cluster.

## 1. Component Topology & CEGIS Control Loop

```mermaid
flowchart LR
    SPEC[Natural Language Policy Spec] --> LLM[Synthesizer: Ollama or Mock Transport]
    LLM -->|Pydantic RuleSetProposal| COMP[Z3 Priority-Ordered Compiler]
    COMP --> INV1[1. Intrinsic Reachability + unsat_core]
    COMP --> INV2[2. Effective Activation: cond_i AND NOT OR_higher]
    COMP --> INV3[3. Equal-Priority Effective Disjointness]
    COMP --> INV4[4. Effective MFA Guardrail: ext AND NOT mfa -> NOT ALLOW]
    INV1 & INV2 & INV3 & INV4 -->|SAT| DUCK[(Thread-Safe DuckDB Audit Log)]
    INV1 & INV2 & INV3 & INV4 -->|UNSAT + Witness + unsat_core| LLM
```

## 2. Architecture Decision Records (ADR)

- **ADR-ABS-001 (Priority-Ordered Effective Activation, `BUG-008`):** Every rule `i` is evaluated under strict priority precedence `eff_i = cond_i AND NOT OR_{p_k > p_i} cond_k`. Checking `SAT(domain AND eff_i)` detects both same-effect subsumption and cross-effect/multi-rule shadowing (such as an intermediate `DENY` rule intercepting traffic before a lower-priority `ALLOW` rule), while evaluating the MFA invariant on `eff_i` correctly honors higher-priority `DENY` guards.
- **ADR-ABS-002 (Authentic Z3 `unsat_core()` & Concrete Witnesses):** Every unsatisfiable reachability or shadowing check uses `Solver.assert_and_track` to extract minimal `Z3` `unsat_core()` labels alongside concrete witness vectors (`counterexample`) rather than placeholder strings.
- **ADR-ABS-003 (Strict Schema Boundary, Unique `rule_id` & Bounded `max_iters`, `BUG-013`):** `Pydantic v2` enforces the fixed `v0.10.x` 4-field domain schema (`clearance_level`, `amount`, `is_external`, `mfa_verified`), rejects malformed operators, out-of-bounds priorities, and duplicate `rule_id` values (`@model_validator(mode="after")` on `RuleSetProposal`) before `Z3` compilation; `contracts.DEFAULT_MAX_ITERS = 5` is shared across `cegis.py` and `server.py`, and `synthesize_verified_policy` enforces `1 <= max_iters <= 20`.
- **ADR-ABS-004 (Thread-Safe DuckDB Persistence & Async Offload, `BUG-009` / `BUG-013`):** `PolicyAuditStore` creates missing parent directories for file-backed `AUDIT_DB_PATH` targets (`:memory:` excluded) and serializes file-backed DuckDB access through a per-path `threading.Lock` with short retry backoff on transient `duckdb.IOException`. `run_policy_cegis` offloads `store.record(verdict)` via `await asyncio.to_thread(store.record, verdict)` so file I/O and lock backoff do not block the `asyncio` event loop.
- **ADR-ABS-005 (CycloneDX `1.6+` CBOM & Z3 `PQC-INV-01..05` Anti-Spoofing Gate, `v2.0.0` / `CR-044`):** `cbom_contracts.py` validates CycloneDX `1.6+` `cryptoProperties` strictly (`extra="forbid"`, unique `bom_ref`, integer `0..5` NIST levels). `pqc_verifier.py` checks `PQC-INV-01..05` with tracked `Z3` assertions (`unsat_core()` + concrete witness) against authoritative algorithm tables so classical algorithms (`RSA-2048`, `ECDSA-P256`) cannot spoof NIST quantum levels and hidden broken primitives (`SHA-1`) inside hybrid chains are caught deterministically. `server.py::abstract_verify_cbom_pqc_readiness` is strictly read-only, while `store.py` provides `cbom_pqc_audits` persistence and SQL migration readiness matrices.
- **ADR-ABS-006 (Manifest-Driven Cross-Cluster MCP Contract Parity, `CR-048` / `CAPA-020`):** `tests/test_sbom_and_contracts.py` loads canonical sibling tool registries (`28` disjoint tools across `6` product/orchestrator repos including `telemetry-ops` and `logistics-ops` `v2.0.0`) and exact versions from sibling `../spanskikh/cluster_manifest.json` via stdlib `json`, with an embedded `28`-tool fallback snapshot preserving zero-external-dependency standalone CI/Docker execution (`CAPA-015`).

## 3. Trade-offs & Risk Control Matrix

| Risk | Impact | Deterministic Control |
| :--- | :--- | :--- |
| **Pairwise Rule Complexity `O(N^2)`** | Solver latency grows quadratically with rule count. | Bounded `RuleSetProposal.rules` (`1..32` rules per policy) keeps `Z3` checks well under `50 ms` on CPU; partition large policies by domain. |
| **Duplicate `rule_id` Tracking Literal Collision & Unbounded `max_iters` (`BUG-013`)** | Duplicate IDs crash `Z3` `assert_and_track()`; unbounded `max_iters` enables DoS or zero-step calls. | `@model_validator(mode="after")` rejects duplicate `rule_id`s at the `Pydantic v2` boundary; `synthesize_verified_policy` enforces `1 <= max_iters <= 20`. |
| **LLM Repair Oscillation / Non-Convergence** | Live `Ollama` synthesis may fail to repair complex policies. | Grammar-constrained `model_json_schema()`, `temperature=0.0`, deterministic seeds, and strict `DEFAULT_MAX_ITERS = 5` fail-closed termination (`converged=False`) with full `DuckDB` audit history. |
| **Conflating Mock CI Benchmarks with Live LLM Accuracy** | Misleading convergence claims if mock-transport runs are presented as live LLM results. | `README.md`, `docs/ENGINEERING_PROFILE.md`, and `cegis.py --offline-demo` explicitly distinguish deterministic `httpx.MockTransport` CI benchmarks (`0` false `SAT` on `180` Z3 cases) from stochastic live `Ollama` synthesis runs. |
| **Concurrent DuckDB File Lock Contention & Event-Loop Blocking** | Parallel `FastMCP` tool calls raise `duckdb.IOException` or stall `asyncio`. | Per-path `threading.Lock`, retry backoff, `asyncio.to_thread(store.record, verdict)` offloading, named Docker volume `audit_data:/app/data` (`CAPA-015`), and `ThreadPoolExecutor` concurrency tests (`test_bug009_duckdb_concurrency.py`). |
| **PQC Downgrade, Expired Cutover & CBOM Level Spoofing (`CR-044`)** | Classical algorithms claiming NIST level 5, hidden `SHA-1` in hybrid chains, or duplicate `bom_ref` bypass migration gates. | Strict `Pydantic v2` (`extra="forbid"`, unique `bom_ref`) + Z3 `PQC-INV-01..05` authoritative truth-table proofs + read-only `abstract_verify_cbom_pqc_readiness` + `60`-case `Hypothesis` monotonicity suite. |
