# Seeded discrepancies in the synthetic sample

The sample quarter is invented, and the problems in it were planted on purpose
so the tool can be tested against a known answer. `data/seed_manifest.json` is
the machine-readable version; the test suite asserts that the engine finds each
of these and nothing else.


| Code | Discrepancy | Anchor | Amount (EGP) | How it was planted |
| --- | --- | --- | --- | --- |
| FEE | bank_fee | `INV-1001` | 75.00 | card fee deducted before deposit |
| DUP-BANK | duplicate_bank_entry | `INV-1004` | 3,514.00 | statement line repeated |
| RND | rounding | `INV-1008` | 0.04 | 4 cents lost to rounding |
| DUP-PAY | duplicate_payment | `INV-1015` | 3,795.00 | same invoice collected twice |
| MISSING-BANK | payment_not_on_statement | `INV-1022` | 784.00 | collection recorded, no deposit on the statement |
| OVER | overpayment | `INV-1029` | 1,500.00 | 1,500.00 over the invoice |
| UNDER | underpayment | `INV-1036` | 2,000.00 | 2,000.00 short |
| TIMING | timing_difference | `INV-1043` | 2,787.00 | deposited 12 days after collection |
| NO-INVOICE | invoice_not_found | `INV-9901` | 2,878.00 | paid against an invoice the ledger does not have |
| BATCH | batched_deposit | `PAYOUT-88213` | 4,859.00 | one payout covers three collections |
| MULTI | multi_invoice_receipt | `BATCH-4417` | 5,000.00 | one transfer settles two invoices |
| NO-REF | reference_missing | `INV-1064` | 2,304.00 | right amount and payer, no reference |
| UNKNOWN-IN | unidentified_receipt | `CASH DEPOSIT BRANCH 012` | 7,350.00 | receipt nobody can explain |
| CHARGE | unrecorded_bank_charge | `MONTHLY ACCOUNT FEE` | 25.00 | account fee not in the ledger |

On top of these, four invoices are left unpaid and past due, which the engine reports as `missing_payment`. Three invoices are issued too late to be due at the statement date and must **not** be reported.
