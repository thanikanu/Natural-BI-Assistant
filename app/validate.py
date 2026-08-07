"""AST-level SQL validation.

Why sqlglot instead of a regex/keyword blocklist: a blocklist for words like
"DROP" or "DELETE" is trivially bypassed (comments, string literals, CTEs
named "delete_me") and gives no structural guarantee. Parsing to an AST lets
us assert exactly one statement, that its root is a SELECT, and that every
table/column it touches is in the known schema -- which is what we actually
need to guarantee before executing model-generated SQL against a real
database.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp


class SQLValidationError(ValueError):
    pass


@dataclass
class ValidatedQuery:
    sql: str


def validate_select(sql: str, schema: dict[str, set[str]], row_limit: int = 200) -> ValidatedQuery:
    sql = sql.strip().rstrip(";")

    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except Exception as e:
        raise SQLValidationError(f"Could not parse SQL: {e}")

    if len(statements) != 1:
        raise SQLValidationError("Only a single statement is allowed.")

    tree = statements[0]
    if tree is None or not isinstance(tree, exp.Select):
        raise SQLValidationError("Only SELECT statements are allowed.")

    # Block any write/DDL/attach expression appearing anywhere in the tree
    # (e.g. via a subquery, PRAGMA, or ATTACH smuggled into an expression).
    forbidden_types = (
        exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create,
        exp.Alter, exp.Attach, exp.Pragma, exp.TruncateTable,
    )
    for node in tree.walk():
        node_obj = node[0] if isinstance(node, tuple) else node
        if isinstance(node_obj, forbidden_types):
            raise SQLValidationError(f"Disallowed statement type: {type(node_obj).__name__}")

    tables_in_query = {t.name for t in tree.find_all(exp.Table)}
    unknown_tables = tables_in_query - set(schema.keys())
    if unknown_tables:
        raise SQLValidationError(f"Unknown table(s): {', '.join(sorted(unknown_tables))}")

    # SELECT-clause aliases (e.g. "COUNT(*) AS total_bookings") are legal to
    # reference in GROUP BY / ORDER BY / HAVING even though they're not real
    # table columns, so they must be excluded from the unknown-column check.
    select_aliases = {
        e.alias for e in tree.selects if isinstance(e, exp.Alias) and e.alias
    }

    columns_in_query = {c.name for c in tree.find_all(exp.Column) if c.name != "*"}
    known_columns = {col for cols in schema.values() for col in cols}
    unknown_columns = {
        c for c in columns_in_query
        if c not in known_columns and c not in select_aliases
    }
    if unknown_columns:
        raise SQLValidationError(f"Unknown column(s): {', '.join(sorted(unknown_columns))}")

    if tree.args.get("limit") is None:
        tree = tree.limit(row_limit)

    return ValidatedQuery(sql=tree.sql(dialect="sqlite"))
