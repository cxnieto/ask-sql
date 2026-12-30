"""Describes a database to a model: tables, relations and, for columns with few values, the values themselves."""

from __future__ import annotations

from .guard import Failed, Guard, Rejected, quote

MAX_VALUES = 12
MAX_VALUE_LENGTH = 40


def _notes(guard: Guard, table: str, column: str) -> str | None:
    """Read through the guard, because a view of the database can have a private column under another name."""
    name, source = quote(column), quote(table)
    try:
        query = f"SELECT DISTINCT {name} FROM {source} WHERE {name} IS NOT NULL LIMIT {MAX_VALUES + 1}"
        values = [str(row[0]) for row in guard.run(query).rows]
    except (Failed, Rejected):  # for example, too slow on a very big table
        return None
    if 0 < len(values) <= MAX_VALUES and all(len(v) <= MAX_VALUE_LENGTH for v in values):
        return "one of: " + ", ".join(f"'{v}'" for v in sorted(values))
    return f"for example '{values[0]}'" if values and len(values[0]) <= MAX_VALUE_LENGTH else None


def _allowed(guard: Guard, table: str, column: str) -> bool:
    """The name of the table goes first because SQLite reads an unknown name between quotes as a text."""
    try:
        guard.run(f"SELECT {quote(table)}.{quote(column)} FROM {quote(table)} LIMIT 0")
    except (Failed, Rejected):
        return False
    return True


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
                if not _allowed(guard, table, column):
                    continue
                notes = []
                if key:
                    notes.append("primary key")
                if column in links:
                    notes.append(f"references {links[column]}")
                if values and kind.upper() == "TEXT" and (found := _notes(guard, table, column)):
                    notes.append(found)
                lines.append(f"  {column} {kind}" + (f"  -- {'; '.join(notes)}" if notes else ""))
            if lines:
                parts.append(f"{table}\n" + "\n".join(lines))
        return "\n\n".join(parts)
    finally:
        db.close()
