# API reference

Base URL: the deployed app. All responses are JSON unless noted. Errors use one
envelope:

```json
{ "error": { "code": "invalid_file", "message": "1 problem(s) in the bank statement.",
             "details": [{ "row": "2", "field": "date", "message": "'31-31-2026' is not a date." }],
             "request_id": "req-1a2b3c4d5e6f" } }
```

Every response carries `x-request-id` and `x-response-time-ms`.

## Health and metrics

`GET /api/health` → `{"status": "ok", "time": "2026-12-28"}`

`GET /api/metrics` → the numbers published by CI: test count, coverage, the
sample reconciliation, and a 60,000-record performance run.

## Runs

`GET /api/runs?limit=20` → recent runs with their counts and match rate.

`POST /api/runs` → re-run the bundled sample into the shared database. Returns the new run. Needs the write key when one is configured.

`POST /api/runs/preview` → reconcile the bundled sample in a throwaway database and
return it as run id `sample-preview`. Nothing is written to the shared database, so
this is the one write-shaped call the public copy leaves open: it is what the demo's
Run reconciliation button uses. Decisions recorded on a preview last only as long as
that preview, and every read endpoint serves `sample-preview` like any other run.

`POST /api/runs/upload` (multipart) → `bank`, `ledger`, `payments` files plus an
optional `label`. Returns the new run, or 422 with row-level errors.

```bash
curl -F bank=@bank_statement.csv -F ledger=@sales_ledger.csv \
     -F payments=@payments.csv -F label="October 2026" \
     https://<app>/api/runs/upload
```

`GET /api/runs/{run_id}` → summary:

```json
{
  "counts": {"bank_lines": 113, "invoices": 119, "payments": 111, "matches": 114,
             "three_way_matches": 108, "matched_bank_lines": 110,
             "unmatched_bank_lines": 0, "discrepancies": 18},
  "amounts_cents": {"bank_total": 129646157, "collected": 127917761,
                    "open_discrepancy": 4095200, "unaccounted_bank": 0},
  "match_rate_pct": 97.3,
  "by_type": [{"type": "missing_payment", "severity": "medium", "count": 4, "amount_cents": 1212600}],
  "by_severity": {"high": 4, "medium": 8, "low": 4, "info": 2},
  "status_counts": {"open": 18}
}
```

## Discrepancies

`GET /api/runs/{run_id}/discrepancies?type=&severity=&status=&q=&limit=50&offset=0`

`GET /api/runs/{run_id}/discrepancies/{disc_id}` → one finding plus:

- `reason` — why it happened, in plain English
- `action` — what to do about it
- `bank_*`, `invoice_*`, `payment_*` — the three source records
- `related` — other records involved (the first payment in a duplicate, the legs of a payout)
- `matches` — the match evidence and confidence

`POST /api/runs/{run_id}/discrepancies/{disc_id}/resolve`

```json
{ "status": "resolved", "note": "posted the 75.00 fee to bank charges" }
```

`status` is one of `open`, `resolved`, `accepted`. Returns the updated finding.

## Evidence

`GET /api/runs/{run_id}/matches?limit=100` → matched pairs with type and confidence.

`GET /api/runs/{run_id}/sources/{bank|invoices|payments}?limit=100` → raw rows.

`GET /api/runs/{run_id}/export.csv` → the discrepancy register as CSV:
severity, type, title, amount, status, invoice, payment, bank date, reason,
recommended action, resolution note.

## Write protection

Set `RECON_WRITE_KEY` in the environment and every write (`POST`) other than
`/api/runs/preview` requires a
matching `X-API-Key` header. Unset (the default for the public demo), writes are
open and rate limited to 60 per hour per IP; reads are limited to 300 per minute.

## Rate limits

Per client IP, in memory per instance: 300 reads/minute, 60 writes/hour. A
limited request returns 429 with `Retry-After`.
