"""Run orchestration and read models used by the API and the UI."""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timezone
from typing import Any, Iterable, Sequence

from .db import Database
from .engine import reconcile
from .models import BankTxn, Invoice, Payment
from .sample import STATEMENT_END, build_dataset

SAMPLE_RUN_ID = "run-sample-2026-q3"
VALID_STATUSES = ("open", "resolved", "accepted")
MAX_PAGE = 200


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def ensure_sample_run(db: Database) -> str:
    """Create the demo run once; every later call is a no-op."""
    existing = db.query_one("SELECT id FROM runs WHERE id = ?", (SAMPLE_RUN_ID,))
    if existing:
        return SAMPLE_RUN_ID
    dataset = build_dataset()
    create_run(db, dataset.invoices, dataset.payments, dataset.bank,
               label="Q3 2026 sample ledger (synthetic)", source="sample",
               statement_end=dataset.statement_end, run_id=SAMPLE_RUN_ID)
    return SAMPLE_RUN_ID


def create_run(db: Database, invoices: Sequence[Invoice], payments: Sequence[Payment],
               bank: Sequence[BankTxn], *, label: str, source: str,
               statement_end: date | None = None, run_id: str | None = None) -> str:
    run_id = run_id or f"run-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{abs(hash(label)) % 10000:04d}"
    result = reconcile(invoices, payments, bank, statement_end)

    db.execute("DELETE FROM discrepancies WHERE run_id = ?", (run_id,))
    db.execute("DELETE FROM matches WHERE run_id = ?", (run_id,))
    db.execute("DELETE FROM bank_txns WHERE run_id = ?", (run_id,))
    db.execute("DELETE FROM invoices WHERE run_id = ?", (run_id,))
    db.execute("DELETE FROM payments WHERE run_id = ?", (run_id,))
    db.execute("DELETE FROM runs WHERE id = ?", (run_id,))

    summary = dict(result.summary)
    summary.update({"run_id": run_id, "label": label, "source": source, "created_at": _now()})
    db.execute(
        "INSERT INTO runs (id, created_at, source, label, statement_start, statement_end, summary_json)"
        " VALUES (?,?,?,?,?,?,?)",
        (run_id, summary["created_at"], source, label, summary.get("statement_start"),
         summary.get("statement_end"), json.dumps(summary)),
    )
    db.executemany(
        "INSERT INTO bank_txns (run_id, id, txn_date, description, reference, amount_cents)"
        " VALUES (?,?,?,?,?,?)",
        [(run_id, b.id, b.txn_date.isoformat(), b.description, b.reference, b.amount_cents) for b in bank],
    )
    db.executemany(
        "INSERT INTO invoices (run_id, id, invoice_no, customer, issue_date, due_date, amount_cents)"
        " VALUES (?,?,?,?,?,?,?)",
        [(run_id, i.id, i.invoice_no, i.customer, i.issue_date.isoformat(), i.due_date.isoformat(),
          i.amount_cents) for i in invoices],
    )
    db.executemany(
        "INSERT INTO payments (run_id, id, payment_ref, invoice_no, payer, paid_date, amount_cents,"
        " fee_cents, method) VALUES (?,?,?,?,?,?,?,?,?)",
        [(run_id, p.id, p.payment_ref, p.invoice_no, p.payer, p.paid_date.isoformat(),
          p.amount_cents, p.fee_cents, p.method) for p in payments],
    )
    db.executemany(
        "INSERT INTO matches (run_id, seq, bank_txn_id, payment_id, invoice_id, amount_cents,"
        " match_type, confidence, note) VALUES (?,?,?,?,?,?,?,?,?)",
        [(run_id, n, m.bank_txn_id, m.payment_id, m.invoice_id, m.amount_cents, m.match_type,
          m.confidence, m.note) for n, m in enumerate(result.matches)],
    )
    db.executemany(
        "INSERT INTO discrepancies (run_id, id, type, severity, amount_cents, title, reason, action,"
        " bank_txn_id, payment_id, invoice_id, evidence_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(run_id, f.key, f.type, f.severity, f.amount_cents, f.title, f.reason, f.action,
          f.bank_txn_id, f.payment_id, f.invoice_id, json.dumps(f.evidence), "open")
         for f in result.findings],
    )
    return run_id


# -- read models -------------------------------------------------------
def list_runs(db: Database, limit: int = 20) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, label, source, created_at, statement_start, statement_end, summary_json"
        " FROM runs ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 50)),),
    )
    out = []
    for row in rows:
        summary = json.loads(row.pop("summary_json"))
        out.append({**row,
                    "counts": summary.get("counts", {}),
                    "amounts_cents": summary.get("amounts_cents", {}),
                    "match_rate_pct": summary.get("match_rate_pct"),
                    "open_discrepancies": summary.get("open_discrepancies")})
    return out


def get_run(db: Database, run_id: str) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM runs WHERE id = ?", (run_id,))
    if not row:
        return None
    summary = json.loads(row.pop("summary_json"))
    status_rows = db.query(
        "SELECT status, COUNT(*) AS n FROM discrepancies WHERE run_id = ? GROUP BY status", (run_id,))
    by_status = {r["status"]: r["n"] for r in status_rows}
    return {**summary, "status_counts": by_status}


def _discrepancy_row(row: dict[str, Any]) -> dict[str, Any]:
    evidence = row.pop("evidence_json", "{}")
    try:
        row["evidence"] = json.loads(evidence or "{}")
    except json.JSONDecodeError:
        row["evidence"] = {}
    return row


def list_discrepancies(db: Database, run_id: str, *, type_: str | None = None,
                       severity: str | None = None, status: str | None = None,
                       query: str | None = None, limit: int = 50,
                       offset: int = 0) -> dict[str, Any]:
    where = ["d.run_id = ?"]
    params: list[Any] = [run_id]
    if type_:
        where.append("d.type = ?")
        params.append(type_)
    if severity:
        where.append("d.severity = ?")
        params.append(severity)
    if status:
        where.append("d.status = ?")
        params.append(status)
    if query:
        where.append("(d.reason LIKE ? OR d.title LIKE ? OR d.id LIKE ?)")
        like = f"%{query}%"
        params.extend([like, like, like])
    clause = " AND ".join(where)
    total = db.query_one(f"SELECT COUNT(*) AS n FROM discrepancies d WHERE {clause}", params)
    limit = max(1, min(limit, MAX_PAGE))
    rows = db.query(
        "SELECT d.*, i.invoice_no, i.customer, p.payment_ref, p.payer, b.description AS bank_description,"
        " b.txn_date AS bank_date"
        " FROM discrepancies d"
        " LEFT JOIN invoices i ON i.run_id = d.run_id AND i.id = d.invoice_id"
        " LEFT JOIN payments p ON p.run_id = d.run_id AND p.id = d.payment_id"
        " LEFT JOIN bank_txns b ON b.run_id = d.run_id AND b.id = d.bank_txn_id"
        f" WHERE {clause}"
        " ORDER BY CASE d.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END,"
        " ABS(d.amount_cents) DESC, d.id LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )
    return {"total": total["n"] if total else 0, "limit": limit, "offset": offset,
            "items": [_discrepancy_row(r) for r in rows]}


def get_discrepancy(db: Database, run_id: str, disc_id: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT d.*, i.invoice_no, i.customer, i.issue_date, i.due_date, i.amount_cents AS invoice_amount,"
        " p.payment_ref, p.payer, p.paid_date, p.amount_cents AS payment_amount, p.fee_cents,"
        " b.description AS bank_description, b.txn_date AS bank_date, b.reference AS bank_reference,"
        " b.amount_cents AS bank_amount"
        " FROM discrepancies d"
        " LEFT JOIN invoices i ON i.run_id = d.run_id AND i.id = d.invoice_id"
        " LEFT JOIN payments p ON p.run_id = d.run_id AND p.id = d.payment_id"
        " LEFT JOIN bank_txns b ON b.run_id = d.run_id AND b.id = d.bank_txn_id"
        " WHERE d.run_id = ? AND d.id = ?", (run_id, disc_id))
    if not row:
        return None
    row = _discrepancy_row(row)
    row["related"] = _related_records(db, run_id, row.get("evidence") or {})
    row["matches"] = db.query(
        "SELECT m.*, i.invoice_no, p.payment_ref, b.description AS bank_description"
        " FROM matches m"
        " LEFT JOIN invoices i ON i.run_id = m.run_id AND i.id = m.invoice_id"
        " LEFT JOIN payments p ON p.run_id = m.run_id AND p.id = m.payment_id"
        " LEFT JOIN bank_txns b ON b.run_id = m.run_id AND b.id = m.bank_txn_id"
        " WHERE m.run_id = ? AND (m.bank_txn_id = ? OR m.payment_id = ? OR m.invoice_id = ?)",
        (run_id, row.get("bank_txn_id") or "", row.get("payment_id") or "", row.get("invoice_id") or ""),
    )
    return row


def _related_records(db: Database, run_id: str, evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """The other records a reviewer needs to understand the finding."""
    refs: list[str] = []
    refs.extend(evidence.get("payment_refs") or [])
    refs.extend(evidence.get("invoice_nos") or [])
    for key in ("first_payment_ref", "duplicate_payment_ref", "payment_ref"):
        if evidence.get(key):
            refs.append(evidence[key])
    out: list[dict[str, Any]] = []
    for ref in dict.fromkeys(refs):
        payment = db.query_one(
            "SELECT payment_ref, payer, paid_date, amount_cents, invoice_no FROM payments"
            " WHERE run_id = ? AND payment_ref = ?", (run_id, ref))
        if payment:
            out.append({"kind": "payment", **payment})
            continue
        invoice = db.query_one(
            "SELECT invoice_no, customer, issue_date, due_date, amount_cents FROM invoices"
            " WHERE run_id = ? AND invoice_no = ?", (run_id, ref))
        if invoice:
            out.append({"kind": "invoice", **invoice})
    return out


def resolve_discrepancy(db: Database, run_id: str, disc_id: str, status: str,
                        note: str | None = None) -> dict[str, Any] | None:
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {', '.join(VALID_STATUSES)}")
    row = db.query_one("SELECT id FROM discrepancies WHERE run_id = ? AND id = ?", (run_id, disc_id))
    if not row:
        return None
    db.execute(
        "UPDATE discrepancies SET status = ?, resolution_note = ?, resolved_at = ?"
        " WHERE run_id = ? AND id = ?",
        (status, (note or "").strip()[:500] or None,
         None if status == "open" else _now(), run_id, disc_id),
    )
    return get_discrepancy(db, run_id, disc_id)


def list_matches(db: Database, run_id: str, limit: int = 100) -> list[dict[str, Any]]:
    return db.query(
        "SELECT m.*, i.invoice_no, p.payment_ref, b.description AS bank_description"
        " FROM matches m"
        " LEFT JOIN invoices i ON i.run_id = m.run_id AND i.id = m.invoice_id"
        " LEFT JOIN payments p ON p.run_id = m.run_id AND p.id = m.payment_id"
        " LEFT JOIN bank_txns b ON b.run_id = m.run_id AND b.id = m.bank_txn_id"
        " WHERE m.run_id = ? ORDER BY m.seq LIMIT ?", (run_id, max(1, min(limit, 500))),
    )


def list_source_rows(db: Database, run_id: str, kind: str, limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 500))
    if kind == "bank":
        return db.query("SELECT * FROM bank_txns WHERE run_id = ? ORDER BY txn_date, id LIMIT ?",
                        (run_id, limit))
    if kind == "invoices":
        return db.query("SELECT * FROM invoices WHERE run_id = ? ORDER BY issue_date, id LIMIT ?",
                        (run_id, limit))
    if kind == "payments":
        return db.query("SELECT * FROM payments WHERE run_id = ? ORDER BY paid_date, id LIMIT ?",
                        (run_id, limit))
    raise ValueError("kind must be bank, invoices or payments")


def export_csv(db: Database, run_id: str) -> str:
    rows = db.query(
        "SELECT d.severity, d.type, d.title, d.amount_cents, d.status, i.invoice_no, p.payment_ref,"
        " b.txn_date AS bank_date, d.reason, d.action, d.resolution_note"
        " FROM discrepancies d"
        " LEFT JOIN invoices i ON i.run_id = d.run_id AND i.id = d.invoice_id"
        " LEFT JOIN payments p ON p.run_id = d.run_id AND p.id = d.payment_id"
        " LEFT JOIN bank_txns b ON b.run_id = d.run_id AND b.id = d.bank_txn_id"
        " WHERE d.run_id = ? ORDER BY d.severity, d.type", (run_id,))
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["severity", "type", "title", "amount", "status", "invoice_no", "payment_ref",
                     "bank_date", "reason", "recommended_action", "resolution_note"])
    for row in rows:
        writer.writerow([
            row["severity"], row["type"], row["title"], f"{row['amount_cents'] / 100:.2f}",
            row["status"], row["invoice_no"] or "", row["payment_ref"] or "",
            row["bank_date"] or "", row["reason"], row["action"], row["resolution_note"] or "",
        ])
    return buffer.getvalue()
