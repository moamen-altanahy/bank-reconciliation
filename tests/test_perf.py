"""Performance on a statement far larger than the demo data."""
import time
from datetime import date, timedelta

from app.engine import reconcile
from app.models import BankTxn, Invoice, Payment

ROWS = 20_000
START = date(2026, 1, 1)


def _big_dataset(rows: int):
    invoices, payments, bank = [], [], []
    for n in range(rows):
        issued = START + timedelta(days=n % 300)
        customer = f"Customer {n % 500}"
        invoices.append(Invoice(id=f"i{n}", invoice_no=f"INV-{n}", customer=customer,
                                issue_date=issued, due_date=issued + timedelta(days=30),
                                amount_cents=1000 + (n % 900)))
        payments.append(Payment(id=f"p{n}", payment_ref=f"PMT-{n}", invoice_no=f"INV-{n}",
                                payer=customer, paid_date=issued + timedelta(days=2),
                                amount_cents=1000 + (n % 900)))
        bank.append(BankTxn(id=f"b{n}", txn_date=issued + timedelta(days=3),
                            description=f"TRANSFER FROM {customer.upper()}",
                            reference=f"INV-{n}", amount_cents=1000 + (n % 900)))
    return invoices, payments, bank


def test_twenty_thousand_rows_reconcile_quickly():
    invoices, payments, bank = _big_dataset(ROWS)
    started = time.perf_counter()
    result = reconcile(invoices, payments, bank)
    elapsed = time.perf_counter() - started
    assert result.summary["counts"]["bank_lines"] == ROWS
    assert result.summary["amounts_cents"]["unaccounted_bank"] == 0
    assert result.summary["match_rate_pct"] == 100.0
    assert elapsed < 25, f"20k rows took {elapsed:.1f}s"


def test_large_run_with_noise_still_terminates():
    invoices, payments, bank = _big_dataset(5_000)
    # remove 200 deposits and add 200 unexplained credits: the engine must not
    # lose track of a single bank line
    bank = bank[:-200] + [BankTxn(id=f"x{n}", txn_date=START, description="CASH",
                                  reference="", amount_cents=10_000 + n)
                          for n in range(200)]
    result = reconcile(invoices, payments, bank)
    assert result.summary["amounts_cents"]["unaccounted_bank"] == 0
    assert result.summary["counts"]["discrepancies"] >= 200
