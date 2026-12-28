"""CSV ingestion with validation.

A finance team exports three files; this module turns them into records or
returns a list of problems with row numbers, so the UI can say exactly which
line to fix instead of failing silently.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from .models import BankTxn, Invoice, Payment

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 50_000
MAX_REPORTED_ERRORS = 20

BANK_COLUMNS = {
    "date": ("date", "txn_date", "transaction_date", "value_date"),
    "description": ("description", "narration", "details", "particulars"),
    "reference": ("reference", "ref", "cheque_no", "cheque", "document"),
    "amount": ("amount", "value", "net_amount"),
    "credit": ("credit", "credit_amount", "money_in"),
    "debit": ("debit", "debit_amount", "money_out"),
}
LEDGER_COLUMNS = {
    "invoice_no": ("invoice_no", "invoice", "invoice_number", "number", "doc_no"),
    "customer": ("customer", "client", "customer_name", "party"),
    "issue_date": ("issue_date", "date", "invoice_date"),
    "due_date": ("due_date", "due", "payment_due"),
    "amount": ("amount", "total", "amount_due", "value"),
}
PAYMENT_COLUMNS = {
    "payment_ref": ("payment_ref", "ref", "receipt_no", "receipt", "transaction_ref"),
    "invoice_no": ("invoice_no", "invoice", "invoice_number"),
    "payer": ("payer", "customer", "customer_name", "party"),
    "paid_date": ("paid_date", "date", "payment_date", "received_date"),
    "amount": ("amount", "amount_paid", "value", "received"),
    "fee": ("fee", "fees", "charges", "commission"),
    "method": ("method", "channel", "mode", "type"),
}


class IngestError(ValueError):
    """Raised when a file cannot be read; carries row-level detail."""

    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.errors = errors or []


def _decode(content: bytes, name: str) -> str:
    if not content:
        raise IngestError(f"{name} is empty.")
    if len(content) > MAX_BYTES:
        raise IngestError(f"{name} is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    for encoding in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestError(f"{name} is not text the tool can read; export it as CSV UTF-8.")


def _read_rows(content: bytes, name: str, spec: dict[str, tuple[str, ...]]) -> list[dict[str, str]]:
    text = _decode(content, name)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)
    if not rows:
        raise IngestError(f"{name} has no rows.")
    header = [h.strip().lower().replace(" ", "_") for h in rows[0]]
    mapping: dict[str, int] = {}
    for field, aliases in spec.items():
        for alias in aliases:
            if alias in header:
                mapping[field] = header.index(alias)
                break
    optional = {"credit", "debit", "fee", "method", "description", "reference",
                "customer", "invoice_no", "payer"}
    required = [f for f in spec if f not in optional]
    missing = [f for f in required if f not in mapping]
    if "amount" not in mapping and ("credit" in mapping or "debit" in mapping):
        missing = [f for f in missing if f != "amount"]
    if missing:
        raise IngestError(
            f"{name} is missing the column(s) {', '.join(sorted(set(missing)))}. "
            f"Found: {', '.join(header[:12])}."
        )
    body = rows[1:]
    if not body:
        raise IngestError(f"{name} has a header but no data rows.")
    if len(body) > MAX_ROWS:
        raise IngestError(f"{name} has {len(body):,} rows; the limit is {MAX_ROWS:,}.")
    out: list[dict[str, str]] = []
    for index, row in enumerate(body, start=2):
        if not any(cell.strip() for cell in row):
            continue
        record = {"_row": str(index)}
        for field, position in mapping.items():
            record[field] = row[position].strip() if position < len(row) else ""
        out.append(record)
    return out


def _parse_date(value: str, row: str, field: str, errors: list[dict]) -> date | None:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    errors.append({"row": row, "field": field, "message": f"'{value}' is not a date (use YYYY-MM-DD)."})
    return None


def _parse_cents(value: str, row: str, field: str, errors: list[dict]) -> int | None:
    cleaned = value.replace(",", "").replace(" ", "").replace("\u00a0", "")
    if cleaned in ("", "-"):
        return 0
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    if negative:
        cleaned = cleaned[1:-1]
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        errors.append({"row": row, "field": field, "message": f"'{value}' is not a number."})
        return None
    if abs(amount) > Decimal("1000000000"):
        errors.append({"row": row, "field": field, "message": "amount is out of range."})
        return None
    cents = int((amount * 100).quantize(Decimal("1")))
    return -cents if negative else cents


def parse_bank(content: bytes) -> list[BankTxn]:
    rows = _read_rows(content, "the bank statement", BANK_COLUMNS)
    errors: list[dict] = []
    out: list[BankTxn] = []
    for record in rows:
        row = record["_row"]
        txn_date = _parse_date(record.get("date", ""), row, "date", errors)
        amount: int | None = None
        if record.get("amount"):
            amount = _parse_cents(record["amount"], row, "amount", errors)
        else:
            credit = _parse_cents(record.get("credit", "") or "0", row, "credit", errors)
            debit = _parse_cents(record.get("debit", "") or "0", row, "debit", errors)
            if credit is not None and debit is not None:
                amount = credit - debit
        if txn_date is None or amount is None:
            continue
        out.append(BankTxn(id=f"BNK-{row}", txn_date=txn_date,
                           description=record.get("description", ""),
                           reference=record.get("reference", ""),
                           amount_cents=amount))
    if errors:
        raise IngestError(f"{len(errors)} problem(s) in the bank statement.",
                          errors[:MAX_REPORTED_ERRORS])
    if not out:
        raise IngestError("The bank statement has no usable rows.")
    return out


def parse_ledger(content: bytes) -> list[Invoice]:
    rows = _read_rows(content, "the sales ledger", LEDGER_COLUMNS)
    errors: list[dict] = []
    out: list[Invoice] = []
    seen: set[str] = set()
    for record in rows:
        row = record["_row"]
        invoice_no = record.get("invoice_no", "")
        if not invoice_no:
            errors.append({"row": row, "field": "invoice_no", "message": "invoice number is required."})
            continue
        if invoice_no.lower() in seen:
            errors.append({"row": row, "field": "invoice_no", "message": f"{invoice_no} appears twice."})
            continue
        seen.add(invoice_no.lower())
        issue = _parse_date(record.get("issue_date", ""), row, "issue_date", errors)
        due = _parse_date(record.get("due_date", ""), row, "due_date", errors)
        amount = _parse_cents(record.get("amount", ""), row, "amount", errors)
        if issue is None or due is None or amount is None:
            continue
        if due < issue:
            errors.append({"row": row, "field": "due_date", "message": "due date is before the issue date."})
            continue
        if amount <= 0:
            errors.append({"row": row, "field": "amount", "message": "invoice amount must be positive."})
            continue
        out.append(Invoice(id=f"INVROW-{row}", invoice_no=invoice_no,
                           customer=record.get("customer", ""), issue_date=issue,
                           due_date=due, amount_cents=amount))
    if errors:
        raise IngestError(f"{len(errors)} problem(s) in the sales ledger.",
                          errors[:MAX_REPORTED_ERRORS])
    if not out:
        raise IngestError("The sales ledger has no usable rows.")
    return out


def parse_payments(content: bytes) -> list[Payment]:
    rows = _read_rows(content, "the payments export", PAYMENT_COLUMNS)
    errors: list[dict] = []
    out: list[Payment] = []
    seen: set[str] = set()
    for record in rows:
        row = record["_row"]
        ref = record.get("payment_ref", "")
        if not ref:
            errors.append({"row": row, "field": "payment_ref", "message": "payment reference is required."})
            continue
        if ref.lower() in seen:
            errors.append({"row": row, "field": "payment_ref", "message": f"{ref} appears twice."})
            continue
        seen.add(ref.lower())
        paid = _parse_date(record.get("paid_date", ""), row, "paid_date", errors)
        amount = _parse_cents(record.get("amount", ""), row, "amount", errors)
        fee = _parse_cents(record.get("fee", "") or "0", row, "fee", errors) or 0
        if paid is None or amount is None:
            continue
        if amount <= 0:
            errors.append({"row": row, "field": "amount", "message": "payment amount must be positive."})
            continue
        if fee < 0 or fee >= amount:
            errors.append({"row": row, "field": "fee", "message": "fee must be zero or less than the amount."})
            continue
        out.append(Payment(id=f"PAY-{row}", payment_ref=ref,
                           invoice_no=(record.get("invoice_no") or None),
                           payer=record.get("payer", ""), paid_date=paid,
                           amount_cents=amount, fee_cents=fee,
                           method=record.get("method", "") or "bank_transfer"))
    if errors:
        raise IngestError(f"{len(errors)} problem(s) in the payments export.",
                          errors[:MAX_REPORTED_ERRORS])
    if not out:
        raise IngestError("The payments export has no usable rows.")
    return out


def parse_all(bank: bytes, ledger: bytes, payments: bytes) -> tuple[list[Invoice], list[Payment], list[BankTxn], date]:
    invoices = parse_ledger(ledger)
    payment_rows = parse_payments(payments)
    bank_rows = parse_bank(bank)
    statement_end = max(b.txn_date for b in bank_rows)
    return invoices, payment_rows, bank_rows, statement_end
