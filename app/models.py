"""Domain records. All money is integer cents; all dates are date objects."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Invoice:
    """A receivable raised in the sales ledger."""

    id: str
    invoice_no: str
    customer: str
    issue_date: date
    due_date: date
    amount_cents: int


@dataclass(frozen=True)
class Payment:
    """A collection recorded in the payments / collections export."""

    id: str
    payment_ref: str
    invoice_no: str | None
    payer: str
    paid_date: date
    amount_cents: int
    fee_cents: int = 0
    method: str = "bank_transfer"


@dataclass(frozen=True)
class BankTxn:
    """A line on the bank statement. Credits are positive, debits negative."""

    id: str
    txn_date: date
    description: str
    reference: str
    amount_cents: int


@dataclass
class Match:
    bank_txn_id: str | None
    payment_id: str | None
    invoice_id: str | None
    amount_cents: int
    match_type: str
    confidence: float
    note: str = ""


@dataclass
class Finding:
    """One discrepancy with a plain-English reason and a recommended action."""

    key: str
    type: str
    severity: str
    amount_cents: int
    title: str
    reason: str
    action: str
    bank_txn_id: str | None = None
    payment_id: str | None = None
    invoice_id: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    matches: list[Match]
    findings: list[Finding]
    summary: dict[str, Any]
