from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import duckdb

from abstract_ops.cbom_contracts import MigrationReadinessRow, PqcAuditVerdict
from abstract_ops.contracts import CegisAttemptRecord, PolicyAuditVerdict

_CEGIS_ATTEMPTS_MIGRATION_COLS: tuple[tuple[str, str], ...] = (
    ("ts", "TIMESTAMP DEFAULT current_timestamp"),
    ("run_id", "VARCHAR"),
    ("attempt_index", "INTEGER"),
    ("policy_name", "VARCHAR"),
    ("model_name", "VARCHAR"),
    ("system_prompt", "VARCHAR"),
    ("prompt", "VARCHAR"),
    ("output_json", "VARCHAR"),
    ("status", "VARCHAR"),
    ("converged", "BOOLEAN"),
)

_T = TypeVar("_T")
_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.Lock] = {}
_MAX_LOCK_RETRIES = 6
_BASE_BACKOFF_SECONDS = 0.02


def _lock_for_path(resolved_path: Path) -> threading.Lock:
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(resolved_path)
        if lock is None:
            lock = threading.Lock()
            _PATH_LOCKS[resolved_path] = lock
        return lock


class PolicyAuditStore:
    """Thread-safe DuckDB audit log for Z3 verification and CEGIS benchmarks."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        raw_path = str(db_path)
        self._is_memory = raw_path == ":memory:"
        self._conn: duckdb.DuckDBPyConnection | None = None

        if self._is_memory:
            self._db_path = ":memory:"
            self._lock = threading.Lock()
            self._conn = duckdb.connect(":memory:")
            with self._lock:
                self._configure_and_init(self._conn)
        else:
            resolved = Path(db_path).expanduser().resolve()
            resolved.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(resolved)
            self._lock = _lock_for_path(resolved)
            self._run_with_conn(self._init_schema)

    @staticmethod
    def _configure_and_init(conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute("SET memory_limit='512MB'; SET threads=2;")
        PolicyAuditStore._init_schema(conn)

    @staticmethod
    def _init_schema(conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS policy_audits (
                ts TIMESTAMP DEFAULT current_timestamp,
                policy_name VARCHAR NOT NULL,
                status VARCHAR NOT NULL,
                rule_count INTEGER NOT NULL,
                violations_json VARCHAR NOT NULL,
                counterexample_json VARCHAR
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cegis_benchmarks (
                ts TIMESTAMP DEFAULT current_timestamp,
                suite_name VARCHAR NOT NULL,
                total_specs INTEGER NOT NULL,
                false_sat_count INTEGER NOT NULL,
                converged_count INTEGER NOT NULL,
                max_iterations INTEGER NOT NULL,
                mean_iterations DOUBLE NOT NULL,
                passed_gate BOOLEAN NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cbom_pqc_audits (
                ts TIMESTAMP DEFAULT current_timestamp,
                audit_id VARCHAR NOT NULL,
                bom_ref VARCHAR NOT NULL,
                algorithm VARCHAR NOT NULL,
                family VARCHAR NOT NULL,
                classification VARCHAR NOT NULL,
                status VARCHAR NOT NULL,
                nist_quantum_security_level INTEGER NOT NULL,
                agile BOOLEAN NOT NULL,
                evaluation_date VARCHAR NOT NULL,
                violations_json VARCHAR NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cegis_attempts (
                ts TIMESTAMP DEFAULT current_timestamp,
                run_id VARCHAR NOT NULL,
                attempt_index INTEGER NOT NULL,
                policy_name VARCHAR NOT NULL,
                model_name VARCHAR NOT NULL,
                system_prompt VARCHAR NOT NULL,
                prompt VARCHAR NOT NULL,
                output_json VARCHAR,
                status VARCHAR NOT NULL,
                converged BOOLEAN NOT NULL
            )
            """
        )
        # INVARIANT: CAPA-001 idempotent additive column check via PRAGMA table_info.
        existing_cols = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info('cegis_attempts')").fetchall()
        }
        for col_name, col_ddl in _CEGIS_ATTEMPTS_MIGRATION_COLS:
            if col_name not in existing_cols:
                conn.execute(
                    f"ALTER TABLE cegis_attempts ADD COLUMN {col_name} {col_ddl}"
                )

    def _run_with_conn(
        self,
        operation: Callable[[duckdb.DuckDBPyConnection], _T],
    ) -> _T:
        with self._lock:
            if self._is_memory:
                if self._conn is None:
                    raise RuntimeError("In-memory PolicyAuditStore is closed")
                return operation(self._conn)

            last_exc: duckdb.IOException | None = None
            for attempt in range(_MAX_LOCK_RETRIES):
                conn: duckdb.DuckDBPyConnection | None = None
                try:
                    conn = duckdb.connect(self._db_path)
                    conn.execute("SET memory_limit='512MB'; SET threads=2;")
                    return operation(conn)
                except duckdb.IOException as exc:
                    last_exc = exc
                    if attempt + 1 < _MAX_LOCK_RETRIES:
                        time.sleep(_BASE_BACKOFF_SECONDS * (attempt + 1))
                finally:
                    if conn is not None:
                        conn.close()
            assert last_exc is not None
            raise last_exc

    def record(self, verdict: PolicyAuditVerdict) -> None:
        def _insert(conn: duckdb.DuckDBPyConnection) -> None:
            conn.execute(
                """
                INSERT INTO policy_audits (
                    policy_name, status, rule_count,
                    violations_json, counterexample_json
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    verdict.policy_name,
                    verdict.status,
                    verdict.rule_count,
                    json.dumps(verdict.violations, ensure_ascii=False),
                    json.dumps(verdict.counterexample, ensure_ascii=False)
                    if verdict.counterexample is not None
                    else None,
                ],
            )

        self._run_with_conn(_insert)

    def record_cegis_benchmark(
        self,
        suite_name: str,
        total_specs: int,
        false_sat_count: int,
        converged_count: int,
        max_iterations: int,
        mean_iterations: float,
        passed_gate: bool,
    ) -> None:
        def _insert(conn: duckdb.DuckDBPyConnection) -> None:
            conn.execute(
                """
                INSERT INTO cegis_benchmarks (
                    suite_name,
                    total_specs,
                    false_sat_count,
                    converged_count,
                    max_iterations,
                    mean_iterations,
                    passed_gate
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    suite_name,
                    total_specs,
                    false_sat_count,
                    converged_count,
                    max_iterations,
                    mean_iterations,
                    passed_gate,
                ],
            )

        self._run_with_conn(_insert)

    def count_audits(self) -> int:
        def _query(conn: duckdb.DuckDBPyConnection) -> int:
            row = conn.execute("SELECT COUNT(*) FROM policy_audits").fetchone()
            return int(row[0]) if row else 0

        return self._run_with_conn(_query)

    def count_cegis_benchmarks(self) -> int:
        def _query(conn: duckdb.DuckDBPyConnection) -> int:
            row = conn.execute("SELECT COUNT(*) FROM cegis_benchmarks").fetchone()
            return int(row[0]) if row else 0

        return self._run_with_conn(_query)

    def record_cegis_attempt(self, attempt: CegisAttemptRecord) -> None:
        """Persist one raw CEGIS synthesis attempt into cegis_attempts."""

        def _insert(conn: duckdb.DuckDBPyConnection) -> None:
            conn.execute(
                """
                INSERT INTO cegis_attempts (
                    run_id,
                    attempt_index,
                    policy_name,
                    model_name,
                    system_prompt,
                    prompt,
                    output_json,
                    status,
                    converged
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    attempt.run_id,
                    attempt.attempt_index,
                    attempt.policy_name,
                    attempt.model_name,
                    attempt.system_prompt,
                    attempt.prompt,
                    attempt.output_json,
                    attempt.status,
                    attempt.converged,
                ],
            )

        self._run_with_conn(_insert)

    def count_cegis_attempts(self, run_id: str | None = None) -> int:
        """Return persisted CEGIS attempt count (optionally filtered by run_id)."""

        def _query(conn: duckdb.DuckDBPyConnection) -> int:
            if run_id is None:
                row = conn.execute("SELECT COUNT(*) FROM cegis_attempts").fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) FROM cegis_attempts WHERE run_id = ?",
                    [run_id],
                ).fetchone()
            return int(row[0]) if row else 0

        return self._run_with_conn(_query)

    def record_cbom_audit(
        self,
        audit_id: str,
        verdict: PqcAuditVerdict,
    ) -> None:
        """Persist per-component CBOM PQC assessments into cbom_pqc_audits."""

        def _insert(conn: duckdb.DuckDBPyConnection) -> None:
            sql = """
            INSERT INTO cbom_pqc_audits (
                audit_id, bom_ref, algorithm, family,
                classification, status, nist_quantum_security_level,
                agile, evaluation_date, violations_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
            for item in verdict.assessments:
                conn.execute(
                    sql,
                    [
                        audit_id,
                        item.bom_ref,
                        item.algorithm,
                        item.family,
                        item.classification,
                        item.status,
                        item.nist_quantum_security_level,
                        item.agile,
                        verdict.evaluation_date,
                        json.dumps(item.violations, ensure_ascii=False),
                    ],
                )

        self._run_with_conn(_insert)

    def count_cbom_audits(self, audit_id: str | None = None) -> int:
        """Return total CBOM PQC component rows (optionally filtered by audit_id)."""

        def _query(conn: duckdb.DuckDBPyConnection) -> int:
            if audit_id is None:
                row = conn.execute("SELECT COUNT(*) FROM cbom_pqc_audits").fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) FROM cbom_pqc_audits WHERE audit_id = ?",
                    [audit_id],
                ).fetchone()
            return int(row[0]) if row else 0

        return self._run_with_conn(_query)

    def query_migration_readiness_matrix(
        self,
        audit_id: str | None = None,
    ) -> list[MigrationReadinessRow]:
        """Aggregate deterministic PQC migration readiness by algorithm family."""

        def _query(conn: duckdb.DuckDBPyConnection) -> list[MigrationReadinessRow]:
            where_clause = "WHERE audit_id = ?" if audit_id is not None else ""
            params: list[object] = [audit_id] if audit_id is not None else []
            sql = f"""
            SELECT
                family,
                COUNT(*) AS total_components,
                SUM(CASE WHEN status = 'SAT' THEN 1 ELSE 0 END) AS compliant_n,
                SUM(CASE WHEN status = 'UNSAT' THEN 1 ELSE 0 END) AS blocking_n
            FROM cbom_pqc_audits
            {where_clause}
            GROUP BY family
            ORDER BY family ASC
            """
            rows = conn.execute(sql, params).fetchall()
            out: list[MigrationReadinessRow] = []
            for fam, total_raw, comp_raw, block_raw in rows:
                total_n = int(total_raw)
                comp_n = int(comp_raw)
                block_n = int(block_raw)
                pct = round((100.0 * comp_n) / total_n, 2) if total_n else 0.0
                out.append(
                    MigrationReadinessRow(
                        family=str(fam),
                        total_components=total_n,
                        compliant_components=comp_n,
                        blocking_components=block_n,
                        readiness_pct=pct,
                    )
                )
            return out

        return self._run_with_conn(_query)

    def close(self) -> None:
        with self._lock:
            if self._is_memory and self._conn is not None:
                self._conn.close()
                self._conn = None
