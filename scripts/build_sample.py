"""Write the synthetic sample CSVs and their documentation.

Run from the repository root:  python scripts/build_sample.py
The output is deterministic, so re-running it is a no-op in git.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.sample import build_dataset, to_csv_rows  # noqa: E402

DATA = ROOT / "data"

HEADER = """# Seeded discrepancies in the synthetic sample

The sample quarter is invented, and the problems in it were planted on purpose
so the tool can be tested against a known answer. `data/seed_manifest.json` is
the machine-readable version; the test suite asserts that the engine finds each
of these and nothing else.

"""


def main() -> None:
    dataset = build_dataset()
    DATA.mkdir(exist_ok=True)
    for name, rows in to_csv_rows(dataset).items():
        with (DATA / name).open("w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerows(rows)

    manifest = {
        "seed": 20261228,
        "statement_start": min(b.txn_date for b in dataset.bank).isoformat(),
        "statement_end": dataset.statement_end.isoformat(),
        "counts": {"invoices": len(dataset.invoices), "payments": len(dataset.payments),
                   "bank_lines": len(dataset.bank)},
        "entries": dataset.manifest,
    }
    (DATA / "seed_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    lines = [HEADER, "| Code | Discrepancy | Anchor | Amount (EGP) | How it was planted |",
             "| --- | --- | --- | --- | --- |"]
    for entry in dataset.manifest:
        lines.append(
            f"| {entry['code']} | {entry['type']} | `{entry['anchor']}` | "
            f"{entry['amount_cents'] / 100:,.2f} | {entry['note']} |")
    lines.append("")
    lines.append("On top of these, four invoices are left unpaid and past due, which the engine "
                 "reports as `missing_payment`. Three invoices are issued too late to be due at "
                 "the statement date and must **not** be reported.")
    lines.append("")
    (DATA / "SEEDED_DISCREPANCIES.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {len(dataset.manifest)} seeded discrepancies, "
          f"{len(dataset.invoices)} invoices, {len(dataset.payments)} payments, "
          f"{len(dataset.bank)} bank lines")


if __name__ == "__main__":
    main()
