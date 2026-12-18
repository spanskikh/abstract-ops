"""Z3 path verifier for Article -> Control -> Evidence compliance graphs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence

import z3

from abstract_ops.kag_contracts import (
    EdgeKind,
    GapCode,
    GraphGap,
    KGEdge,
    KGNode,
    PathVerdict,
    VerdictStatus,
)

Z3_TIMEOUT_MS = 5000

_EDGE_KIND_PAIRS: dict[str, tuple[str, str]] = {
    "REQUIRES": ("ARTICLE", "CONTROL"),
    "EVIDENCED_BY": ("CONTROL", "EVIDENCE"),
}


def _graph_sha256(nodes: Sequence[KGNode], edges: Sequence[KGEdge], scope: Sequence[str]) -> str:
    payload = {
        "nodes": sorted(
            (n.model_dump(mode="json") for n in nodes),
            key=lambda d: json.dumps(d, sort_keys=True),
        ),
        "edges": sorted(
            {(e.src_id, e.dst_id, e.kind) for e in edges},
        ),
        "scope": list(scope),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _verdict(
    status: VerdictStatus,
    scope: Sequence[str],
    gaps: Iterable[GraphGap],
    unsat_core: Iterable[str],
    digest: str,
) -> PathVerdict:
    return PathVerdict(
        status=status,
        scope=tuple(scope),
        gaps=tuple(sorted(gaps, key=lambda g: g.sort_key())),
        unsat_core=tuple(sorted(set(unsat_core))),
        graph_sha256=digest,
    )


def _check_constraint(label: str, actual: bool) -> tuple[bool, bool]:
    """Return (violated, unknown) for one tracked invariant ``label``."""
    holds = z3.Bool("holds")
    fact = z3.Bool("fact")
    solver = z3.Solver()
    solver.set("timeout", Z3_TIMEOUT_MS)
    solver.assert_and_track(holds, label)
    solver.add(fact == z3.BoolVal(actual))
    solver.add(holds == fact)
    result = solver.check()
    if result == z3.sat:
        return False, False
    if result == z3.unsat:
        core = sorted(str(item) for item in solver.unsat_core())
        return core == [label], False
    return False, True


def verify_compliance_paths(
    nodes: Sequence[KGNode],
    edges: Sequence[KGEdge],
    scope: Sequence[str],
) -> PathVerdict:
    """Verify scoped Article->Control->Evidence paths; fail-closed on gaps."""
    scope_t = tuple(sorted(set(scope)))
    ordered = sorted(nodes, key=lambda n: (n.node_id, n.model_dump_json()))
    by_id: dict[str, KGNode] = {n.node_id: n for n in ordered}
    edge_set = sorted(
        {(e.src_id, e.dst_id, e.kind) for e in edges},
    )
    digest = _graph_sha256(nodes, edges, scope_t)

    # S0: empty scope
    if not scope_t:
        gap = GraphGap(code="KG_EMPTY_SCOPE", node_id="", detail="scope must be non-empty")
        return _verdict("FAIL_CLOSED", scope_t, [gap], [], digest)

    # S1: unknown or wrong-kind scope node
    s1 = [
        GraphGap(
            code="KG_UNKNOWN_NODE",
            node_id=sid,
            detail=f"scope node '{sid}' is missing or not an ARTICLE",
        )
        for sid in scope_t
        if sid not in by_id or by_id[sid].kind != "ARTICLE"
    ]
    if s1:
        return _verdict("FAIL_CLOSED", scope_t, s1, [], digest)

    # S2a / S2b: structural edge checks
    structural: list[GraphGap] = []
    for src, dst, kind in edge_set:
        ref: tuple[str, str, EdgeKind] = (src, dst, kind)
        missing = [nid for nid in (src, dst) if nid not in by_id]
        for nid in missing:
            structural.append(
                GraphGap(
                    code="KG_DANGLING_EDGE",
                    node_id=nid,
                    edge=ref,
                    detail=f"edge endpoint '{nid}' does not exist",
                )
            )
        if missing:
            continue
        want = _EDGE_KIND_PAIRS[kind]
        got = (by_id[src].kind, by_id[dst].kind)
        if got != want:
            structural.append(
                GraphGap(
                    code="KG_EDGE_TYPE_VIOLATION",
                    node_id=src,
                    edge=ref,
                    detail=f"{kind} requires {want[0]}->{want[1]}, got {got[0]}->{got[1]}",
                )
            )
    if structural:
        return _verdict("REJECTED", scope_t, structural, [], digest)

    # Adjacency (all edges are now well-typed)
    requires: dict[str, list[str]] = {}
    evidenced: dict[str, list[str]] = {}
    for src, dst, kind in edge_set:
        target = requires if kind == "REQUIRES" else evidenced
        target.setdefault(src, []).append(dst)

    def valid(nid: str) -> bool:
        return by_id[nid].status == "VALID"

    constraints: list[tuple[str, GapCode, str, bool, str]] = []
    required_controls: set[str] = set()
    for art in scope_t:
        ctrls = [c for c in requires.get(art, []) if valid(c)]
        required_controls.update(ctrls)
        constraints.append(
            (
                f"KG_ARTICLE_NO_CONTROL:{art}",
                "KG_ARTICLE_NO_CONTROL",
                art,
                bool(ctrls),
                f"article '{art}' has no VALID required CONTROL",
            )
        )
    for ctrl in sorted(required_controls):
        evs = [e for e in evidenced.get(ctrl, []) if valid(e)]
        constraints.append(
            (
                f"KG_CONTROL_NO_EVIDENCE:{ctrl}",
                "KG_CONTROL_NO_EVIDENCE",
                ctrl,
                bool(evs),
                f"control '{ctrl}' has no VALID EVIDENCE",
            )
        )
    chained_evidence: set[str] = set()
    for art_id, ctrl_ids in requires.items():
        if by_id[art_id].kind != "ARTICLE":
            continue
        for ctrl in ctrl_ids:
            chained_evidence.update(evidenced.get(ctrl, []))
    for nid in sorted(by_id):
        if by_id[nid].kind == "EVIDENCE":
            constraints.append(
                (
                    f"KG_ORPHAN_EVIDENCE:{nid}",
                    "KG_ORPHAN_EVIDENCE",
                    nid,
                    nid in chained_evidence,
                    f"evidence '{nid}' is outside any ARTICLE->CONTROL->EVIDENCE",
                )
            )

    gaps: list[GraphGap] = []
    core: list[str] = []
    for label, code, nid, actual, detail in constraints:
        violated, unknown = _check_constraint(label, actual)
        if unknown:
            gap = GraphGap(
                code="KG_SOLVER_UNKNOWN",
                node_id=nid,
                detail=f"solver returned unknown for '{label}'",
            )
            return _verdict("FAIL_CLOSED", scope_t, [gap], [], digest)
        if violated:
            gaps.append(GraphGap(code=code, node_id=nid, detail=detail))
            core.append(label)

    if gaps:
        return _verdict("REJECTED", scope_t, gaps, core, digest)
    return _verdict("PROVEN", scope_t, [], [], digest)
