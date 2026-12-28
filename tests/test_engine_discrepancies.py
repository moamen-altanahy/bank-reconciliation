from datetime import date, timedelta

from app.engine import SEVERITY, reconcile
from app.models import BankTxn, Invoice, Payment

D0 = date(2026, 3, 1)


def inv(no, amount, customer="Nile Trading", due=None):
    return Invoice(id=f"i-{no}", invoice_no=no, customer=customer, issue_date=D0,
                   due_date=due or D0 + timedelta(days=30), amount_cents=amount)


def pay(no, amount, paid=None, fee=0, payer="Nile Trading", ref=None):
    paid = paid or D0 + timedelta(days=3)
    return Payment(id=f"p-{no}-{amount}-{paid}", payment_ref=ref or f"PMT-{no}",
                   invoice_no=no, payer=payer, paid_date=paid, amount_cents=amount, fee_cents=fee)


_BNK_SEQ = {"n": 0}


def bnk(amount, day=None, reference="", description="TRANSFER"):
    day = day or D0 + timedelta(days=4)
    _BNK_SEQ["n"] += 1
    return BankTxn(id=f"b-{_BNK_SEQ['n']}", txn_date=day, description=description,
                   reference=reference, amount_cents=amount)


def types(result):
    return [f.type for f in result.findings]


def test_duplicate_payment_is_high_severity():
    result = reconcile([inv("INV-1", 500_00)],
                       [pay("INV-1", 500_00), pay("INV-1", 500_00, paid=D0 + timedelta(days=6))],
                       [bnk(500_00, reference="INV-1"), bnk(500_00, day=D0 + timedelta(days=7), reference="INV-1")])
    assert types(result) == ["duplicate_payment"]
    assert result.findings[0].severity == "high"
    assert result.findings[0].evidence["duplicate_payment_ref"].startswith("PMT-")


def test_duplicate_bank_line_is_flagged_not_posted():
    result = reconcile([inv("INV-1", 400_00)], [pay("INV-1", 400_00)],
                       [bnk(400_00, reference="INV-1"), bnk(400_00, reference="INV-1")])
    assert types(result) == ["duplicate_bank_entry"]
    assert "bank" in result.findings[0].action


def test_payment_missing_from_statement():
    result = reconcile([inv("INV-1", 300_00)], [pay("INV-1", 300_00)], [])
    assert types(result) == ["payment_not_on_statement"]
    assert result.findings[0].severity == "high"


def test_invoice_missing_from_ledger():
    result = reconcile([], [pay("INV-77", 300_00)], [bnk(300_00, reference="INV-77")])
    assert types(result) == ["invoice_not_found"]


def test_unidentified_receipt():
    result = reconcile([], [], [bnk(1234_00, reference="", description="CASH DEPOSIT")])
    assert types(result) == ["unidentified_receipt"]
    assert result.findings[0].amount_cents == 1234_00


def test_unrecorded_bank_charge():
    result = reconcile([], [], [bnk(-25_00, reference="", description="MONTHLY ACCOUNT FEE")])
    assert types(result) == ["unrecorded_bank_charge"]
    assert result.findings[0].amount_cents == 25_00


def test_unidentified_debit():
    result = reconcile([], [], [bnk(-900_00, reference="", description="TRANSFER TO SUPPLIER")])
    assert types(result) == ["unidentified_debit"]
    assert result.findings[0].severity == "high"


def test_overpayment_reports_the_excess():
    result = reconcile([inv("INV-1", 1000_00)], [pay("INV-1", 1150_00)],
                       [bnk(1150_00, reference="INV-1")])
    assert types(result) == ["overpayment"]
    assert result.findings[0].amount_cents == 150_00


def test_underpayment_reports_the_shortfall():
    result = reconcile([inv("INV-1", 1000_00)], [pay("INV-1", 800_00)],
                       [bnk(800_00, reference="INV-1")])
    assert types(result) == ["underpayment"]
    assert result.findings[0].amount_cents == 200_00


def test_overdue_invoice_without_payment():
    result = reconcile([inv("INV-1", 700_00, due=D0 + timedelta(days=5))], [], [],
                       statement_end=D0 + timedelta(days=9))
    assert types(result) == ["missing_payment"]
    assert result.findings[0].evidence["days_late"] == 4


def test_invoice_not_due_yet_is_not_a_discrepancy():
    result = reconcile([inv("INV-1", 700_00, due=D0 + timedelta(days=40))], [], [],
                       statement_end=D0 + timedelta(days=10))
    assert result.findings == []


def test_orphan_payment_has_no_invoice_and_no_deposit():
    payment = Payment(id="p-x", payment_ref="PMT-X", invoice_no=None, payer="Unknown",
                      paid_date=D0, amount_cents=55_00)
    result = reconcile([], [payment], [])
    assert types(result) == ["orphan_payment"]


def test_every_finding_carries_reason_action_and_severity():
    result = reconcile([inv("INV-1", 1000_00)], [pay("INV-1", 900_00)],
                       [bnk(900_00, reference="INV-1")])
    for finding in result.findings:
        assert finding.reason and finding.action
        assert finding.severity == SEVERITY[finding.type]
        assert finding.title


def test_finding_keys_are_unique():
    result = reconcile([inv(f"INV-{n}", 100_00 * n) for n in range(1, 6)],
                       [pay(f"INV-{n}", 100_00 * n) for n in range(1, 6)],
                       [bnk(100_00 * n, reference=f"INV-{n}") for n in range(1, 4)])
    keys = [f.key for f in result.findings]
    assert len(keys) == len(set(keys))


def test_findings_are_sorted_by_severity():
    result = reconcile([inv("INV-1", 1000_00)], [pay("INV-1", 1000_00, fee=10_00)],
                       [bnk(990_00, reference="INV-1")])
    severities = [f.severity for f in result.findings]
    assert severities == sorted(severities, key=lambda s: ["high", "medium", "low", "info"].index(s))


def test_reason_quotes_the_amounts_in_plain_money():
    result = reconcile([inv("INV-1", 1234_56)], [pay("INV-1", 1234_56)], [bnk(1234_52, reference="INV-1")])
    assert "1,234.56" in result.findings[0].reason
    assert "1,234.52" in result.findings[0].reason
