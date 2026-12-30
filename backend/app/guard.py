"""Check SQL before it runs. The model's SQL is untrusted input."""
import sqlglot
from sqlglot import exp

TABLE = "clean"
BLOCKED = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter,
    exp.Command, exp.Copy, exp.Set, exp.Attach, exp.Detach, exp.Pragma, exp.Into,
)


class UnsafeSQL(ValueError):
    pass


def check(sql: str, real_table: str) -> str:
    """Return SQL that reads only `real_table`, or raise UnsafeSQL."""
    try:
        parsed = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        raise UnsafeSQL("The query is not valid SQL.") from exc
    if len(parsed) != 1:
        raise UnsafeSQL("Only one statement can run at a time.")
    tree = parsed[0]
    if not isinstance(tree, exp.Query) or any(tree.find(b) for b in BLOCKED):
        raise UnsafeSQL("Only a SELECT can run here.")
    if any(True for _ in tree.find_all(exp.Anonymous)):
        raise UnsafeSQL("The query uses a function that is not on the known list.")
    names = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    if TABLE in names:
        raise UnsafeSQL(f"The name {TABLE} is reserved.")
    for table in list(tree.find_all(exp.Table)):
        if not isinstance(table.this, exp.Identifier) or table.db or table.catalog:
            raise UnsafeSQL(f"Only the {TABLE} table can be read.")
        name = table.name.lower()
        if name in names:
            continue
        if name != TABLE:
            raise UnsafeSQL(f"Only the {TABLE} table can be read, not {table.name}.")
        if not table.alias:
            table.set("alias", exp.TableAlias(this=exp.to_identifier(TABLE)))
        table.set("this", exp.to_identifier(real_table))
    return tree.sql(dialect="duckdb")
