"""Stdlib loopback HITL server for PQC/CBOM waiver queue (FEAT-035)."""

from __future__ import annotations

import html
import json
import threading
import urllib.parse
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import duckdb
from pydantic import ValidationError

from abstract_ops.waivers import (
    WaiverRecord,
    WaiverRequest,
    build_waiver_record,
    evaluate_waiver_request,
)

_LOOPBACK_HOST = "127.0.0.1"
_MAX_BODY_BYTES = 64 * 1024


def _load_flagged_components(db_path: Path) -> list[dict[str, Any]]:
    """Read failing/flagged CBOM rows strictly with read_only=True."""
    if not db_path.exists():
        return []
    with duckdb.connect(str(db_path), read_only=True) as conn:
        tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
        if "cbom_pqc_audits" not in tables:
            return []
        rows = conn.execute(
            """
            SELECT audit_id, bom_ref, algorithm, family, classification,
                   status, violations_json
            FROM cbom_pqc_audits
            WHERE status != 'SAT'
            ORDER BY audit_id, bom_ref
            """
        ).fetchall()

    items: list[dict[str, Any]] = []
    for audit_id, bom_ref, algorithm, family, cls, status, viol_json in rows:
        violations: list[str] = []
        if viol_json:
            try:
                parsed = json.loads(str(viol_json))
                if isinstance(parsed, list):
                    violations = [str(v) for v in parsed]
            except json.JSONDecodeError:
                violations = [str(viol_json)]
        items.append(
            {
                "audit_id": str(audit_id),
                "bom_ref": str(bom_ref),
                "algorithm": str(algorithm),
                "family": str(family),
                "classification": str(cls),
                "status": str(status),
                "violations": violations,
            }
        )
    return items


def _load_waiver_history(waiver_log: Path) -> list[WaiverRecord]:
    if not waiver_log.exists():
        return []
    records: list[WaiverRecord] = []
    for line in waiver_log.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(WaiverRecord.model_validate_json(line))
        except ValidationError:
            continue
    return records


def _render_html(
    flagged: list[dict[str, Any]],
    history: list[WaiverRecord],
    eval_date: date,
) -> str:
    flagged_rows = []
    for item in flagged:
        viols = ", ".join(item["violations"]) or "none"
        flagged_rows.append(
            "<tr>"
            f"<td>{html.escape(item['audit_id'], quote=True)}</td>"
            f"<td>{html.escape(item['bom_ref'], quote=True)}</td>"
            f"<td>{html.escape(item['algorithm'], quote=True)}</td>"
            f"<td>{html.escape(item['status'], quote=True)}</td>"
            f"<td>{html.escape(viols, quote=True)}</td>"
            "</tr>"
        )
    flagged_html = "\n".join(flagged_rows) or (
        "<tr><td colspan='5'>No flagged CBOM components.</td></tr>"
    )

    history_rows = []
    for rec in history:
        history_rows.append(
            "<tr>"
            f"<td>{html.escape(rec.timestamp, quote=True)}</td>"
            f"<td>{html.escape(rec.audit_id, quote=True)}</td>"
            f"<td>{html.escape(rec.bom_ref, quote=True)}</td>"
            f"<td>{html.escape(rec.decision, quote=True)}</td>"
            f"<td>{html.escape(rec.expires_on, quote=True)}</td>"
            f"<td>{html.escape(rec.reviewer, quote=True)}</td>"
            f"<td>{html.escape(rec.justification, quote=True)}</td>"
            "</tr>"
        )
    history_html = "\n".join(history_rows) or (
        "<tr><td colspan='7'>No waivers recorded yet.</td></tr>"
    )

    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<title>PQC/CBOM Waiver Queue</title></head><body>"
        f"<h1>PQC/CBOM Waiver Queue (eval_date={eval_date.isoformat()})</h1>"
        "<h2>Flagged Components</h2>"
        "<table border='1'><thead><tr>"
        "<th>Audit</th><th>bom_ref</th><th>Algorithm</th>"
        "<th>Status</th><th>Violations</th>"
        f"</tr></thead><tbody>{flagged_html}</tbody></table>"
        "<h2>Recorded Waivers</h2>"
        "<table border='1'><thead><tr>"
        "<th>Timestamp</th><th>Audit</th><th>bom_ref</th><th>Decision</th>"
        "<th>Expires</th><th>Reviewer</th><th>Justification</th>"
        f"</tr></thead><tbody>{history_html}</tbody></table>"
        "</body></html>"
    )


class WaiverQueueServer(ThreadingHTTPServer):
    """Loopback-only HTTP server holding read/write paths and lock."""

    def __init__(
        self,
        *,
        db_path: Path,
        waiver_log: Path,
        evaluation_date: date,
        host: str = _LOOPBACK_HOST,
        port: int = 0,
    ) -> None:
        if host != _LOOPBACK_HOST:
            raise ValueError(f"host must be {_LOOPBACK_HOST!r}, got {host!r}")
        self.db_path = db_path
        self.waiver_log = waiver_log
        self.evaluation_date = evaluation_date
        self.waiver_lock = threading.Lock()
        super().__init__((host, port), _WaiverHandler)


class _WaiverHandler(BaseHTTPRequestHandler):
    server: WaiverQueueServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, code: int, content_type: str, body: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        if self.path != "/":
            self._send(404, "text/plain; charset=utf-8", "Not Found")
            return
        flagged = _load_flagged_components(self.server.db_path)
        history = _load_waiver_history(self.server.waiver_log)
        html_body = _render_html(flagged, history, self.server.evaluation_date)
        self._send(200, "text/html; charset=utf-8", html_body)

    def do_POST(self) -> None:
        if self.path != "/waivers":
            self._send(404, "text/plain; charset=utf-8", "Not Found")
            return
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or not raw_len.isdigit():
            self._send(400, "text/plain; charset=utf-8", "Invalid Content-Length")
            return
        length = int(raw_len)
        if length <= 0 or length > _MAX_BODY_BYTES:
            self._send(400, "text/plain; charset=utf-8", "Invalid body size")
            return

        raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
        parsed_qs = urllib.parse.parse_qs(raw_body, keep_blank_values=True)
        fields: dict[str, str] = {}
        for key, values in parsed_qs.items():
            if len(values) != 1:
                self._send(400, "text/plain; charset=utf-8", "Duplicate field")
                return
            fields[key] = values[0]

        try:
            waiver_req = WaiverRequest.model_validate(fields)
        except ValidationError as exc:
            self._send(400, "text/plain; charset=utf-8", str(exc))
            return

        flagged = _load_flagged_components(self.server.db_path)
        matching = [
            row
            for row in flagged
            if row["audit_id"] == waiver_req.audit_id
            and row["bom_ref"] == waiver_req.bom_ref
        ]
        unsat_core = matching[0]["violations"] if matching else []

        verdict = evaluate_waiver_request(
            waiver_req,
            unsat_core=unsat_core,
            evaluation_date=self.server.evaluation_date,
        )
        if not verdict.allowed:
            self._send(409, "text/plain; charset=utf-8", verdict.reason)
            return

        record = build_waiver_record(waiver_req)
        with self.server.waiver_lock:
            self.server.waiver_log.parent.mkdir(parents=True, exist_ok=True)
            with self.server.waiver_log.open("a", encoding="utf-8") as fh:
                fh.write(record.model_dump_json() + "\n")

        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Content-Length", "0")
        self.end_headers()


def create_waiver_server(
    *,
    db_path: Path,
    waiver_log: Path,
    evaluation_date: date,
    host: str = _LOOPBACK_HOST,
    port: int = 0,
) -> WaiverQueueServer:
    """Create a loopback-only PQC/CBOM waiver queue server."""
    return WaiverQueueServer(
        db_path=db_path,
        waiver_log=waiver_log,
        evaluation_date=evaluation_date,
        host=host,
        port=port,
    )
