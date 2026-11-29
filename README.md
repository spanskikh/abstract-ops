# abstract-ops — Formal Access & Underwriting Policy Auditor (CEGIS)

> **Change Management:** See [`CHANGELOG.md`](CHANGELOG.md) for formal Change Requests (`CR`), mitigated risks, and QA verification evidence.

## Business Overview

Access-control (RBAC) and financial underwriting policies routinely accumulate silent defects as rules are edited by multiple teams or drafted by LLMs: high-priority rules shadow lower-priority fraud blocks, overlapping `ALLOW`/`DENY` predicates create nondeterministic authorization decisions, and missing MFA guards expose external endpoints.

`abstract-ops` acts as a deterministic formal verification gate before any policy rule set reaches production:

1. **Mathematical Policy Verification (`Z3` SMT):** Compiles `Pydantic v2` declarative rule sets into `Z3` formulas using **priority-ordered effective activation** (`eff_i = cond_i AND NOT OR_{p_k > p_i} cond_k`), detecting dead rules, cross-effect and multi-rule shadowing, equal-priority `ALLOW`/`DENY` collisions, and external-without-MFA privilege escalations.
2. **Actionable Solver Diagnostics:** Extracts concrete `Z3` counterexample vectors and minimal `unsat_core()` labels pinpointing the exact conflicting predicates or blocking higher-priority rules.
3. **Bounded CEGIS Repair Loop:** Feeds solver counterexamples back to a local `Ollama` synthesizer (or deterministic offline mock transport for CI/demos) within a consistent `DEFAULT_MAX_ITERS = 5` budget, logging every verdict to a thread-safe `DuckDB` audit trail.

- **Local Architecture & ADRs:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Engineering Profile Dossier:** [`docs/ENGINEERING_PROFILE.md`](docs/ENGINEERING_PROFILE.md)
- **Cluster Hub (SSoT):** [`spanskikh/spanskikh`](https://github.com/spanskikh/spanskikh)

## Audit Pipeline Architecture

```mermaid
flowchart TD
    SPEC[Natural Language Policy Spec] --> LLM[Synthesizer: Ollama or Offline Mock]
    LLM -->|RuleSetProposal| Z3{Z3 Priority-Ordered Auditor}
    Z3 -->|1. Intrinsic Reachability| DEAD[Dead Rule + Z3 unsat_core]
    Z3 -->|2. Effective Activation| SHAD[Cross-Effect & Same-Effect Shadowing]
    Z3 -->|3. Effective Disjointness| CONF[Equal-Priority ALLOW vs DENY Collision]
    Z3 -->|4. Effective MFA Guardrail| MFA[External Without MFA Cannot ALLOW]
    DEAD & SHAD & CONF & MFA -->|SAT| DB[(Thread-Safe DuckDB Audit Log)]
    DEAD & SHAD & CONF & MFA -->|UNSAT + Counterexample + unsat_core| LLM
```

## Defect Classes Formally Detected

- **Dead / Contradictory Rules:** Unsatisfiable condition conjunctions (for example `amount > 50000` AND `amount < 10000`), reported with real `Z3` `unsat_core()` clause labels.
- **Priority-Ordered Shadowing (Same-Effect & Cross-Effect):** Rules whose effective activation `cond_i AND NOT OR_{p_k > p_i} cond_k` is `UNSAT` — including lower-priority `DENY` rules overridden by broader higher-priority `ALLOW` rules and rules partitioned out by intermediate opposite-effect rules.
- **Effective `ALLOW`/`DENY` Ambiguity:** Overlapping opposite-effect rules at the same priority on reachable traffic, returning an exact counterexample input vector.
- **Effective MFA Security Breach:** Formal proof that no external user (`is_external == True`) with `mfa_verified == False` can reach effective `ALLOW` (while properly honoring higher-priority `DENY` guards).

## Fixed Domain Schema (`v0.10.x`) & JSON Example

In `v0.10.x`, `RuleSetProposal` (`src/abstract_ops/contracts.py`) validates unique `rule_id` values across `rules` (`1..32` rules) over a **fixed 4-field domain schema** (`clearance_level` int `1..5`, `amount` int `0..1_000_000`, `is_external` bool, `mfa_verified` bool) plus the built-in external-without-MFA invariant. Custom attribute schemas are out of scope for `v0.10.x`.

```json
// Input: RuleSetProposal (passed to audit_policy_ruleset)
{
  "policy_name": "treasury-transfer",
  "rules": [{
    "rule_id": "allow_ext_missing_mfa", "priority": 10, "effect": "ALLOW",
    "conditions": [{"field": "is_external", "op": "==", "value": true}]
  }]
}
// Output: PolicyAuditVerdict (Z3 UNSAT with concrete witness)
{
  "status": "UNSAT", "policy_name": "treasury-transfer", "rule_count": 1,
  "violations": ["Security invariant violated by 'allow_ext_missing_mfa': ..."],
  "counterexample": {"clearance_level": 1, "is_external": true, "amount": 0, "mfa_verified": false},
  "unsat_cores": []
}
```

## Standalone Offline Quickstart & Demo (No Paid API Keys Required)

Run the standalone offline CEGIS demo directly with Docker Compose (builds from `python:3.12-slim` as non-root `USER appuser` using named volume `audit_data:/app/data` and `host.docker.internal:host-gateway`, zero external cluster network or Ollama required):

```bash
docker compose build auditor
docker compose run --rm auditor
```

Or run locally inside a Python `>= 3.12` virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m abstract_ops.cegis --offline-demo
```

Sample output (`--offline-demo`):

```text
Mode: OFFLINE MOCK-TRANSPORT DEMO
Converged: True in 2 iteration(s)
  Iter 1: status=UNSAT rules=3 violations=["Security invariant violated by 'allow_external_missing_mfa': ..."]
  Iter 2: status=SAT rules=3 violations=[]
```

Run the full offline verification gate:

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src tests --strict
.venv/bin/pytest -v -m "not integration"
```

## Environment Variables

| Variable | Default | Required | Description |
| :--- | :--- | :--- | :--- |
| `AUDIT_DB_PATH` | `data/abstract_audit.duckdb` | No | File path (or `:memory:`) for the thread-safe `DuckDB` audit database. Missing parent directories are created automatically. |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Live mode only | Base URL of a local `Ollama` server for live LLM synthesis (`http://host.docker.internal:11434` in Docker). |
| `OLLAMA_MODEL` | `qwen2.5-coder:7b` | Live mode only | Local `Ollama` model tag used for grammar-constrained `RuleSetProposal` synthesis. |
| `OFFLINE_DEMO` | `0` (`1` in Docker) | No | When set to `1` (or `--offline-demo`), runs `abstract_ops.cegis` against a deterministic mock transport without calling `Ollama`. |

## Honest Benchmark Scope: Mock-Transport CI vs. Live LLM CEGIS

To avoid conflating deterministic test harnesses with stochastic LLM inference (`BUG-008` / `CAPA-014`), benchmark claims are strictly separated:

- **Deterministic Z3 Verifier & Mock-Transport Benchmark (CI Gate):**
  - `60` adversarial policy specs (`src/abstract_ops/adversarial.py`) + `120` `Hypothesis` property-based fuzz cases run directly against the real `Z3` SMT verifier (`0` false `SAT` verdicts).
  - The `2`-iteration CEGIS repair metric in `test_adversarial_cegis.py` uses `httpx.MockTransport` (`build_cegis_repair_transport`) to deterministically verify the feedback-injection and persistence loop in CI — it measures **verifier soundness and loop plumbing**, not live LLM accuracy.
- **Live Local `Ollama` CEGIS Runs (Stochastic):**
  - Live synthesis (`OFFLINE_DEMO=0` against `qwen2.5-coder:7b` via `RuleSetProposal.model_json_schema()`, `temperature=0.0`, `max_iters=5`) can require `1..5` iterations or fail closed (`converged=False`) depending on prompt complexity and local CPU latency. Unverified proposals are never promoted to `SAT`.

## MCP Tools (`FastMCP` / `stdio`)

Launch the `FastMCP` `stdio` server directly:

```bash
.venv/bin/python -m abstract_ops.server
```

Exposed tools:

- `audit_policy_ruleset(ruleset_json)` — Deterministic `Z3` verification of a `RuleSetProposal` payload (validating unique `rule_id`s across the fixed 4-field schema) with `DuckDB` audit persistence.
- `synthesize_verified_policy(specification, max_iters=5)` — Bounded CEGIS policy synthesis (`DEFAULT_MAX_ITERS = 5`, enforcing `1 <= max_iters <= 20` and offloading `DuckDB` writes via `asyncio.to_thread`) returning convergence status, final `Z3` verdict, and verified rule set.

## Cluster Governance & Release Process (Single Source of Truth)

Cluster-wide engineering standards, release roadmaps, and CAPA records are maintained centrally in [`spanskikh/spanskikh`](https://github.com/spanskikh/spanskikh) (`CAPA-004` / `CR-020`):

- [Engineering & AI-Assisted Development Process (`DEVPROCESS.md`)](https://github.com/spanskikh/spanskikh/blob/main/DEVPROCESS.md)
- [Cluster Release Roadmap (`RELEASES.md`)](https://github.com/spanskikh/spanskikh/blob/main/RELEASES.md)
- [Defects & CAPA Registry (`docs/DEFECTS_AND_CAPA.md`)](https://github.com/spanskikh/spanskikh/blob/main/docs/DEFECTS_AND_CAPA.md)
- [Release Retrospectives & Refinements (`docs/releases/`)](https://github.com/spanskikh/spanskikh/tree/main/docs/releases)
