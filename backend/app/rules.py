"""A rule is data, not code. Each one compiles to a SQL test that is true for bad rows."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .store import Store, ident, lit

TYPES = {"BIGINT", "DOUBLE", "DATE", "TIMESTAMP"}


class Rule(BaseModel):
    column: str
    kind: Literal["not_null", "unique", "type", "range", "allowed_values", "pattern"]
    type: str | None = None
    min: float | str | None = None
    max: float | str | None = None
    values: list[str] | None = None
    pattern: str | None = Field(default=None, max_length=200)
    reason: str = Field(default="", max_length=400)
    source: Literal["ai", "profile", "you"] = "you"
    status: Literal["suggested", "approved", "rejected"] = "suggested"
    failing: int | None = None

    @model_validator(mode="after")
    def has_what_it_needs(self):
        if self.kind == "type" and self.type not in TYPES:
            raise ValueError(f"type must be one of {sorted(TYPES)}")
        if self.kind == "range" and self.min is None and self.max is None:
            raise ValueError("range needs a min or a max")
        if self.kind == "allowed_values" and not self.values:
            raise ValueError("allowed_values needs a list of values")
        if self.kind == "pattern" and not self.pattern:
            raise ValueError("pattern needs a regular expression")
        return self

    @property
    def key(self) -> str:
        return f"{self.column}:{self.kind}"


def _bound(value, column_type: str) -> str:
    if value == "today":
        return "current_date"
    if column_type in {"DATE", "TIMESTAMP"}:
        return f"CAST({lit(value)} AS {column_type})"
    return repr(float(value))


def fails_sql(rule: Rule, column_type: str) -> str:
    """Only not_null judges empty cells. Every other rule skips them, so one
    problem is reported once."""
    c = ident(rule.column)
    if rule.kind == "not_null":
        return f"{c} IS NULL"
    if rule.kind == "unique":
        return f"({c} IS NOT NULL AND row_number() OVER (PARTITION BY {c} ORDER BY _row) > 1)"
    if rule.kind == "type":
        if rule.type == "BIGINT":
            return f"({c} IS NOT NULL AND NOT regexp_full_match({c}, '[+-]?[0-9]+'))"
        return f"({c} IS NOT NULL AND TRY_CAST({c} AS {rule.type}) IS NULL)"
    if rule.kind == "allowed_values":
        return f"({c} IS NOT NULL AND {c} NOT IN ({', '.join(lit(v) for v in rule.values)}))"
    if rule.kind == "pattern":
        return f"({c} IS NOT NULL AND NOT regexp_full_match({c}, {lit(rule.pattern)}))"
    if column_type == "VARCHAR":
        raise ValueError(f"{rule.column} is text, so a range does not apply")
    typed, tests = f"TRY_CAST({c} AS {column_type})", []
    if rule.min is not None:
        tests.append(f"{typed} < {_bound(rule.min, column_type)}")
    if rule.max is not None:
        tests.append(f"{typed} > {_bound(rule.max, column_type)}")
    return f"coalesce({' OR '.join(tests)}, false)"


def column_types(profile: dict) -> dict[str, str]:
    return {c["name"]: c["type"] for c in profile["columns"]}


def dry_run(store: Store, dataset_id: str, profile: dict, rule: Rule) -> Rule:
    """Count what a rule would hold back. Raises ValueError if it cannot run."""
    types = column_types(profile)
    if rule.column not in types:
        raise ValueError(f"There is no column called {rule.column}")
    try:
        test = fails_sql(rule, types[rule.column])
        row = store.one(
            f"SELECT count(*) AS n FROM (SELECT {test} AS bad FROM bronze_{dataset_id}) WHERE bad"
        )
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"This rule does not run: {str(exc).splitlines()[0]}") from exc
    return rule.model_copy(update={"failing": row["n"]})
