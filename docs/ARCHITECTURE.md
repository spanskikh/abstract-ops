# Architecture & Formal Verification Design — `abstract-ops`

Domain-level architecture for declarative RBAC and financial underwriting policy auditing via Counterexample-Guided Inductive Synthesis (CEGIS) and priority-ordered `Z3` SMT verification. Part of the [`spanskikh`](https://github.com/spanskikh/spanskikh) neuro-symbolic cluster.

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
- **ADR-ABS-003 (Strict Schema Boundary & Consistent Iteration Budget):** `Pydantic v2` rejects malformed operators or out-of-bounds priorities before `Z3` compilation, and `contracts.DEFAULT_MAX_ITERS = 5` is shared across `cegis.py` and `server.py`.
- **ADR-ABS-004 (Thread-Safe DuckDB Persistence, `BUG-009`):** `PolicyAuditStore` creates missing parent directories for file-backed `AUDIT_DB_PATH` targets (`:memory:` excluded) and serializes file-backed DuckDB access through a per-path `threading.Lock` with short retry backoff on transient `duckdb.IOException`.

## 3. Trade-offs & Risk Control Matrix

| Risk | Impact | Deterministic Control |
| :--- | :--- | :--- |
| **Pairwise Rule Complexity `O(N^2)`** | Solver latency grows quadratically with rule count. | Bounded `RuleSetProposal.rules` (`1..32` rules per policy) keeps `Z3` checks well under `50 ms` on CPU; partition large policies by domain. |
| **LLM Repair Oscillation / Non-Convergence** | Live `Ollama` synthesis may fail to repair complex policies. | Grammar-constrained `model_json_schema()`, `temperature=0.0`, deterministic seeds, and strict `DEFAULT_MAX_ITERS = 5` fail-closed termination (`converged=False`) with full `DuckDB` audit history. |
| **Conflating Mock CI Benchmarks with Live LLM Accuracy** | Misleading convergence claims if mock-transport runs are presented as live LLM results. | `README.md` and `cegis.py --offline-demo` explicitly distinguish deterministic `httpx.MockTransport` CI benchmarks (`0` false `SAT` on `180` Z3 cases) from stochastic live `Ollama` synthesis runs. |
| **Concurrent DuckDB File Lock Contention** | Parallel `FastMCP` tool calls raise `duckdb.IOException`. | Per-path `threading.Lock`, short connection scopes, retry backoff, and `ThreadPoolExecutor` concurrency regression tests (`test_bug009_duckdb_concurrency.py`). |
