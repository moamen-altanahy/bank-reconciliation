#!/usr/bin/env python3
"""Copy this app's own data files into data/star/*.csv for the dashboard.

The reconciliation tool reads three CSVs that scripts/build_sample.py writes: the sales ledger, the
payments received, and the bank statement. This script copies them under the star folder with a
README recording the row counts, so the dashboard reads the same rows the tool reconciles. No row is
invented here: if a file is empty the copy has its header and the README says zero.
"""
import csv, json, os, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "data", "star")
FILES = {"payments": "payments.csv", "sales_ledger": "sales_ledger.csv", "bank_statement": "bank_statement.csv"}


def main():
    os.makedirs(OUT, exist_ok=True)
    manifest, notes = {}, []
    for name, filename in FILES.items():
        src = os.path.join(SRC, filename)
        if not os.path.exists(src):
            raise SystemExit("missing %s" % src)
        with open(src, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
            cols = list(rows[0].keys()) if rows else []
        with open(os.path.join(OUT, name + ".csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            for r in rows:
                w.writerow([r[c] for c in cols])
        manifest[name] = {"source": "data/" + filename, "rows": len(rows), "columns": cols}
        notes.append("| `%s.csv` | data/%s | %d | %s |" % (name, filename, len(rows), ", ".join(cols)))
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    with open(os.path.join(OUT, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# Star export\n\n")
        fh.write("Copied by `scripts/export_star.py` from the app's own data files, the three CSVs the "
                 "reconciliation engine reads. No row is typed by hand.\n\n")
        fh.write("| file | source | rows | columns |\n| --- | --- | --- | --- |\n")
        fh.write("\n".join(notes) + "\n\n")
        fh.write("`payments.csv` is the fact table: one row per payment received, joined to the sales "
                 "ledger and the bank statement on `invoice_no`.\n")
    print("wrote %d files to data/star" % (len(manifest) + 2))
    for k, v in manifest.items():
        print("  %-14s %5d rows" % (k, v["rows"]))


if __name__ == "__main__":
    main()
