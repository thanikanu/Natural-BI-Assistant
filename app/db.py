"""Read-only SQLite access + schema introspection.

The schema description shown to the LLM and the table/column whitelist used
by the validator are both derived from the same PRAGMA introspection here,
so the two never drift apart as the schema evolves.
"""

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    type: str


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        # A file-backed read-only URI connection: SQLite itself rejects any
        # write attempt at the driver level, independent of query validation.
        self._conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row

    def tables(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        return [r["name"] for r in rows]

    def columns(self, table: str) -> list[ColumnInfo]:
        rows = self._conn.execute(f"PRAGMA table_info('{table}')").fetchall()
        return [ColumnInfo(name=r["name"], type=r["type"]) for r in rows]

    def schema_whitelist(self) -> dict[str, set[str]]:
        return {t: {c.name for c in self.columns(t)} for t in self.tables()}

    def schema_description(self) -> str:
        lines = []
        for table in self.tables():
            cols = ", ".join(f"{c.name} {c.type}" for c in self.columns(table))
            lines.append(f"- {table}({cols})")
        return "\n".join(lines)

    def run_select(self, sql: str, row_limit: int = 200) -> tuple[list[str], list[tuple]]:
        cur = self._conn.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(row_limit)
        return cols, [tuple(r) for r in rows]

    def close(self):
        self._conn.close()
