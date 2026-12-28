import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SQLITE_PATH", "/tmp/mizan-test.db")


@pytest.fixture(scope="session")
def dataset():
    from app.sample import build_dataset

    return build_dataset()


@pytest.fixture(scope="session")
def result(dataset):
    from app.engine import reconcile

    return reconcile(dataset.invoices, dataset.payments, dataset.bank, dataset.statement_end)


@pytest.fixture()
def db(tmp_path):
    from app.db import Database

    database = Database(f"sqlite:///{tmp_path}/test.db")
    database.init_schema()
    return database


@pytest.fixture()
def sample_run(db, dataset):
    from app import service

    return service.create_run(
        db, dataset.invoices, dataset.payments, dataset.bank,
        label="test run", source="sample", statement_end=dataset.statement_end,
        run_id="run-test-1",
    )


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "api.db"))
    import app.db as db_module
    import app.main as main_module

    db_module.reset_db(f"sqlite:///{tmp_path}/api.db")
    main_module._bootstrapped = False
    return TestClient(main_module.app)
