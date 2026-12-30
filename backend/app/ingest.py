"""Load a CSV untouched (every column as text), then profile it."""
import hashlib
import io
import json
import re

import pandas as pd

from .store import Store, ident

MAX_ROWS = 200_000
MAX_COLUMNS = 60


class BadFile(ValueError):
    pass


def clean_name(raw: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", str(raw).strip().lower()).strip("_") or "column"
    if base[0].isdigit():
        base = "c_" + base
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name)
    return name


def load_csv(store: Store, filename: str, content: bytes) -> str:
    """Return the dataset id. The same file loaded twice gives the same id."""
    digest = hashlib.sha256(content).hexdigest()
    dataset_id = digest[:12]
    if store.dataset(dataset_id):
        return dataset_id
    try:
        frame = pd.read_csv(
            io.BytesIO(content), dtype=str, keep_default_na=False, na_values=["", "NULL", "null"]
        )
    except Exception as exc:
        raise BadFile(f"This file could not be read as CSV: {exc}") from exc
    if frame.empty:
        raise BadFile("This file has a header but no rows.")
    if len(frame) > MAX_ROWS or len(frame.columns) > MAX_COLUMNS:
        raise BadFile(f"The limit is {MAX_ROWS:,} rows and {MAX_COLUMNS} columns.")
    taken: set[str] = set()
    frame.columns = [clean_name(c, taken) for c in frame.columns]
    frame = frame.astype(object).where(frame.notna(), None)
    frame.insert(0, "_row", range(1, len(frame) + 1))

    casts = ", ".join(f"CAST({ident(c)} AS VARCHAR) AS {ident(c)}" for c in frame.columns[1:])
    with store.transaction() as con:
        con.register("incoming", frame)
        con.execute(f"CREATE TABLE bronze_{dataset_id} AS SELECT _row, {casts} FROM incoming")
        con.unregister("incoming")
        profile = build_profile(store, dataset_id, list(frame.columns[1:]))
        con.execute(
            "INSERT INTO datasets (id, name, content_hash, profile, rules) VALUES (?, ?, ?, ?, '[]')",
            [dataset_id, filename, digest, json.dumps(profile, default=str)],
        )
    return dataset_id


def infer_type(store: Store, table: str, column: str) -> tuple[str, int]:
    """Pick the type that at least 95% of values fit, and count the misfits."""
    c = ident(column)
    s = store.one(
        f"""SELECT count({c}) AS filled,
              count(*) FILTER (regexp_full_match({c}, '[+-]?[0-9]+')) AS ints,
              count(*) FILTER (regexp_full_match({c}, '0[0-9]+')) AS zero_led,
              count(*) FILTER (TRY_CAST({c} AS DOUBLE) IS NOT NULL) AS nums,
              count(*) FILTER (TRY_CAST({c} AS TIMESTAMP) IS NOT NULL) AS stamps,
              count(*) FILTER (contains({c}, ':')) AS with_time
            FROM {table}"""
    )
    need = 0.95 * s["filled"]
    if not s["filled"] or s["zero_led"]:  # 00123 is a code, not a number
        return "VARCHAR", 0
    if s["ints"] >= need:
        return "BIGINT", s["filled"] - s["ints"]
    if s["nums"] >= need:
        return "DOUBLE", s["filled"] - s["nums"]
    if s["stamps"] >= need:
        kind = "TIMESTAMP" if s["with_time"] >= need else "DATE"
        return kind, s["filled"] - s["stamps"]
    return "VARCHAR", 0


def build_profile(store: Store, dataset_id: str, columns: list[str]) -> dict:
    table = f"bronze_{dataset_id}"
    total = store.one(f"SELECT count(*) AS n FROM {table}")["n"]
    out = []
    for column in columns:
        c = ident(column)
        kind, misfits = infer_type(store, table, column)
        typed = c if kind == "VARCHAR" else f"TRY_CAST({c} AS {kind})"
        s = store.one(
            f"""SELECT count(*) - count({c}) AS nulls, count(DISTINCT {c}) AS "distinct",
                  CAST(min({typed}) AS VARCHAR) AS min, CAST(max({typed}) AS VARCHAR) AS max
                FROM {table}"""
        )
        top = store.rows(
            f"""SELECT {c} AS value, count(*) AS n FROM {table} WHERE {c} IS NOT NULL
                GROUP BY 1 ORDER BY n DESC, value LIMIT 20"""
        )
        out.append({"name": column, "type": kind, "misfits": misfits, "top": top, **s})
    return {"rows": total, "columns": out}
