"""Split the raw table into clean rows and held rows, in one transaction."""
import json
import uuid

from .rules import Rule, column_types, fails_sql
from .store import Store, ident, lit

MAP_CELLS = 3000


def run(store: Store, dataset_id: str, profile: dict, rules: list[Rule]) -> dict:
    types = column_types(profile)
    checks = ", ".join(
        f"CASE WHEN {fails_sql(r, types[r.column])} THEN {lit(r.key)} END" for r in rules
    )
    failed = f"list_filter([{checks}], lambda x: x IS NOT NULL)" if rules else "CAST([] AS VARCHAR[])"
    typed = ", ".join(
        ident(c) if t == "VARCHAR" else f"TRY_CAST({ident(c)} AS {t}) AS {ident(c)}"
        for c, t in types.items()
    )
    raw, clean, held = (f"{p}_{dataset_id}" for p in ("bronze", "silver", "held"))
    with store.transaction() as con:
        con.execute(
            f"CREATE OR REPLACE TEMP TABLE checked AS SELECT *, {failed} AS _failed FROM {raw}"
        )
        con.execute(f"CREATE OR REPLACE TABLE {clean} AS SELECT {typed} FROM checked WHERE len(_failed) = 0")
        con.execute(f"CREATE OR REPLACE TABLE {held} AS SELECT * FROM checked WHERE len(_failed) > 0")
        counts = {
            k: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for k, t in (("loaded", raw), ("clean", clean), ("held", held))
        }
        if counts["loaded"] != counts["clean"] + counts["held"]:
            raise RuntimeError("Row counts do not reconcile, so nothing was published.")
        by_rule = con.execute(
            f"SELECT unnest(_failed) AS rule, count(*) AS n FROM {held} GROUP BY 1 ORDER BY n DESC, rule"
        ).fetchall()
        # A small map for the screen: which cells of the row grid contain held rows.
        cells = min(counts["loaded"], MAP_CELLS)
        grid = con.execute(
            f"""SELECT CAST(floor((_row - 1) * {cells} / {counts["loaded"]}) AS INTEGER) AS cell,
                  list_distinct(flatten(list(_failed))) AS rules
                FROM {held} GROUP BY 1 ORDER BY 1"""
        ).fetchall()
        summary = {
            "id": uuid.uuid4().hex[:12],
            **counts,
            "by_rule": [{"rule": r, "rows": n} for r, n in by_rule],
            "map": {"cells": cells, "held": [[c, sorted(r)] for c, r in grid]},
        }
        con.execute(
            "INSERT INTO runs (id, dataset_id, summary) VALUES (?, ?, ?)",
            [summary["id"], dataset_id, json.dumps(summary)],
        )
    return summary


def last_run(store: Store, dataset_id: str) -> dict | None:
    row = store.one(
        "SELECT summary FROM runs WHERE dataset_id = ? ORDER BY created_at DESC LIMIT 1", [dataset_id]
    )
    return json.loads(row["summary"]) if row else None
