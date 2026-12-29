"""Tiny portable data layer.

Production runs on Postgres (Neon); local runs and most tests use SQLite. Both
use the same schema and the same SQL, with '?' placeholders rewritten for
psycopg2, so the queries the tests exercise are the queries production runs.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    label TEXT NOT NULL,
    statement_start TEXT,
    statement_end TEXT,
    summary_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_txns (
    run_id TEXT NOT NULL,
    id TEXT NOT NULL,
    txn_date TEXT NOT NULL,
    description TEXT NOT NULL,
    reference TEXT NOT NULL,
    amount_cents BIGINT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS invoices (
    run_id TEXT NOT NULL,
    id TEXT NOT NULL,
    invoice_no TEXT NOT NULL,
    customer TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    amount_cents BIGINT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS payments (
    run_id TEXT NOT NULL,
    id TEXT NOT NULL,
    payment_ref TEXT NOT NULL,
    invoice_no TEXT,
    payer TEXT NOT NULL,
    paid_date TEXT NOT NULL,
    amount_cents BIGINT NOT NULL,
    fee_cents BIGINT NOT NULL DEFAULT 0,
    method TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS matches (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    bank_txn_id TEXT,
    payment_id TEXT,
    invoice_id TEXT,
    amount_cents BIGINT NOT NULL,
    match_type TEXT NOT NULL,
    confidence REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS discrepancies (
    run_id TEXT NOT NULL,
    id TEXT NOT NULL,
    type TEXT NOT NULL,
    severity TEXT NOT NULL,
    amount_cents BIGINT NOT NULL,
    title TEXT NOT NULL,
    reason TEXT NOT NULL,
    action TEXT NOT NULL,
    bank_txn_id TEXT,
    payment_id TEXT,
    invoice_id TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open',
    resolution_note TEXT,
    resolved_at TEXT,
    PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS idx_bank_run ON bank_txns (run_id);
CREATE INDEX IF NOT EXISTS idx_invoices_run ON invoices (run_id);
CREATE INDEX IF NOT EXISTS idx_payments_run ON payments (run_id);
CREATE INDEX IF NOT EXISTS idx_matches_run ON matches (run_id);
CREATE INDEX IF NOT EXISTS idx_disc_run ON discrepancies (run_id);
CREATE INDEX IF NOT EXISTS idx_disc_type ON discrepancies (run_id, type);
"""


class Database:
    """One connection per unit of work, on either engine."""

    def __init__(self, url: str | None = None) -> None:
        self.url = url or os.environ.get("DATABASE_URL", "").strip()
        if not self.url:
            path = os.environ.get("SQLITE_PATH", "/tmp/mizan.db")
            self.url = f"sqlite:///{path}"
        self.kind = "postgres" if self.url.startswith(("postgres://", "postgresql://")) else "sqlite"

    # -- connections ---------------------------------------------------
    @staticmethod
    def schema() -> str:
        """Optional schema, so a second environment can share a cluster safely."""
        name = os.environ.get("RECON_SCHEMA", "").strip()
        return name if re.fullmatch(r"[a-z_][a-z0-9_]{0,40}", name or "") else ""

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.kind == "postgres":
            import psycopg2

            conn = psycopg2.connect(self.url, connect_timeout=10)
            schema = self.schema()
            if schema:
                with conn.cursor() as cur:
                    cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
                    cur.execute(f'SET search_path TO "{schema}"')
                conn.commit()
        else:
            path = self.url.replace("sqlite:///", "", 1)
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path, timeout=15)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _sql(query: str, kind: str) -> str:
        return query.replace("?", "%s") if kind == "postgres" else query

    # -- helpers -------------------------------------------------------
    def execute(self, query: str, params: Sequence[Any] = ()) -> None:
        with self.connect() as conn:
            cur = conn.cursor()
            cur.execute(self._sql(query, self.kind), tuple(params))
            cur.close()

    def executemany(self, query: str, rows: Iterable[Sequence[Any]]) -> None:
        with self.connect() as conn:
            cur = conn.cursor()
            cur.executemany(self._sql(query, self.kind), [tuple(r) for r in rows])
            cur.close()

    def query(self, query: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self.connect() as conn:
            cur = conn.cursor()
            cur.execute(self._sql(query, self.kind), tuple(params))
            columns = [c[0] for c in cur.description]
            rows = [dict(zip(columns, row)) for row in cur.fetchall()]
            cur.close()
            return rows

    def query_one(self, query: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(query, params)
        return rows[0] if rows else None

    def init_schema(self) -> None:
        with self.connect() as conn:
            cur = conn.cursor()
            for statement in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
                cur.execute(statement)
            cur.close()


_db: Database | None = None


def get_db() -> Database:
    global _db
    if _db is None:
        _db = Database()
        _db.init_schema()
    return _db


def reset_db(url: str | None = None) -> Database:
    """Test hook: point the process at a fresh database."""
    global _db
    _db = Database(url)
    _db.init_schema()
    return _db
