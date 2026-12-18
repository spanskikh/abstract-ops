"""FEAT-025 Slice 1: KAG compliance path verification tests (K1-K10, H1-H3)."""

from __future__ import annotations

import json
import random
from collections import deque
from pathlib import Path

import pytest
import z3
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from abstract_ops.kag_contracts import (
    EdgeKind,
    GraphGap,
    KGEdge,
    KGNode,
    NodeKind,
    PathVerdict,
)
from abstract_ops.kag_store import KnowledgeGraphStore
from abstract_ops.kag_verifier import verify_compliance_paths

_HEX = "0" * 64


def _node(nid: str, kind: NodeKind, status: str = "VALID", zone: str | None = None) -> KGNode:
    return KGNode.model_validate(
        {
            "node_id": nid,
            "kind": kind,
            "label": f"label-{nid}",
            "status": status,
            "temp_zone": zone,
        }
    )


def _edge(src: str, dst: str, kind: EdgeKind) -> KGEdge:
    return KGEdge(src_id=src, dst_id=dst, kind=kind)


def _chain() -> tuple[list[KGNode], list[KGEdge]]:
    return (
        [_node("A1", "ARTICLE"), _node("C1", "CONTROL"), _node("E1", "EVIDENCE")],
        [_edge("A1", "C1", "REQUIRES"), _edge("C1", "E1", "EVIDENCED_BY")],
    )


def _codes(v: PathVerdict) -> list[str]:
    return [g.code for g in v.gaps]


def test_k1_valid_chain_is_proven() -> None:
    nodes, edges = _chain()
    v = verify_compliance_paths(nodes, edges, ["A1"])
    assert v.status == "PROVEN"
    assert v.gaps == () and v.unsat_core == ()
    assert v.scope == ("A1",)


def test_k2_article_without_control() -> None:
    v = verify_compliance_paths([_node("A1", "ARTICLE")], [], ["A1"])
    assert v.status == "REJECTED"
    assert _codes(v) == ["KG_ARTICLE_NO_CONTROL"]
    assert v.unsat_core == ("KG_ARTICLE_NO_CONTROL:A1",)


def test_k3_control_without_or_revoked_evidence() -> None:
    nodes, edges = _chain()
    v = verify_compliance_paths(nodes[:2], edges[:1], ["A1"])
    assert v.status == "REJECTED"
    assert _codes(v) == ["KG_CONTROL_NO_EVIDENCE"]
    revoked = [nodes[0], nodes[1], _node("E1", "EVIDENCE", "REVOKED")]
    v2 = verify_compliance_paths(revoked, edges, ["A1"])
    assert v2.status == "REJECTED"
    assert _codes(v2) == ["KG_CONTROL_NO_EVIDENCE"]
    assert v2.unsat_core == ("KG_CONTROL_NO_EVIDENCE:C1",)


def test_k4_orphan_evidence() -> None:
    nodes, edges = _chain()
    nodes.append(_node("E9", "EVIDENCE"))
    v = verify_compliance_paths(nodes, edges, ["A1"])
    assert v.status == "REJECTED"
    assert _codes(v) == ["KG_ORPHAN_EVIDENCE"]
    assert v.gaps[0].node_id == "E9"


def test_k5_deleted_control_leaves_dangling_edge() -> None:
    store = KnowledgeGraphStore()
    nodes, edges = _chain()
    for n in nodes:
        store.upsert_node(n)
    for e in edges:
        store.upsert_edge(e)
    store.delete_node("C1")
    loaded_nodes, loaded_edges = store.load_graph()
    v = verify_compliance_paths(loaded_nodes, loaded_edges, ["A1"])
    assert v.status == "REJECTED"
    assert {g.code for g in v.gaps} == {"KG_DANGLING_EDGE"}
    assert {g.node_id for g in v.gaps} == {"C1"}
    store.close()


def test_k6_edge_type_violation() -> None:
    nodes, edges = _chain()
    edges.append(_edge("A1", "E1", "EVIDENCED_BY"))
    v = verify_compliance_paths(nodes, edges, ["A1"])
    assert v.status == "REJECTED"
    assert _codes(v) == ["KG_EDGE_TYPE_VIOLATION"]
    assert v.gaps[0].edge == ("A1", "E1", "EVIDENCED_BY")


def test_k7_empty_and_unknown_scope_fail_closed() -> None:
    nodes, edges = _chain()
    empty = verify_compliance_paths(nodes, edges, [])
    assert empty.status == "FAIL_CLOSED"
    assert _codes(empty) == ["KG_EMPTY_SCOPE"]
    for scope in (["ZZ"], ["C1"]):
        v = verify_compliance_paths(nodes, edges, scope)
        assert v.status == "FAIL_CLOSED"
        assert _codes(v) == ["KG_UNKNOWN_NODE"]


def test_k8_solver_unknown_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(z3.Solver, "check", lambda self, *a: z3.unknown)
    nodes, edges = _chain()
    v = verify_compliance_paths(nodes, edges, ["A1"])
    assert v.status == "FAIL_CLOSED"
    assert _codes(v) == ["KG_SOLVER_UNKNOWN"]


def test_k9_path_verdict_invariants() -> None:
    gap = GraphGap(code="KG_ORPHAN_EVIDENCE", node_id="E", detail="x")
    fc_gap = GraphGap(code="KG_EMPTY_SCOPE", node_id="", detail="x")
    base = {"scope": ("A",), "graph_sha256": _HEX}
    with pytest.raises(ValidationError):
        PathVerdict(status="PROVEN", gaps=(gap,), **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PathVerdict(status="PROVEN", unsat_core=("x",), **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PathVerdict(status="REJECTED", **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PathVerdict(status="REJECTED", gaps=(fc_gap,), **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PathVerdict(status="FAIL_CLOSED", gaps=(gap,), **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PathVerdict(
            status="REJECTED",
            gaps=(gap,),
            unsat_core=("b", "a"),
            **base,  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        PathVerdict(status="PROVEN", scope=("A",), graph_sha256="xyz")
    with pytest.raises(ValidationError):
        PathVerdict(status="PROVEN", scope=("A",), graph_sha256=_HEX, extra=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        KGEdge(src_id="A", dst_id="A", kind="REQUIRES")
    with pytest.raises(ValidationError):
        KGNode(node_id="A", kind="ARTICLE", label=1)  # type: ignore[arg-type]
    ok = PathVerdict(status="PROVEN", **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ok.status = "REJECTED"


@pytest.mark.parametrize("backing", ["memory", "file"])
def test_k10_store_round_trip(backing: str, tmp_path: Path) -> None:
    path: str | Path = ":memory:" if backing == "memory" else tmp_path / "kg.duckdb"
    store = KnowledgeGraphStore(path)
    nodes, edges = _chain()
    nodes[2] = _node("E1", "EVIDENCE", zone="Z-COLD")
    for n in reversed(nodes):
        store.upsert_node(n)
    for e in reversed(edges):
        store.upsert_edge(e)
    store.upsert_node(nodes[0])  # idempotent upsert
    loaded_nodes, loaded_edges = store.load_graph()
    assert len(loaded_nodes) == 3 and len(loaded_edges) == 2
    assert [n.node_id for n in loaded_nodes] == ["A1", "C1", "E1"]
    assert loaded_nodes[2].temp_zone == "Z-COLD"

    v1 = verify_compliance_paths(loaded_nodes, loaded_edges, ["A1"])
    v2 = verify_compliance_paths(nodes, list(reversed(edges)), ["A1"])
    assert v1.status == "PROVEN"
    assert v1.graph_sha256 == v2.graph_sha256
    store.record_verdict(v1)
    stored = store.list_verdict_json()
    assert stored == [v1.canonical_json()]
    parsed = json.loads(stored[0])
    assert list(parsed) == sorted(parsed)
    assert "ms" not in "".join(parsed) and "time" not in "".join(parsed)
    store.close()
    if backing == "file":
        reopened = KnowledgeGraphStore(path)
        assert len(reopened.load_graph()[0]) == 3
        assert reopened.list_verdict_json() == stored
        reopened.close()


# ---------------------------------------------------------------- Hypothesis

_POOL = [f"n{i}" for i in range(7)]  # n6 is never materialised -> dangling
_KINDS: list[NodeKind] = ["ARTICLE", "CONTROL", "EVIDENCE"]
_EDGE_KINDS: list[EdgeKind] = ["REQUIRES", "EVIDENCED_BY"]


@st.composite
def _graphs(
    draw: st.DrawFn,
) -> tuple[list[KGNode], list[KGEdge], list[str]]:
    nodes = [
        _node(
            nid,
            draw(st.sampled_from(_KINDS)),
            draw(st.sampled_from(["VALID", "REVOKED"])),
        )
        for nid in _POOL[:6]
        if draw(st.booleans()) or nid in ("n0", "n1")
    ]
    pairs = draw(
        st.sets(
            st.tuples(
                st.sampled_from(_POOL),
                st.sampled_from(_POOL),
                st.sampled_from(_EDGE_KINDS),
            ).filter(lambda t: t[0] != t[1]),
            max_size=10,
        )
    )
    edges = [_edge(s, d, k) for s, d, k in sorted(pairs)]
    scope = draw(st.lists(st.sampled_from(_POOL), max_size=3))
    return nodes, edges, scope


def _oracle(
    nodes: list[KGNode], edges: list[KGEdge], scope: list[str]
) -> tuple[str, set[tuple[str, str]]]:
    by_id = {n.node_id: n for n in nodes}
    if not scope:
        return "FAIL_CLOSED", {("KG_EMPTY_SCOPE", "")}
    bad = {
        ("KG_UNKNOWN_NODE", s) for s in set(scope) if s not in by_id or by_id[s].kind != "ARTICLE"
    }
    if bad:
        return "FAIL_CLOSED", bad
    want = {"REQUIRES": ("ARTICLE", "CONTROL"), "EVIDENCED_BY": ("CONTROL", "EVIDENCE")}
    struct: set[tuple[str, str]] = set()
    for e in edges:
        miss = [x for x in (e.src_id, e.dst_id) if x not in by_id]
        for x in miss:
            struct.add(("KG_DANGLING_EDGE", x))
        if not miss and (by_id[e.src_id].kind, by_id[e.dst_id].kind) != want[e.kind]:
            struct.add(("KG_EDGE_TYPE_VIOLATION", e.src_id))
    if struct:
        return "REJECTED", struct
    adj: dict[str, list[tuple[str, str]]] = {}
    for e in edges:
        adj.setdefault(e.src_id, []).append((e.kind, e.dst_id))
    gaps: set[tuple[str, str]] = set()
    required: set[str] = set()
    for art in set(scope):
        ctrls = {d for k, d in adj.get(art, []) if k == "REQUIRES" and by_id[d].status == "VALID"}
        required |= ctrls
        if not ctrls:
            gaps.add(("KG_ARTICLE_NO_CONTROL", art))
    for c in required:
        if not any(k == "EVIDENCED_BY" and by_id[d].status == "VALID" for k, d in adj.get(c, [])):
            gaps.add(("KG_CONTROL_NO_EVIDENCE", c))
    seen: set[str] = set()
    queue = deque(n.node_id for n in nodes if n.kind == "ARTICLE")
    seen.update(queue)
    while queue:
        cur = queue.popleft()
        for _, d in adj.get(cur, []):
            if d not in seen:
                seen.add(d)
                queue.append(d)
    for n in nodes:
        if n.kind == "EVIDENCE" and n.node_id not in seen:
            gaps.add(("KG_ORPHAN_EVIDENCE", n.node_id))
    return ("REJECTED" if gaps else "PROVEN"), gaps


_SETTINGS = settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


@_SETTINGS
@given(_graphs())
def test_h1_bfs_oracle_equivalence(
    graph: tuple[list[KGNode], list[KGEdge], list[str]],
) -> None:
    nodes, edges, scope = graph
    v = verify_compliance_paths(nodes, edges, scope)
    status, gaps = _oracle(nodes, edges, scope)
    assert v.status == status
    assert {(g.code, g.node_id) for g in v.gaps} == gaps


@_SETTINGS
@given(_graphs(), st.integers(min_value=0, max_value=10_000))
def test_h2_insertion_order_invariance(
    graph: tuple[list[KGNode], list[KGEdge], list[str]], seed: int
) -> None:
    nodes, edges, scope = graph
    rng = random.Random(seed)
    n2, e2, s2 = list(nodes), list(edges), list(scope)
    rng.shuffle(n2)
    rng.shuffle(e2)
    rng.shuffle(s2)
    a = verify_compliance_paths(nodes, edges, scope)
    b = verify_compliance_paths(n2, e2, s2)
    assert a.canonical_json() == b.canonical_json()


@_SETTINGS
@given(
    st.integers(min_value=1, max_value=3),
    st.lists(st.integers(min_value=1, max_value=2), min_size=3, max_size=3),
    st.integers(min_value=0, max_value=100),
)
def test_h3_edge_removal_monotonicity(n_articles: int, ev_counts: list[int], pick: int) -> None:
    nodes: list[KGNode] = []
    edges: list[KGEdge] = []
    for i in range(n_articles):
        nodes += [_node(f"A{i}", "ARTICLE"), _node(f"C{i}", "CONTROL")]
        edges.append(_edge(f"A{i}", f"C{i}", "REQUIRES"))
        for j in range(ev_counts[i]):
            nodes.append(_node(f"E{i}_{j}", "EVIDENCE"))
            edges.append(_edge(f"C{i}", f"E{i}_{j}", "EVIDENCED_BY"))
    scope = [f"A{i}" for i in range(n_articles)]
    assert verify_compliance_paths(nodes, edges, scope).status == "PROVEN"

    removed = edges[pick % len(edges)]
    rest = [e for e in edges if e != removed]
    v = verify_compliance_paths(nodes, rest, scope)
    idx = int(removed.src_id[1:])
    if removed.kind == "REQUIRES":
        assert v.status == "REJECTED"
        assert ("KG_ARTICLE_NO_CONTROL", removed.src_id) in {(g.code, g.node_id) for g in v.gaps}
    elif ev_counts[idx] == 1:
        assert v.status == "REJECTED"
        assert ("KG_CONTROL_NO_EVIDENCE", removed.src_id) in {(g.code, g.node_id) for g in v.gaps}
    else:
        assert v.status == "REJECTED"
        assert {g.code for g in v.gaps} == {"KG_ORPHAN_EVIDENCE"}
