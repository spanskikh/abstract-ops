"""Strict Pydantic v2 contracts for the traceable KAG compliance graph."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

NodeKind = Literal["ARTICLE", "CONTROL", "EVIDENCE"]
EdgeKind = Literal["REQUIRES", "EVIDENCED_BY"]
NodeStatus = Literal["VALID", "REVOKED"]
GapCode = Literal[
    "KG_EMPTY_SCOPE",
    "KG_UNKNOWN_NODE",
    "KG_DANGLING_EDGE",
    "KG_EDGE_TYPE_VIOLATION",
    "KG_ARTICLE_NO_CONTROL",
    "KG_CONTROL_NO_EVIDENCE",
    "KG_ORPHAN_EVIDENCE",
    "KG_SOLVER_UNKNOWN",
]
VerdictStatus = Literal["PROVEN", "REJECTED", "FAIL_CLOSED"]

FAIL_CLOSED_CODES: frozenset[str] = frozenset(
    {"KG_EMPTY_SCOPE", "KG_UNKNOWN_NODE", "KG_SOLVER_UNKNOWN"}
)

_STRICT = ConfigDict(strict=True, frozen=True, extra="forbid")


class KGNode(BaseModel):
    """One knowledge-graph node (Article, Control or Evidence)."""

    model_config = _STRICT

    node_id: str
    kind: NodeKind
    label: str
    status: NodeStatus = "VALID"
    temp_zone: str | None = None

    @model_validator(mode="after")
    def _non_empty_id(self) -> KGNode:
        if not self.node_id:
            raise ValueError("node_id must be non-empty")
        return self


class KGEdge(BaseModel):
    """One directed knowledge-graph edge."""

    model_config = _STRICT

    src_id: str
    dst_id: str
    kind: EdgeKind

    @model_validator(mode="after")
    def _no_self_loop(self) -> KGEdge:
        if self.src_id == self.dst_id:
            raise ValueError("src_id must differ from dst_id")
        return self


EdgeRef = tuple[str, str, EdgeKind]


class GraphGap(BaseModel):
    """A single deterministic graph gap."""

    model_config = _STRICT

    code: GapCode
    node_id: str
    edge: EdgeRef | None = None
    detail: str

    def sort_key(self) -> tuple[str, str, tuple[str, str, str], str]:
        return (self.code, self.node_id, self.edge or ("", "", ""), self.detail)


class PathVerdict(BaseModel):
    """Deterministic verdict; contains no timings or wall-clock data."""

    model_config = _STRICT

    status: VerdictStatus
    scope: tuple[str, ...]
    gaps: tuple[GraphGap, ...] = ()
    unsat_core: tuple[str, ...] = ()
    graph_sha256: str

    @model_validator(mode="after")
    def _check_invariants(self) -> PathVerdict:
        if len(self.graph_sha256) != 64 or any(
            ch not in "0123456789abcdef" for ch in self.graph_sha256
        ):
            raise ValueError("graph_sha256 must be 64 lowercase hex chars")
        if list(self.scope) != sorted(set(self.scope)):
            raise ValueError("scope must be sorted and unique")
        keys = [gap.sort_key() for gap in self.gaps]
        if keys != sorted(keys):
            raise ValueError("gaps must be deterministically sorted")
        if list(self.unsat_core) != sorted(self.unsat_core):
            raise ValueError("unsat_core must be sorted")
        clean = not self.gaps and not self.unsat_core
        if (self.status == "PROVEN") != clean:
            raise ValueError("PROVEN iff gaps and unsat_core are empty")
        has_fc = any(gap.code in FAIL_CLOSED_CODES for gap in self.gaps)
        if (self.status == "FAIL_CLOSED") != has_fc:
            raise ValueError("FAIL_CLOSED iff a fail-closed gap code is present")
        return self

    def canonical_json(self) -> str:
        """Return key-sorted JSON for stable persistence and comparison."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
