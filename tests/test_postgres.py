"""The same reconciliation on real PostgreSQL, when a database is available.

CI runs this against a postgres:16 service container, so the Postgres path is
tested on every push instead of only in production.
"""
import os
import uuid

import pytest

from app import service
from app.db import Database
from app.sample import build_dataset

URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith(("postgres://", "postgresql://")),
    reason="needs a Postgres DATABASE_URL",
)


@pytest.fixture(scope="module")
def pg():
    database = Database(URL)
    database.init_schema()
    return database


def test_full_run_on_postgres(pg):
    dataset = build_dataset()
    run_id = f"run-ci-{uuid.uuid4().hex[:8]}"
    try:
        service.create_run(pg, dataset.invoices, dataset.payments, dataset.bank,
                           label="postgres run", source="sample", run_id=run_id,
                           statement_end=dataset.statement_end)
        summary = service.get_run(pg, run_id)
        assert summary["counts"]["bank_lines"] == 113
        assert summary["counts"]["discrepancies"] == 18
        assert summary["amounts_cents"]["unaccounted_bank"] == 0

        listing = service.list_discrepancies(pg, run_id, severity="high", limit=50)
        assert listing["total"] >= 1
        detail = service.get_discrepancy(pg, run_id, listing["items"][0]["id"])
        assert detail["reason"] and detail["action"]

        updated = service.resolve_discrepancy(pg, run_id, listing["items"][0]["id"],
                                              "resolved", "checked in CI")
        assert updated["status"] == "resolved"
        assert service.export_csv(pg, run_id).startswith("severity,type,title")
    finally:
        for table in ("discrepancies", "matches", "bank_txns", "invoices", "payments"):
            pg.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))
        pg.execute("DELETE FROM runs WHERE id = ?", (run_id,))


def test_postgres_schema_is_idempotent(pg):
    pg.init_schema()
    pg.init_schema()
    rows = pg.query("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    names = {row["table_name"] for row in rows}
    assert {"runs", "bank_txns", "invoices", "payments", "matches", "discrepancies"} <= names
