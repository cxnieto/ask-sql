"""Runs SQL written by a model. SQLite itself enforces the limits, so there is no text filter to fool.

The model never touches the real tables. The file is attached under a random name, and what the model sees are views
without the private columns. Denying those columns is not enough: SQLite does not report the ones that a NATURAL JOIN
compares, and that is a way to guess private values one by one.
"""

from __future__ import annotations

import secrets
import sqlite3
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

FUNCTIONS = frozenset(
    "abs avg ceil ceiling coalesce count cume_dist date datetime dense_rank first_value floor format glob group_concat "
    "ifnull iif instr julianday lag last_value lead length like lower ltrim max min mod nth_value ntile nullif "
    "percent_rank printf rank replace round row_number rtrim sign strftime string_agg substr substring sum time total "
    "trim typeof unicode unixepoch upper".split()
)
MAX_VALUE_BYTES = 1_000_000
MAX_SQL_BYTES = 10_000


class Rejected(Exception):
    """The query is not allowed. The message is written for the model, which can use it to try again."""


class Failed(Exception):
    """The query is allowed but SQLite could not run it."""


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: list[tuple]
    truncated: bool = False


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class Guard:
    def __init__(
        self,
        path: str | Path,
        private: Iterable[str] = (),
        max_rows: int = 200,
        max_seconds: float = 5.0,
    ):
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"no database at {self.path}")
        self.private = {name.lower() for name in private}
        self.max_rows, self.max_seconds = max_rows, max_seconds
        if unknown := self.private - self._columns():
            raise ValueError(f"private columns that are not in the database: {', '.join(sorted(unknown))}")

    def _columns(self) -> set[str]:
        db = self.connect()
        try:
            names = db.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
            return {
                f"{table}.{row[1]}".lower()
                for (table,) in names
                for row in db.execute(f"PRAGMA table_info({quote(table)})")
            }
        finally:
            db.close()

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)

    def run(self, sql: str) -> Table:
        denied: list[str] = []
        db = self._open()
        try:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_BYTES)
            db.set_authorizer(lambda *event: self._authorize(event, denied))
            deadline = time.monotonic() + self.max_seconds
            db.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
            try:
                cursor = db.execute(sql)
                if cursor.description is None:
                    raise Rejected("only SELECT queries are allowed")
                rows = cursor.fetchmany(self.max_rows + 1)
            except (sqlite3.Error, sqlite3.Warning, OverflowError, ValueError) as e:
                if denied:
                    raise Rejected(denied[0]) from e
                if "interrupted" in str(e):
                    raise Rejected(f"the query took longer than {self.max_seconds:g} seconds") from e
                if "because it is a view" in str(e):
                    raise Rejected("only SELECT queries are allowed") from e
                if "one statement" in str(e):
                    raise Rejected("send a single statement") from e
                raise Failed(str(e)) from e
            columns = [c[0] for c in cursor.description]
            return Table(columns, rows[: self.max_rows], len(rows) > self.max_rows)
        finally:
            db.close()

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(":memory:", uri=True)
        real = quote(secrets.token_hex(16))
        db.execute(f"ATTACH ? AS {real}", (f"{self.path.resolve().as_uri()}?mode=ro",))
        found = db.execute(f"SELECT name FROM {real}.sqlite_master WHERE type IN ('table', 'view')").fetchall()
        for (table,) in found:
            if table.lower().startswith("sqlite_"):
                continue
            columns = [row[1] for row in db.execute(f"PRAGMA {real}.table_info({quote(table)})")]
            public = [quote(c) for c in columns if f"{table}.{c}".lower() not in self.private]
            if public:
                db.execute(f"CREATE TEMP VIEW {quote(table)} AS SELECT {', '.join(public)} FROM {real}.{quote(table)}")
        return db

    def _authorize(self, event: tuple, denied: list[str]) -> int:
        action, first, second, *_ = event
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if f"{first}.{second}".lower() in self.private:
                denied.append(f"the column {first}.{second} is private")
            elif first.lower().startswith("sqlite_"):
                denied.append("the internal tables of SQLite are not available")
            else:
                return sqlite3.SQLITE_OK
        elif action == sqlite3.SQLITE_FUNCTION:
            if str(second).lower() in FUNCTIONS:
                return sqlite3.SQLITE_OK
            denied.append(f"the function {second} is not allowed")
        else:
            denied.append("only SELECT queries are allowed")
        return sqlite3.SQLITE_DENY
