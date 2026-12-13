# abstract-ops — Formal Policy & Post-Quantum Crypto-Agility Verifier (`v2.0.0`)

> **Change Management:** See [`CHANGELOG.md`](CHANGELOG.md) for formal Change Requests (`CR`), mitigated risks, and QA verification evidence.

## Business Overview

Access-control (RBAC) and financial underwriting policies routinely accumulate silent defects as rules are edited by multiple teams or drafted by LLMs: high-priority rules shadow lower-priority fraud blocks, overlapping `ALLOW`/`DENY` predicates create nondeterministic authorization decisions, and missing MFA guards expose external endpoints.

`abstract-ops` acts as a deterministic formal verification gate before any policy rule set reaches production:

1. **Mathematical Policy Verification (`Z3` SMT):** Compiles `Pydantic v2` declarative rule sets into `Z3` formulas using **priority-ordered effective activation** (`eff_i = cond_i AND NOT OR_{p_k > p_i} cond_k`), detecting dead rules, cross-effect and multi-rule shadowing, equal-priority `ALLOW`/`DENY` collisions, and external-without-MFA privilege escalations.
2. **Post-Quantum Cryptography Readiness & CBOM Verification (`v2.0.0`, `PQC-INV-01..05`):** Validates CycloneDX `1.6+` Cryptographic Bills of Materials (`CBOM`) with strict `Pydantic v2` contracts (`extra="forbid"`, unique `bom_ref`, NIST quantum level bounds) and proves `PQC-INV-01..05` in `Z3` (blocking `SHA-1`/`MD5`/`3DES` even inside hybrid chains, enforcing `RSA >= 3072` & `ECDSA` cutover dates with anti-spoofing NIST truth tables, requiring NIST Level `>= 3` on PQC KEM/Signatures, and proving hybrid `X25519MLKEM768` + `ML-DSA-65` crypto-agility), with `DuckDB` `cbom_pqc_audits` migration readiness matrices.
3. **Actionable Solver Diagnostics & Bounded CEGIS Repair:** Extracts concrete `Z3` counterexample vectors and minimal `unsat_core()` labels, feeding them to a local `Ollama` synthesizer (or deterministic offline mock transport) within `DEFAULT_MAX_ITERS = 5` and logging verdicts to thread-safe `DuckDB`.

- **Local Architecture & ADRs:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Engineering Profile Dossier:** [`docs/ENGINEERING_PROFILE.md`](docs/ENGINEERING_PROFILE.md)
- **Cluster Hub (SSoT):** [`spanskikh/spanskikh`](https://github.com/spanskikh/spanskikh)

## Goal-Traceability Matrix

| Explicit Business & Technical Goals | Implicit Constraints & Non-Claims | Success Criteria (Exit Gates) | Risks & Mitigations | Tests & Metrics |
| :--- | :--- | :--- | :--- | :--- |
| **Eliminate silent RBAC, underwriting & post-quantum crypto policy defects** for security/CISO and risk-engineering teams by proving priority-ordered effective activation (`Z3`), MFA enforcement, and CycloneDX `1.6+` CBOM crypto-agility (`PQC-INV-01..05`) before deployment. | **Local-first, zero paid cloud APIs;** fixed 4-field RBAC schema (`1..32` rules, `1 <= max_iters <= 20`) + strict CycloneDX `1.6+` CBOM schema (`1..128` components, `extra="forbid"`), `O(N^2)` bound `< 50 ms`, non-root container (`audit_data` volume). **Non-Claims:** offline `MockTransport` verifies solver/loop plumbing (not live LLM accuracy); provides engineering controls, not legal certification. | `0` false `SAT` verdicts across `180` policy + `60` Hypothesis CBOM specs; `0` `ruff`/`mypy --strict` issues across `19` files; deterministic `unsat_core()` + counterexample witness on every `UNSAT` rule set or CBOM; `100%` offline CI pass rate. | **Priority shadowing / `ALLOW`-`DENY` collision** -> Z3 effective activation; **PQC downgrade / NIST level spoofing / hidden SHA-1** -> Z3 `PQC-INV-01..05` authoritative truth tables + strict `Pydantic v2` unique `bom_ref`; **Concurrent `DuckDB` locks** -> per-path `threading.Lock` + `asyncio.to_thread`; **External MFA bypass** -> formal Z3 guardrail. | `75` offline + `1/1` live tests (`tests/test_policy_auditor.py`, `test_adversarial_cegis.py`, `test_pqc_cbom_verification.py`, `test_bug008_priority_semantics.py`, `test_bug009_duckdb_concurrency.py`, `test_mcp_contracts.py`), `60` adversarial + `180` `Hypothesis` + `80` disjointness specs. |

## External Demo Scenarios

### Demo Track A: Business / Hiring Manager

**Goal (60 seconds, zero external services):** Demonstrate how a security or underwriting lead catches an accidental MFA bypass or shadowed fraud rule before an AI-drafted access policy reaches production.

1. **What fails without this gate:** An LLM or policy author adds a broad external-access rule missing an MFA requirement, or introduces a high-priority `ALLOW` rule that silently overrides a lower-priority fraud `DENY` rule—leaving production endpoints exposed without triggering syntax errors.
2. **Run one self-contained offline check:** Execute `docker compose run --rm auditor` (or `.venv/bin/python -m abstract_ops.cegis --offline-demo`).
3. **Inspect deterministic business evidence:** Iteration 1 rejects the unsafe policy (`status=UNSAT`) and prints the exact offending input vector (`is_external=true, mfa_verified=false`). Iteration 2 repairs the rule set, proves it safe (`status=SAT`, `violations=[]`), and logs the audit verdict locally—demonstrating measurable breach prevention with zero cloud API fees.

### Demo Track B: Technical / Systems Architect

Reproduce priority-ordered effective-activation `Z3` verification, `unsat_core()` extraction on a shadowed rule, `FastMCP` `stdio` inspection, and the strict offline QA gate:

```bash
# 1. Run standalone offline CEGIS repair loop (MockTransport + real Z3 + DuckDB)
.venv/bin/python -m abstract_ops.cegis --offline-demo

# 2. Prove priority shadowing & inspect Z3 unsat_core() directly via Python
PYTHONPATH=src .venv/bin/python -c '
from abstract_ops.contracts import Condition, PolicyRule, RuleSetProposal
from abstract_ops.verifier import verify_policy_ruleset
proposal = RuleSetProposal(policy_name="shadow-check", rules=[
    PolicyRule(rule_id="hi_deny", priority=100, effect="DENY",
        conditions=[Condition(field="amount", op=">", value=1000)]),
    PolicyRule(rule_id="lo_allow", priority=10, effect="ALLOW",
        conditions=[Condition(field="amount", op=">", value=5000),
                    Condition(field="mfa_verified", op="==", value=True)]),
])
print(verify_policy_ruleset(proposal).model_dump_json(indent=2))
'

# 3. Verify static typing, lint, property fuzzing, and MCP stdio contracts
.venv/bin/ruff check src tests && .venv/bin/mypy src tests --strict && .venv/bin/pytest -v -m "not integration"
```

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

## Fixed Domain Schema (`v1.0.0`) & JSON Example

In `v1.0.0`, `RuleSetProposal` (`src/abstract_ops/contracts.py`) validates unique `rule_id` values across `rules` (`1..32` rules) over a **fixed 4-field domain schema** (`clearance_level` int `1..5`, `amount` int `0..1_000_000`, `is_external` bool, `mfa_verified` bool) plus the built-in external-without-MFA invariant. Custom attribute schemas are out of scope for `v1.0.0`.

Input (`RuleSetProposal` passed to `audit_policy_ruleset`):

```json
{
  "policy_name": "treasury-transfer",
  "rules": [
    {
      "rule_id": "allow_ext_missing_mfa",
      "priority": 10,
      "effect": "ALLOW",
      "conditions": [{"field": "is_external", "op": "==", "value": true}]
    }
  ]
}
```

Output (`PolicyAuditVerdict` — Z3 `UNSAT` with concrete witness):

```json
{
  "status": "UNSAT",
  "policy_name": "treasury-transfer",
  "rule_count": 1,
  "violations": ["Security invariant violated by 'allow_ext_missing_mfa': ..."],
  "counterexample": {
    "clearance_level": 1,
    "is_external": true,
    "amount": 0,
    "mfa_verified": false
  },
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
- `abstract_verify_cbom_pqc_readiness(cbom_json)` — Strictly read-only `Z3` verification of CycloneDX `1.6+` CBOM cryptographic assets against `PQC-INV-01..05` (broken primitive ban, RSA `>= 3072` & ECC cutover dates, NIST quantum level `>= 3` anti-spoofing, and hybrid `X25519MLKEM768` / `ML-DSA-65` crypto-agility), returning deterministic JSON readiness matrices and `unsat_core()` diagnostics.

## Cluster Governance & Release Process (Single Source of Truth)

Cluster-wide engineering standards, release roadmaps, and CAPA records are maintained centrally in [`spanskikh/spanskikh`](https://github.com/spanskikh/spanskikh) (`CAPA-004` / `CR-020`):

- [Engineering & AI-Assisted Development Process (`DEVPROCESS.md`)](https://github.com/spanskikh/spanskikh/blob/main/DEVPROCESS.md)
- [Cluster Release Roadmap (`RELEASES.md`)](https://github.com/spanskikh/spanskikh/blob/main/RELEASES.md)
- [Defects & CAPA Registry (`docs/DEFECTS_AND_CAPA.md`)](https://github.com/spanskikh/spanskikh/blob/main/docs/DEFECTS_AND_CAPA.md)
- [Release Retrospectives & Refinements (`docs/releases/`)](https://github.com/spanskikh/spanskikh/tree/main/docs/releases)
