import csv
import io
from collections import Counter

from app.engine import reconcile
from app.ingest import parse_all
from app.sample import CUSTOMERS, STATEMENT_END, build_dataset, to_csv_rows


def _encode(rows):
    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode()


def test_sample_is_deterministic():
    assert build_dataset() == build_dataset()


def test_every_planted_discrepancy_is_found(result, dataset):
    found = Counter(f.type for f in result.findings)
    planted = Counter(entry["type"] for entry in dataset.manifest)
    for type_, count in planted.items():
        assert found[type_] >= count, f"{type_} planted {count}x, found {found[type_]}x"


def test_nothing_extra_is_reported(result, dataset):
    planted = Counter(entry["type"] for entry in dataset.manifest)
    # the planted problems also leave four invoices overdue: that is a real finding,
    # not a false positive, and the count is pinned so a rule change shows up here
    planted["missing_payment"] = 4
    assert Counter(f.type for f in result.findings) == planted


def test_manifest_anchors_appear_in_the_findings(result, dataset):
    haystack = " ".join(f"{f.key} {f.reason} {f.evidence}" for f in result.findings)
    for entry in dataset.manifest:
        assert entry["anchor"] in haystack, entry


def test_bank_statement_is_fully_accounted_for(result):
    assert result.summary["counts"]["unmatched_bank_lines"] == 0
    assert result.summary["amounts_cents"]["unaccounted_bank"] == 0


def test_match_rate_reflects_the_planted_noise(result):
    assert 90.0 <= result.summary["match_rate_pct"] < 100.0


def test_statement_period_is_the_synthetic_quarter(result, dataset):
    assert result.summary["statement_end"] == STATEMENT_END.isoformat()
    assert result.summary["statement_start"] == min(b.txn_date for b in dataset.bank).isoformat()


def test_csv_export_round_trips_to_the_same_records(dataset):
    rows = to_csv_rows(dataset)
    invoices, payments, bank, statement_end = parse_all(
        _encode(rows["bank_statement.csv"]),
        _encode(rows["sales_ledger.csv"]),
        _encode(rows["payments.csv"]),
    )
    assert statement_end == STATEMENT_END
    assert len(invoices) == len(dataset.invoices)
    assert len(payments) == len(dataset.payments)
    assert len(bank) == len(dataset.bank)
    assert {(i.invoice_no, i.amount_cents) for i in invoices} == {
        (i.invoice_no, i.amount_cents) for i in dataset.invoices}
    assert {(b.txn_date, b.amount_cents) for b in bank} == {
        (b.txn_date, b.amount_cents) for b in dataset.bank}


def test_reconciling_the_csvs_gives_the_same_answer(dataset, result):
    rows = to_csv_rows(dataset)
    invoices, payments, bank, statement_end = parse_all(
        _encode(rows["bank_statement.csv"]),
        _encode(rows["sales_ledger.csv"]),
        _encode(rows["payments.csv"]),
    )
    from_csv = reconcile(invoices, payments, bank, statement_end)
    assert Counter(f.type for f in from_csv.findings) == Counter(f.type for f in result.findings)
    assert from_csv.summary["amounts_cents"]["bank_total"] == result.summary["amounts_cents"]["bank_total"]


def test_all_parties_are_fictional(dataset):
    for invoice in dataset.invoices:
        assert invoice.customer in CUSTOMERS
    for payment in dataset.payments:
        assert payment.payer in CUSTOMERS
