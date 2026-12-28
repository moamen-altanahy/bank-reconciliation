from datetime import date, timedelta

from app.engine import reconcile
from app.models import BankTxn, Invoice, Payment

D0 = date(2026, 1, 1)


def invoice(no="INV-1", amount=100_00, customer="Nile Trading", issued=D0, due=None):
    return Invoice(id=f"row-{no}", invoice_no=no, customer=customer, issue_date=issued,
                   due_date=due or issued + timedelta(days=30), amount_cents=amount)


def payment(no="INV-1", amount=100_00, payer="Nile Trading", paid=D0 + timedelta(days=2), fee=0):
    return Payment(id=f"pay-{no}-{amount}", payment_ref=f"PMT-{no}", invoice_no=no,
                   payer=payer, paid_date=paid, amount_cents=amount, fee_cents=fee)


def bank(amount=100_00, day=D0 + timedelta(days=3), reference="INV-1",
         description="TRANSFER FROM NILE TRADING"):
    return BankTxn(id=f"bnk-{amount}-{day}", txn_date=day, description=description,
                   reference=reference, amount_cents=amount)


def test_exact_match_creates_no_finding():
    result = reconcile([invoice()], [payment()], [bank()])
    assert len(result.matches) == 1
    assert result.matches[0].match_type == "exact"
    assert result.matches[0].confidence == 1.0
    assert result.findings == []


def test_reference_is_matched_despite_formatting():
    result = reconcile([invoice(no="INV-1042")], [payment(no="inv1042")],
                       [bank(reference="PMT/INV-1042")])
    assert len(result.findings) == 0


def test_match_needs_the_amount_to_agree():
    result = reconcile([invoice(amount=100_00)], [payment(amount=90_00)], [bank(amount=90_00)])
    assert [f.type for f in result.findings] == ["underpayment"]
    assert result.findings[0].amount_cents == 10_00


def test_deposit_far_outside_the_window_is_a_timing_difference():
    late = D0 + timedelta(days=20)
    result = reconcile([invoice()], [payment()], [bank(day=late)])
    assert [f.type for f in result.findings] == ["timing_difference"]
    assert result.findings[0].evidence["gap_days"] == 18


def test_fee_deduction_is_matched_and_explained():
    result = reconcile([invoice(amount=100_00)],
                       [payment(amount=100_00, fee=7_50)],
                       [bank(amount=92_50)])
    assert [f.type for f in result.findings] == ["bank_fee"]
    assert result.findings[0].amount_cents == 7_50


def test_rounding_of_a_few_cents_is_low_severity():
    result = reconcile([invoice(amount=100_00)], [payment(amount=100_00)], [bank(amount=99_96)])
    assert [f.type for f in result.findings] == ["rounding"]
    assert result.findings[0].severity == "low"


def test_bank_credit_without_reference_matches_on_name_and_amount():
    result = reconcile([invoice(amount=250_00, customer="Delta Print Works")],
                       [],
                       [bank(amount=250_00, reference="", description="TRANSFER DELTA PRINT WORKS")])
    assert [f.type for f in result.findings] == ["reference_missing"]
    assert result.matches[0].match_type == "fuzzy"


def test_one_deposit_settling_three_payments():
    invoices = [invoice(no=f"INV-{n}", amount=n * 100_00) for n in (1, 2, 3)]
    payments = [payment(no=f"INV-{n}", amount=n * 100_00) for n in (1, 2, 3)]
    result = reconcile(invoices, payments, [bank(amount=600_00, reference="PAYOUT-1")])
    assert [f.type for f in result.findings] == ["batched_deposit"]
    assert len([m for m in result.matches if m.match_type == "split"]) == 3


def test_one_deposit_settling_two_invoices():
    invoices = [invoice(no="INV-1", amount=100_00), invoice(no="INV-2", amount=50_00)]
    result = reconcile(invoices, [], [bank(amount=150_00, reference="BATCH-1")])
    assert [f.type for f in result.findings] == ["multi_invoice_receipt"]


def test_every_bank_line_is_accounted_for():
    result = reconcile([invoice()], [payment()],
                       [bank(), bank(amount=999_00, reference="", description="CASH")])
    assert result.summary["counts"]["unmatched_bank_lines"] == 0
    assert result.summary["amounts_cents"]["unaccounted_bank"] == 0


def test_empty_inputs_are_handled():
    result = reconcile([], [], [])
    assert result.matches == [] and result.findings == []
    assert result.summary["match_rate_pct"] == 100.0


def test_runs_are_deterministic():
    args = ([invoice()], [payment()], [bank()])
    assert reconcile(*args).summary == reconcile(*args).summary
