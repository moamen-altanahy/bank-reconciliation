# Architecture

## Shape of the thing

```
CSV upload ──► ingest.parse_* ──► records (Invoice / Payment / BankTxn)
                                        │
                                        ▼
                                 engine.reconcile()
                                        │
                    ┌───────────────────┴────────────────────┐
                    ▼                                        ▼
              matches (audit trail)                  findings (17 types)
                    │                                        │
                    └──────────────► service.create_run ─────┘
                                             │
                                             ▼
                                  Postgres / SQLite tables
                                             │
                            ┌────────────────┴────────────────┐
                            ▼                                 ▼
                     /api/... JSON                      HTML pages
```

The engine has no I/O. That is what makes it testable: the golden test builds the
sample, runs the engine, and compares the findings to the manifest of planted
problems.

## Matching pipeline

Order matters, because each phase consumes the records it explains.

1. **Duplicate detection on the statement.** Identical date, amount and
   description is flagged before anything else can claim the line.
2. **Payment-by-payment matching.** For each payment: find its invoice by
   normalised reference, find the best bank credit (reference hit first, then
   nearest value date). Classify the three-way difference:
   exact, fee, rounding, over/underpayment, timing.
3. **Payments with no deposit** are *deferred*, not failed: the deposit may be a
   batched payout that has not been examined yet.
4. **Reference-less receipts** are matched on equal amount plus payer-name
   similarity (Jaccard over meaningful words, floor 0.5).
5. **Batched deposits**: one credit equal to the sum of 2–3 deferred payments
   within three days.
6. **Multi-invoice receipts**: one credit equal to the sum of 2–3 invoices for
   one customer.
7. **Deferred payments** that no payout explained become deposits in transit.
8. **Whatever is left on the statement** becomes an unidentified receipt, an
   unrecorded bank charge, or an unidentified debit.
9. **Duplicate payments** are detected across fully matched payments on the same
   invoice and amount.
10. **Overdue invoices** (due before the statement date, no payment) are reported
    with days past due; invoices not yet due are correctly silent.

Every phase marks records as used, so a record is never explained twice, and the
summary can assert that no bank line was left unaccounted.

## Data model

| Table | Grain | Notes |
| --- | --- | --- |
| `runs` | one reconciliation | summary JSON, period, source |
| `bank_txns` | one statement line | signed amount: credits positive |
| `invoices` | one receivable | `invoice_no` normalised at match time, kept raw here |
| `payments` | one collection | optional `fee_cents` |
| `matches` | one allocation | type, confidence, note; a split deposit makes several |
| `discrepancies` | one finding | type, severity, amount, reason, action, status, resolution |

Primary keys are `(run_id, id)`, so the same source row can appear in several
runs without collision, and a re-run with the same id replaces the previous one.

## Money and dates

- All amounts are integer cents (`BIGINT`). Parsing uses `Decimal`, never `float`.
- Dates are ISO strings in the database and `datetime.date` in the engine.
- A run's statement period is `min(txn_date)` to `max(txn_date)` for uploads; the
  sample passes its own period end so the demo has a fixed month-end.

## Failure behaviour

- Ingestion collects row-level errors and returns them as a 422 with row numbers
  and field names; nothing is written when a file is rejected.
- A missing run or finding is a 404 with the standard error envelope.
- Unexpected exceptions become a 500 with a request id and no stack trace.
- The sample run is created lazily and idempotently, so a cold serverless start
  cannot produce two demo runs.

## Performance

The candidate lookup is indexed by amount (`bank_by_amount`), so matching is
O(payments × small candidate set) rather than O(payments × bank lines). 20,000
statement lines with 20,000 invoices and payments reconcile in about 0.5 s; the
combination search for split deposits is capped at 80 candidate legs per deposit
to bound the worst case.

## Deployment

- Vercel Hobby, one Python function (`api/index.py`) serving API + pages.
- Neon Postgres free tier; `DATABASE_URL` set in the Vercel project.
- `CREATE TABLE IF NOT EXISTS` runs on first use, so there is no separate
  migration step for this size of project.
- GitHub Actions runs the suite on SQLite and on a `postgres:16` service, then
  commits `metrics.json` to `main`, which the app serves at `/api/metrics`.
