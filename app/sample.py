"""Deterministic synthetic sample data.

The data is invented: fictional company names, invented amounts, a fixed random
seed. It is generated the same way on every run, and every deliberate
discrepancy is written to a manifest so the test suite can assert that the
engine finds exactly what was planted and nothing else.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .models import BankTxn, Invoice, Payment

SEED = 20261228
START = date(2026, 9, 1)
STATEMENT_END = date(2026, 11, 30)

CUSTOMERS = [
    "Nile Trading Co.",
    "Delta Print Works",
    "Cairo Hardware Supplies",
    "Alexandria Textiles",
    "Giza Medical Supplies",
    "Mansoura Food Trading",
    "Suez Logistics Group",
    "Luxor Stone & Marble",
    "Tanta Paper Mills",
    "Aswan Cooling Systems",
    "Port Said Marine Parts",
    "Zagazig Packaging Co.",
]

METHODS = ["bank_transfer", "card", "instapay", "cheque"]


@dataclass
class Dataset:
    invoices: list[Invoice]
    payments: list[Payment]
    bank: list[BankTxn]
    manifest: list[dict[str, Any]]
    statement_end: date


def _cents(egp: float) -> int:
    return int(round(egp * 100))


def build_dataset(seed: int = SEED) -> Dataset:
    rng = random.Random(seed)
    invoices: list[Invoice] = []
    payments: list[Payment] = []
    bank: list[BankTxn] = []
    manifest: list[dict[str, Any]] = []

    invoice_count = 120
    issue_span = 74  # invoices are issued over the first 74 days of the quarter

    # role -> invoice index. Anything not listed is a clean, fully settled invoice.
    roles = {
        0: "bank_fee",
        7: "rounding",
        14: "duplicate_payment",
        21: "payment_not_on_statement",
        28: "overpayment",
        35: "underpayment",
        42: "timing_difference",
        49: "batched_deposit",
        50: "batched_deposit",
        51: "batched_deposit",
        56: "multi_invoice_receipt",
        68: "multi_invoice_receipt",
        63: "reference_missing",
        70: "invoice_not_found",
        40: "missing_payment",
        62: "missing_payment",
        77: "missing_payment",
        91: "missing_payment",
        3: "duplicate_bank_entry",
    }
    recent_unpaid = [116, 118, 119]  # issued late, not due yet at the statement date

    payment_seq = 50001
    bank_seq = 90001

    def add_bank(day: date, description: str, reference: str, amount_cents: int) -> BankTxn:
        nonlocal bank_seq
        txn = BankTxn(
            id=f"BNK-{bank_seq}",
            txn_date=day,
            description=description,
            reference=reference,
            amount_cents=amount_cents,
        )
        bank_seq += 1
        bank.append(txn)
        return txn

    def add_payment(day: date, invoice_no: str | None, payer: str,
                    amount_cents: int, fee_cents: int = 0, method: str = "bank_transfer") -> Payment:
        nonlocal payment_seq
        payment = Payment(
            id=f"PAY-{payment_seq}",
            payment_ref=f"PMT-{payment_seq}",
            invoice_no=invoice_no,
            payer=payer,
            paid_date=day,
            amount_cents=amount_cents,
            fee_cents=fee_cents,
            method=method,
        )
        payment_seq += 1
        payments.append(payment)
        return payment

    for index in range(invoice_count):
        customer = CUSTOMERS[index % len(CUSTOMERS)]
        issue = START + timedelta(days=int(index * issue_span / invoice_count) + rng.randint(0, 1))
        due = issue + timedelta(days=30)
        amount = rng.randrange(30_000, 2_500_000, 5)
        invoice_no = f"INV-{1001 + index}"
        role = roles.get(index)

        if role == "bank_fee":
            amount = _cents(10_000.00)
        elif role == "rounding":
            amount = _cents(1_234.56)
        elif role == "overpayment":
            amount = _cents(4_500.00)
        elif role == "underpayment":
            amount = _cents(9_800.00)
        elif role == "missing_payment":
            amount = _cents(rng.randrange(1800, 6400))
        elif role == "multi_invoice_receipt":
            amount = _cents(3_200.00 if index == 56 else 1_800.00)
        elif role in ("batched_deposit", "duplicate_payment", "reference_missing",
                      "invoice_not_found", "payment_not_on_statement", "timing_difference",
                      "duplicate_bank_entry"):
            amount = _cents(rng.randrange(700, 4200))

        invoice = Invoice(id=f"INVROW-{index + 1}", invoice_no=invoice_no, customer=customer,
                          issue_date=issue, due_date=due, amount_cents=amount)
        invoices.append(invoice)

        paid = issue + timedelta(days=rng.randint(1, 12))
        method = METHODS[index % len(METHODS)]

        if role == "missing_payment" or index in recent_unpaid:
            continue

        if role == "bank_fee":
            fee = _cents(75.00)
            payment = add_payment(paid, invoice_no, customer,
                                  amount, fee_cents=fee, method="card")
            add_bank(paid + timedelta(days=1), f"CARD SETTLEMENT {customer.upper()}",
                     invoice_no, amount - fee)
            manifest.append({"code": "FEE", "type": "bank_fee", "anchor": invoice_no,
                             "amount_cents": fee, "note": "card fee deducted before deposit"})
        elif role == "rounding":
            payment = add_payment(paid, invoice_no, customer, amount)
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount - 4)
            manifest.append({"code": "RND", "type": "rounding", "anchor": invoice_no,
                             "amount_cents": 4, "note": "4 cents lost to rounding"})
        elif role == "duplicate_payment":
            add_payment(paid, invoice_no, customer, amount)
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount)
            again = paid + timedelta(days=4)
            add_payment(again, invoice_no, customer, amount)
            add_bank(again + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount)
            manifest.append({"code": "DUP-PAY", "type": "duplicate_payment", "anchor": invoice_no,
                             "amount_cents": amount, "note": "same invoice collected twice"})
        elif role == "payment_not_on_statement":
            add_payment(paid, invoice_no, customer, amount)
            manifest.append({"code": "MISSING-BANK", "type": "payment_not_on_statement",
                             "anchor": invoice_no, "amount_cents": amount,
                             "note": "collection recorded, no deposit on the statement"})
        elif role == "overpayment":
            paid_amount = amount + _cents(1_500.00)
            add_payment(paid, invoice_no, customer, paid_amount)
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, paid_amount)
            manifest.append({"code": "OVER", "type": "overpayment", "anchor": invoice_no,
                             "amount_cents": _cents(1_500.00), "note": "1,500.00 over the invoice"})
        elif role == "underpayment":
            paid_amount = amount - _cents(2_000.00)
            add_payment(paid, invoice_no, customer, paid_amount)
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, paid_amount)
            manifest.append({"code": "UNDER", "type": "underpayment", "anchor": invoice_no,
                             "amount_cents": _cents(2_000.00), "note": "2,000.00 short"})
        elif role == "timing_difference":
            add_payment(paid, invoice_no, customer, amount)
            add_bank(paid + timedelta(days=12), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount)
            manifest.append({"code": "TIMING", "type": "timing_difference", "anchor": invoice_no,
                             "amount_cents": amount, "note": "deposited 12 days after collection"})
        elif role == "duplicate_bank_entry":
            payment = add_payment(paid, invoice_no, customer, amount)
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount)
            # the bank repeats the line: same day, same amount, same description
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount)
            manifest.append({"code": "DUP-BANK", "type": "duplicate_bank_entry",
                             "anchor": invoice_no, "amount_cents": amount,
                             "note": "statement line repeated"})
        elif role == "batched_deposit":
            add_payment(paid, invoice_no, customer, amount)
        elif role == "multi_invoice_receipt":
            pass  # no collection row: the receipt is a single bank transfer
        elif role == "reference_missing":
            pass  # no collection row, and the deposit carries no reference
        elif role == "invoice_not_found":
            add_payment(paid, "INV-9901", customer, amount)
            add_bank(paid + timedelta(days=1), f"TRANSFER FROM {customer.upper()}",
                     "INV-9901", amount)
            manifest.append({"code": "NO-INVOICE", "type": "invoice_not_found",
                             "anchor": "INV-9901", "amount_cents": amount,
                             "note": "paid against an invoice the ledger does not have"})
        else:
            add_payment(paid, invoice_no, customer, amount, method=method)
            add_bank(paid + timedelta(days=rng.randint(0, 2)), f"TRANSFER FROM {customer.upper()}",
                     invoice_no, amount)

    # --- incidents that are not tied to a single invoice -----------------
    # one deposit settling three payments from three customers
    batch = [p for p in payments if p.invoice_no in {"INV-1050", "INV-1051", "INV-1052"}]
    if batch:
        total = sum(p.amount_cents for p in batch)
        add_bank(batch[-1].paid_date + timedelta(days=2), "PAYMENT GATEWAY PAYOUT 88213",
                 "PAYOUT-88213", total)
        manifest.append({"code": "BATCH", "type": "batched_deposit",
                         "anchor": "PAYOUT-88213", "amount_cents": total,
                         "note": "one payout covers three collections"})

    # one deposit settling two invoices of the same customer
    pair = [i for i in invoices if i.invoice_no in {"INV-1057", "INV-1069"}]
    if len(pair) == 2:
        total = sum(i.amount_cents for i in pair)
        add_bank(pair[0].issue_date + timedelta(days=8), "TRANSFER " + pair[0].customer.upper(),
                 "BATCH-4417", total)
        manifest.append({"code": "MULTI", "type": "multi_invoice_receipt",
                         "anchor": "BATCH-4417", "amount_cents": total,
                         "note": "one transfer settles two invoices"})

    # a deposit with no reference that matches an invoice amount and payer name
    fuzzy_invoice = next(i for i in invoices if i.invoice_no == "INV-1064")
    add_bank(fuzzy_invoice.issue_date + timedelta(days=6),
             "TRANSFER FROM " + fuzzy_invoice.customer.upper(), "", fuzzy_invoice.amount_cents)
    manifest.append({"code": "NO-REF", "type": "reference_missing",
                     "anchor": "INV-1064", "amount_cents": fuzzy_invoice.amount_cents,
                     "note": "right amount and payer, no reference"})

    # money in with no ledger entry at all
    add_bank(date(2026, 11, 30), "CASH DEPOSIT BRANCH 012", "", _cents(7_350.00))
    manifest.append({"code": "UNKNOWN-IN", "type": "unidentified_receipt",
                     "anchor": "CASH DEPOSIT BRANCH 012", "amount_cents": _cents(7_350.00),
                     "note": "receipt nobody can explain"})

    # a bank charge that was never recorded
    add_bank(date(2026, 10, 31), "MONTHLY ACCOUNT FEE", "", -_cents(25.00))
    manifest.append({"code": "CHARGE", "type": "unrecorded_bank_charge",
                     "anchor": "MONTHLY ACCOUNT FEE", "amount_cents": _cents(25.00),
                     "note": "account fee not in the ledger"})

    # the payment behind INV-9901 was raised for an invoice that is not in the
    # ledger at all, so the matching invoice row is removed from the export
    invoices = [i for i in invoices if i.invoice_no != "INV-1071"]

    return Dataset(invoices=invoices, payments=payments, bank=bank,
                   manifest=manifest, statement_end=STATEMENT_END)


def to_csv_rows(dataset: Dataset) -> dict[str, list[list[str]]]:
    """Render the dataset as the three CSVs a finance team would export."""
    bank_rows = [["date", "description", "reference", "amount"]]
    for txn in dataset.bank:
        bank_rows.append([txn.txn_date.isoformat(), txn.description, txn.reference,
                          f"{txn.amount_cents / 100:.2f}"])
    ledger_rows = [["invoice_no", "customer", "issue_date", "due_date", "amount"]]
    for inv in dataset.invoices:
        ledger_rows.append([inv.invoice_no, inv.customer, inv.issue_date.isoformat(),
                            inv.due_date.isoformat(), f"{inv.amount_cents / 100:.2f}"])
    payment_rows = [["payment_ref", "invoice_no", "payer", "paid_date", "amount", "fee", "method"]]
    for pay in dataset.payments:
        payment_rows.append([pay.payment_ref, pay.invoice_no or "", pay.payer,
                             pay.paid_date.isoformat(), f"{pay.amount_cents / 100:.2f}",
                             f"{pay.fee_cents / 100:.2f}", pay.method])
    return {"bank_statement.csv": bank_rows, "sales_ledger.csv": ledger_rows,
            "payments.csv": payment_rows}
