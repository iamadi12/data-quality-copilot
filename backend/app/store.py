"""One DuckDB file holds everything: raw tables, clean tables and app state."""
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

import duckdb

QUERY_TIMEOUT_S = 10


def ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def lit(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


class Store:
    def __init__(self, path: str | None = None):
        path = path or os.getenv("DB_PATH", "data/copilot.duckdb")
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(path)
        # SQL written by a model runs on this connection, so it must never
        # reach the file system or network, or switch that protection off.
        self.con.execute("SET enable_external_access = false")
        self.con.execute("SET lock_configuration = true")
        self.lock = threading.RLock()
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS datasets (
                 id VARCHAR PRIMARY KEY, name VARCHAR, content_hash VARCHAR,
                 profile VARCHAR, rules VARCHAR, created_at TIMESTAMP DEFAULT current_timestamp)"""
        )
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS runs (
                 id VARCHAR PRIMARY KEY, dataset_id VARCHAR, summary VARCHAR,
                 created_at TIMESTAMP DEFAULT current_timestamp)"""
        )

    def rows(self, sql: str, params=None, limit: int | None = None) -> list[dict]:
        with self.lock:
            timer = threading.Timer(QUERY_TIMEOUT_S, self.con.interrupt)
            timer.start()
            try:
                cur = self.con.execute(sql, params or [])
                cols = [d[0] for d in cur.description]
                data = cur.fetchmany(limit) if limit else cur.fetchall()
                return [dict(zip(cols, r)) for r in data]
            finally:
                timer.cancel()

    def one(self, sql: str, params=None) -> dict | None:
        found = self.rows(sql, params)
        return found[0] if found else None

    @contextmanager
    def transaction(self):
        """All tables from a run appear together, or none of them do."""
        with self.lock:
            self.con.execute("BEGIN")
            try:
                yield self.con
                self.con.execute("COMMIT")
            except Exception:
                self.con.execute("ROLLBACK")
                raise

    def dataset(self, dataset_id: str) -> dict | None:
        row = self.one("SELECT * FROM datasets WHERE id = ?", [dataset_id])
        if row:
            row["profile"] = json.loads(row["profile"])
            row["rules"] = json.loads(row["rules"])
        return row

    def save_rules(self, dataset_id: str, rules: list[dict]) -> None:
        with self.lock:
            self.con.execute(
                "UPDATE datasets SET rules = ? WHERE id = ?", [json.dumps(rules), dataset_id]
            )
