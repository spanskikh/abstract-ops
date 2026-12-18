"""DuckDB persistence for the KAG compliance graph."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import duckdb

from abstract_ops.kag_contracts import KGEdge, KGNode, PathVerdict
from abstract_ops.store import _lock_for_path

_T = TypeVar("_T")
_MAX_LOCK_RETRIES = 6
_BASE_BACKOFF_SECONDS = 0.02


class KnowledgeGraphStore:
    """Thread-safe DuckDB store for kg_nodes, kg_edges and kg_verdicts."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        raw_path = str(db_path)
        self._is_memory = raw_path == ":memory:"
        self._conn: duckdb.DuckDBPyConnection | None = None

        if self._is_memory:
            self._db_path = ":memory:"
            self._lock = threading.Lock()
            self._conn = duckdb.connect(":memory:")
            with self._lock:
                self._conn.execute("SET memory_limit='512MB'; SET threads=2;")
                self._init_schema(self._conn)
        else:
            resolved = Path(db_path).expanduser().resolve()
            resolved.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(resolved)
            self._lock = _lock_for_path(resolved)
            self._run_with_conn(self._init_schema)

    @staticmethod
    def _init_schema(conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kg_nodes (
                node_id VARCHAR NOT NULL,
                kind VARCHAR NOT NULL,
                label VARCHAR NOT NULL,
                status VARCHAR NOT NULL,
                temp_zone VARCHAR
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kg_edges (
                src_id VARCHAR NOT NULL,
                dst_id VARCHAR NOT NULL,
                kind VARCHAR NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kg_verdicts (
                ts TIMESTAMP DEFAULT current_timestamp,
                graph_sha256 VARCHAR NOT NULL,
                status VARCHAR NOT NULL,
                verdict_json VARCHAR NOT NULL
            )
            """
        )

    def _run_with_conn(
        self,
        operation: Callable[[duckdb.DuckDBPyConnection], _T],
    ) -> _T:
        with self._lock:
            if self._is_memory:
                if self._conn is None:
                    raise RuntimeError("In-memory KnowledgeGraphStore is closed")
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

    def upsert_node(self, node: KGNode) -> None:
        def _op(conn: duckdb.DuckDBPyConnection) -> None:
            conn.execute("DELETE FROM kg_nodes WHERE node_id = ?", [node.node_id])
            conn.execute(
                "INSERT INTO kg_nodes VALUES (?, ?, ?, ?, ?)",
                [node.node_id, node.kind, node.label, node.status, node.temp_zone],
            )

        self._run_with_conn(_op)

    def upsert_edge(self, edge: KGEdge) -> None:
        def _op(conn: duckdb.DuckDBPyConnection) -> None:
            params = [edge.src_id, edge.dst_id, edge.kind]
            conn.execute(
                "DELETE FROM kg_edges WHERE src_id = ? AND dst_id = ? AND kind = ?",
                params,
            )
            conn.execute("INSERT INTO kg_edges VALUES (?, ?, ?)", params)

        self._run_with_conn(_op)

    def delete_node(self, node_id: str) -> None:
        """Delete a node only; incident edges are intentionally kept."""

        def _op(conn: duckdb.DuckDBPyConnection) -> None:
            conn.execute("DELETE FROM kg_nodes WHERE node_id = ?", [node_id])

        self._run_with_conn(_op)

    def load_graph(self) -> tuple[tuple[KGNode, ...], tuple[KGEdge, ...]]:
        def _op(
            conn: duckdb.DuckDBPyConnection,
        ) -> tuple[tuple[KGNode, ...], tuple[KGEdge, ...]]:
            node_rows = conn.execute(
                "SELECT node_id, kind, label, status, temp_zone FROM kg_nodes ORDER BY node_id"
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT src_id, dst_id, kind FROM kg_edges ORDER BY src_id, dst_id, kind"
            ).fetchall()
            nodes = tuple(
                KGNode.model_validate(
                    {
                        "node_id": str(r[0]),
                        "kind": str(r[1]),
                        "label": str(r[2]),
                        "status": str(r[3]),
                        "temp_zone": None if r[4] is None else str(r[4]),
                    }
                )
                for r in node_rows
            )
            edges = tuple(
                KGEdge.model_validate({"src_id": str(r[0]), "dst_id": str(r[1]), "kind": str(r[2])})
                for r in edge_rows
            )
            return nodes, edges

        return self._run_with_conn(_op)

    def record_verdict(self, verdict: PathVerdict) -> None:
        def _op(conn: duckdb.DuckDBPyConnection) -> None:
            conn.execute(
                "INSERT INTO kg_verdicts (graph_sha256, status, verdict_json) VALUES (?, ?, ?)",
                [verdict.graph_sha256, verdict.status, verdict.canonical_json()],
            )

        self._run_with_conn(_op)

    def list_verdict_json(self) -> list[str]:
        """Return persisted canonical verdict JSON strings in insertion order."""

        def _op(conn: duckdb.DuckDBPyConnection) -> list[str]:
            rows = conn.execute(
                "SELECT verdict_json FROM kg_verdicts ORDER BY ts, verdict_json"
            ).fetchall()
            return [str(r[0]) for r in rows]

        return self._run_with_conn(_op)

    def close(self) -> None:
        with self._lock:
            if self._is_memory and self._conn is not None:
                self._conn.close()
                self._conn = None
