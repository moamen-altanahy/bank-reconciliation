"""Collect the numbers CI publishes: tests, coverage, a real reconciliation run.

The portfolio card and the in-app badge read metrics.json, so no figure on
either is typed by hand.
"""
from __future__ import annotations

import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.engine import reconcile  # noqa: E402
from app.sample import build_dataset  # noqa: E402


def read_junit(path: Path) -> dict:
    """Count outcomes from the test cases themselves.

    The suite attributes are not trustworthy on their own: a suite can report
    `errors` that pytest never counted as failures, and adding those to the
    failed total makes a clean run look broken. Each <testcase> carries its own
    outcome, so that is what gets counted, and errors stay a separate number.
    """
    if not path.exists():
        return {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0,
                "duration_seconds": 0.0}
    tree = ET.parse(path)
    total = passed = failed = skipped = errors = 0
    duration = 0.0
    for case in tree.iter("testcase"):
        total += 1
        duration += float(case.get("time", 0) or 0)
        if case.find("failure") is not None:
            failed += 1
        elif case.find("error") is not None:
            errors += 1
        elif case.find("skipped") is not None:
            skipped += 1
        else:
            passed += 1
    return {"total": total, "passed": passed, "failed": failed, "skipped": skipped,
            "errors": errors, "duration_seconds": round(duration, 2)}


def read_coverage(path: Path) -> dict:
    if not path.exists():
        return {"percent": 0.0, "lines": 0, "covered": 0}
    data = json.loads(path.read_text())
    totals = data.get("totals", {})
    return {"percent": round(float(totals.get("percent_covered", 0)), 1),
            "lines": int(totals.get("num_statements", 0)),
            "covered": int(totals.get("covered_lines", 0))}


def measure_reconciliation() -> dict:
    dataset = build_dataset()
    started = time.perf_counter()
    result = reconcile(dataset.invoices, dataset.payments, dataset.bank, dataset.statement_end)
    seconds = time.perf_counter() - started
    return {
        "seconds": round(seconds, 3),
        "bank_lines": result.summary["counts"]["bank_lines"],
        "invoices": result.summary["counts"]["invoices"],
        "payments": result.summary["counts"]["payments"],
        "matches": result.summary["counts"]["matches"],
        "three_way_matches": result.summary["counts"]["three_way_matches"],
        "match_rate_pct": result.summary["match_rate_pct"],
        "discrepancies": result.summary["counts"]["discrepancies"],
        "open_discrepancy_cents": result.summary["amounts_cents"]["open_discrepancy"],
        "unaccounted_cents": result.summary["amounts_cents"]["unaccounted_bank"],
        "by_type": result.summary["by_type"],
    }


def measure_performance(rows: int = 20_000) -> dict:
    from datetime import date, timedelta

    from app.models import BankTxn, Invoice, Payment

    start = date(2026, 1, 1)
    invoices, payments, bank = [], [], []
    for n in range(rows):
        issued = start + timedelta(days=n % 300)
        customer = f"Customer {n % 500}"
        amount = 1000 + (n % 900)
        invoices.append(Invoice(id=f"i{n}", invoice_no=f"INV-{n}", customer=customer,
                                issue_date=issued, due_date=issued + timedelta(days=30),
                                amount_cents=amount))
        payments.append(Payment(id=f"p{n}", payment_ref=f"PMT-{n}", invoice_no=f"INV-{n}",
                                payer=customer, paid_date=issued + timedelta(days=2),
                                amount_cents=amount))
        bank.append(BankTxn(id=f"b{n}", txn_date=issued + timedelta(days=3),
                            description=f"TRANSFER FROM {customer.upper()}",
                            reference=f"INV-{n}", amount_cents=amount))
    started = time.perf_counter()
    result = reconcile(invoices, payments, bank)
    seconds = time.perf_counter() - started
    return {"rows_processed": rows * 3, "statement_lines": rows, "seconds": round(seconds, 3),
            "match_rate_pct": result.summary["match_rate_pct"]}


def measure_api_latency(count: int = 40) -> dict:
    """p95 of the discrepancies endpoint, measured in process (no network)."""
    import os
    import tempfile

    os.environ.pop("DATABASE_URL", None)
    os.environ["SQLITE_PATH"] = tempfile.mktemp(suffix=".db")
    import app.db as db_module
    from fastapi.testclient import TestClient

    db_module.reset_db(os.environ["SQLITE_PATH"] and f"sqlite:///{os.environ['SQLITE_PATH']}")
    import app.main as main_module

    main_module._bootstrapped = False
    client = TestClient(main_module.app)
    client.get("/api/runs")  # warm the sample run and the connection
    samples, errors = [], 0
    for _ in range(count):
        started = time.perf_counter()
        response = client.get("/api/runs/run-sample-2026-q3/discrepancies?limit=50")
        samples.append((time.perf_counter() - started) * 1000)
        if response.status_code != 200:
            errors += 1
    samples.sort()
    p95 = samples[max(0, int(len(samples) * 0.95) - 1)]
    return {"p95Ms": round(p95, 2), "requests": count, "errors": errors,
            "scope": "in-process API calls, no network"}


def main() -> None:
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    repository = os.environ.get("GITHUB_REPOSITORY", "moamen-altanahy/bank-reconciliation")
    metrics = {
        "available": True,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "ci": {
            "provider": "github-actions",
            "run_id": run_id,
            "run_number": os.environ.get("GITHUB_RUN_NUMBER", "0"),
            "commit": os.environ.get("GITHUB_SHA", "local"),
            "ref": os.environ.get("GITHUB_REF_NAME", "main"),
            "workflow": os.environ.get("GITHUB_WORKFLOW", "CI"),
            "url": f"https://github.com/{repository}/actions/runs/{run_id}",
        },
        "tests": read_junit(ROOT / "report.xml"),
        "coverage": read_coverage(ROOT / "coverage.json"),
        "reconciliation": measure_reconciliation(),
        "performance": measure_performance(),
        "load": measure_api_latency(),
        "runtime": {"python": sys.version.split()[0]},
    }
    (ROOT / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")

    # The portfolio site reads a status file in its own shape, from a URL that
    # allows cross-origin reads. Keep both files coming from the same run.
    status = {
        "app": "bank-reconciliation",
        "available": True,
        "generatedAt": metrics["generated_at"],
        "commit": metrics["ci"]["commit"],
        "runId": metrics["ci"]["run_id"],
        "runUrl": metrics["ci"]["url"],
        "liveUrl": "https://mizan-recon.vercel.app",
        "tests": {
            "total": metrics["tests"]["total"],
            "passed": metrics["tests"]["passed"],
            "failed": metrics["tests"]["failed"],
            "skipped": metrics["tests"]["skipped"],
            "errors": metrics["tests"].get("errors", 0),
        },
        "coverage": {"lines": metrics["coverage"]["percent"]},
        "load": metrics["load"],
        "reconciliation": metrics["reconciliation"],
        "performance": metrics["performance"],
    }
    (ROOT / "status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: metrics[k] for k in ("tests", "coverage", "performance")}, indent=2))


if __name__ == "__main__":
    main()
