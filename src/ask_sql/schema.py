"""Describes a database to a model: tables, relations and, for columns with few values, the values themselves."""

from __future__ import annotations

import sqlite3

from .guard import Guard, quote

MAX_VALUES = 12
MAX_VALUE_LENGTH = 40


def _values(db: sqlite3.Connection, table: str, column: str) -> list[str]:
    name = quote(column)
    query = f"SELECT DISTINCT {name} FROM {quote(table)} WHERE {name} IS NOT NULL LIMIT {MAX_VALUES + 1}"
    values = [str(row[0]) for row in db.execute(query)]
    fits = 0 < len(values) <= MAX_VALUES and all(len(v) <= MAX_VALUE_LENGTH for v in values)
    return sorted(values) if fits else []


def describe(guard: Guard, values: bool = True) -> str:
    db = guard.connect()
    try:
        tables = db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
        )
        parts = []
        for (table,) in tables.fetchall():
            links = {row[3]: f"{row[2]}.{row[4]}" for row in db.execute(f"PRAGMA foreign_key_list({quote(table)})")}
            lines = []
            for _, column, kind, _, _, key in db.execute(f"PRAGMA table_info({quote(table)})"):
                if f"{table}.{column}".lower() in guard.private:
                    continue
                notes = []
                if key:
                    notes.append("primary key")
                if column in links:
                    notes.append(f"references {links[column]}")
                if values and kind.upper() == "TEXT" and (found := _values(db, table, column)):
                    notes.append("one of: " + ", ".join(f"'{v}'" for v in found))
                elif values and kind.upper() == "TEXT":
                    sample = db.execute(
                        f"SELECT {quote(column)} FROM {quote(table)} WHERE {quote(column)} IS NOT NULL LIMIT 1"
                    ).fetchone()
                    if sample and len(str(sample[0])) <= MAX_VALUE_LENGTH:
                        notes.append(f"for example '{sample[0]}'")
                lines.append(f"  {column} {kind}" + (f"  -- {'; '.join(notes)}" if notes else ""))
            parts.append(f"{table}\n" + "\n".join(lines))
        return "\n\n".join(parts)
    finally:
        db.close()
