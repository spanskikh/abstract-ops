from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from abstract_ops.contracts import PolicyAuditVerdict
from abstract_ops.store import PolicyAuditStore


def _make_verdict(idx: int) -> PolicyAuditVerdict:
    return PolicyAuditVerdict(
        status="SAT",
        policy_name=f"concurrent-policy-{idx}",
        rule_count=1,
        violations=[],
        counterexample=None,
    )


def test_duckdb_bootstraps_missing_nested_parent_directory(tmp_path: Path) -> None:
    """BUG-009(a): file-backed store creates nested missing parent dirs automatically."""
    db_path = tmp_path / "nested" / "deep" / "dir" / "audit.duckdb"
    assert not db_path.parent.exists()

    store = PolicyAuditStore(db_path)
    try:
        store.record(_make_verdict(0))
        assert db_path.parent.is_dir()
        assert store.count_audits() == 1
    finally:
        store.close()


def test_duckdb_concurrent_multithreaded_writes_without_io_error(tmp_path: Path) -> None:
    """BUG-009(b): concurrent per-call DuckDB writes serialize without IOException."""
    db_path = tmp_path / "concurrent" / "audit.duckdb"
    total_writes = 24

    def _worker(idx: int) -> None:
        store = PolicyAuditStore(db_path)
        try:
            store.record(_make_verdict(idx))
        finally:
            store.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_worker, i) for i in range(total_writes)]
        for fut in futures:
            fut.result()

    verifier_store = PolicyAuditStore(db_path)
    try:
        assert verifier_store.count_audits() == total_writes
    finally:
        verifier_store.close()


def test_duckdb_shared_store_concurrent_writes(tmp_path: Path) -> None:
    """BUG-009(b): concurrent writes on a shared PolicyAuditStore instance stay safe."""
    db_path = tmp_path / "shared" / "audit.duckdb"
    total_writes = 20
    store = PolicyAuditStore(db_path)
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(store.record, _make_verdict(i)) for i in range(total_writes)]
            for fut in futures:
                fut.result()
        assert store.count_audits() == total_writes
    finally:
        store.close()
