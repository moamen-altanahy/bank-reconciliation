import csv
import io

import pytest

from app.ingest import MAX_BYTES, IngestError, parse_all, parse_bank, parse_ledger, parse_payments
from app.sample import build_dataset, to_csv_rows


def _csv(rows, delimiter=","):
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter).writerows(rows)
    return buffer.getvalue().encode()


@pytest.fixture()
def sample_csvs():
    rows = to_csv_rows(build_dataset())
    return {name: _csv(rows[name]) for name in rows}


def test_sample_files_parse(sample_csvs):
    invoices, payments, bank, end = parse_all(sample_csvs["bank_statement.csv"],
                                              sample_csvs["sales_ledger.csv"],
                                              sample_csvs["payments.csv"])
    assert len(invoices) == 119 and len(payments) == 111 and len(bank) == 113
    assert end.isoformat() == "2026-11-30"


def test_missing_column_is_reported():
    content = _csv([["date", "description"], ["2026-01-01", "x"]])
    with pytest.raises(IngestError) as error:
        parse_bank(content)
    assert "missing the column" in error.value.message


def test_bad_date_reports_the_row():
    content = _csv([["date", "description", "reference", "amount"],
                    ["31-31-2026", "x", "", "10.00"]])
    with pytest.raises(IngestError) as error:
        parse_bank(content)
    assert error.value.errors[0]["row"] == "2"
    assert "not a date" in error.value.errors[0]["message"]


def test_bad_amount_is_rejected():
    content = _csv([["date", "description", "reference", "amount"],
                    ["2026-01-01", "x", "", "ten pounds"]])
    with pytest.raises(IngestError) as error:
        parse_bank(content)
    assert "not a number" in error.value.errors[0]["message"]


def test_duplicate_invoice_number_is_rejected():
    content = _csv([["invoice_no", "customer", "issue_date", "due_date", "amount"],
                    ["INV-1", "A", "2026-01-01", "2026-01-31", "100.00"],
                    ["INV-1", "A", "2026-01-02", "2026-02-01", "200.00"]])
    with pytest.raises(IngestError) as error:
        parse_ledger(content)
    assert "appears twice" in error.value.errors[0]["message"]


def test_due_date_before_issue_date_is_rejected():
    content = _csv([["invoice_no", "customer", "issue_date", "due_date", "amount"],
                    ["INV-1", "A", "2026-02-01", "2026-01-01", "100.00"]])
    with pytest.raises(IngestError):
        parse_ledger(content)


def test_fee_larger_than_the_payment_is_rejected():
    content = _csv([["payment_ref", "invoice_no", "payer", "paid_date", "amount", "fee"],
                    ["PMT-1", "INV-1", "A", "2026-01-01", "100.00", "150.00"]])
    with pytest.raises(IngestError) as error:
        parse_payments(content)
    assert "fee" in error.value.errors[0]["field"]


def test_empty_file_is_rejected():
    with pytest.raises(IngestError):
        parse_bank(b"")


def test_oversized_file_is_rejected():
    with pytest.raises(IngestError) as error:
        parse_bank(b"a" * (MAX_BYTES + 1))
    assert "larger than" in error.value.message


def test_credit_and_debit_columns_are_supported():
    content = _csv([["date", "description", "credit", "debit"],
                    ["2026-01-01", "in", "100.00", ""],
                    ["2026-01-02", "out", "", "40.00"]])
    rows = parse_bank(content)
    assert [r.amount_cents for r in rows] == [100_00, -40_00]


def test_semicolon_delimited_bom_file_parses():
    body = "date;description;reference;amount\n2026-01-01;transfer;INV-1;10.00\n"
    rows = parse_bank(b"\xef\xbb\xbf" + body.encode())
    assert rows[0].amount_cents == 10_00


def test_thousands_separators_and_brackets_parse():
    content = _csv([["date", "description", "reference", "amount"],
                    ["2026-01-01", "x", "", "1,250.75"],
                    ["2026-01-02", "y", "", "(30.00)"]])
    rows = parse_bank(content)
    assert rows[0].amount_cents == 1250_75
    assert rows[1].amount_cents == -30_00


def test_payment_without_invoice_reference_is_allowed():
    content = _csv([["payment_ref", "invoice_no", "payer", "paid_date", "amount"],
                    ["PMT-1", "", "A", "2026-01-01", "100.00"]])
    rows = parse_payments(content)
    assert rows[0].invoice_no is None


def test_error_list_is_capped():
    rows = [["date", "description", "reference", "amount"]]
    rows += [["nope", "x", "", "10.00"] for _ in range(40)]
    with pytest.raises(IngestError) as error:
        parse_bank(_csv(rows))
    assert len(error.value.errors) <= 20
