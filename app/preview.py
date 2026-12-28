"""A preview run that never touches the shared database.

A visitor presses Run reconciliation and sees the seeded sample reconciled, but
nothing is written to the production database. The preview keeps its own
throwaway SQLite file in the instance's temp directory, seeded once, so the
read endpoints and the decision buttons work exactly as they do on a real run.
"""
from __future__ import annotations

import os
import tempfile
import threading

from . import service
from .db import Database
from .sample import build_dataset

PREVIEW_RUN_ID = "sample-preview"
LABEL = "Q3 2026 sample ledger (synthetic) - preview"

_lock = threading.Lock()
_db: Database | None = None


def _new_db() -> Database:
    path = os.path.join(tempfile.gettempdir(), "mizan-preview.db")
    db = Database(f"sqlite:///{path}")
    db.init_schema()
    return db


def _seed(db: Database) -> None:
    dataset = build_dataset()
    service.create_run(db, dataset.invoices, dataset.payments, dataset.bank,
                       label=LABEL, source="sample", statement_end=dataset.statement_end,
                       run_id=PREVIEW_RUN_ID)


def preview_db() -> Database:
    """The preview database, seeded on first use."""
    global _db
    with _lock:
        if _db is None:
            _db = _new_db()
            _seed(_db)
        return _db


def reset_preview() -> Database:
    """Start a fresh preview: the sample is deterministic, so this costs milliseconds."""
    global _db
    with _lock:
        _db = _new_db()
        _seed(_db)
        return _db


def reset_for_tests() -> None:
    global _db
    with _lock:
        _db = None
