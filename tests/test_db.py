from app.db import Database
from app import service


def test_schema_creates_every_table(db):
    rows = db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    names = {row["name"] for row in rows}
    assert {"runs", "bank_txns", "invoices", "payments", "matches", "discrepancies"} <= names


def test_records_are_scoped_by_run(db, dataset):
    service.create_run(db, dataset.invoices, dataset.payments, dataset.bank,
                       label="one", source="sample", run_id="run-a",
                       statement_end=dataset.statement_end)
    service.create_run(db, dataset.invoices, dataset.payments, dataset.bank,
                       label="two", source="sample", run_id="run-b",
                       statement_end=dataset.statement_end)
    assert db.query_one("SELECT COUNT(*) AS n FROM bank_txns WHERE run_id = ?", ("run-a",))["n"] == 113
    assert db.query_one("SELECT COUNT(*) AS n FROM bank_txns WHERE run_id = ?", ("run-b",))["n"] == 113
    assert len(service.list_runs(db)) == 2


def test_rerunning_the_same_id_replaces_the_run(db, dataset):
    for _ in range(2):
        service.create_run(db, dataset.invoices, dataset.payments, dataset.bank,
                           label="same", source="sample", run_id="run-fixed",
                           statement_end=dataset.statement_end)
    assert len(service.list_runs(db)) == 1
    assert db.query_one("SELECT COUNT(*) AS n FROM discrepancies WHERE run_id = ?",
                        ("run-fixed",))["n"] == 18


def test_resolution_is_persisted(db, sample_run):
    disc = service.list_discrepancies(db, sample_run, limit=1)["items"][0]
    service.resolve_discrepancy(db, sample_run, disc["id"], "accepted", "timing, known")
    reloaded = service.get_discrepancy(db, sample_run, disc["id"])
    assert reloaded["status"] == "accepted"
    assert reloaded["resolution_note"] == "timing, known"
    assert reloaded["resolved_at"]


def test_reset_db_switches_database(tmp_path):
    first = Database(f"sqlite:///{tmp_path}/one.db")
    first.init_schema()
    first.execute("INSERT INTO runs (id, created_at, source, label, summary_json) VALUES (?,?,?,?,?)",
                  ("r1", "now", "sample", "x", "{}"))
    second = Database(f"sqlite:///{tmp_path}/two.db")
    second.init_schema()
    assert second.query("SELECT id FROM runs") == []
    assert first.query("SELECT id FROM runs")[0]["id"] == "r1"
