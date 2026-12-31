# Star export

Copied by `scripts/export_star.py` from the app's own data files, the three CSVs the reconciliation engine reads. No row is typed by hand.

| file | source | rows | columns |
| --- | --- | --- | --- |
| `payments.csv` | data/payments.csv | 111 | payment_ref, invoice_no, payer, paid_date, amount, fee, method |
| `sales_ledger.csv` | data/sales_ledger.csv | 119 | invoice_no, customer, issue_date, due_date, amount |
| `bank_statement.csv` | data/bank_statement.csv | 113 | date, description, reference, amount |

`payments.csv` is the fact table: one row per payment received, joined to the sales ledger and the bank statement on `invoice_no`.
