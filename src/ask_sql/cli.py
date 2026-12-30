from __future__ import annotations

import argparse
import sqlite3
import sys

from .ask import ask
from .guard import Guard
from .llm import LLM, LLMError
from .schema import describe


def main(argv: list[str] | None = None, llm=None) -> int:
    parser = argparse.ArgumentParser(prog="ask-sql", description="Ask a SQLite database in Spanish or English.")
    parser.add_argument("database")
    parser.add_argument("question", nargs="?", help="leave it out to open the web page")
    parser.add_argument("--private", action="append", default=[], metavar="TABLE.COLUMN", help="never read this column")
    parser.add_argument("--schema", action="store_true", help="show what the model is told and stop")
    parser.add_argument("--port", type=int, default=8002)
    ns = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        guard = Guard(ns.database, ns.private)
        if ns.schema:
            print(describe(guard))
            return 0
        if not ns.question:
            import uvicorn

            from .web import create_app

            uvicorn.run(create_app(guard, llm or LLM()), port=ns.port)
            return 0
        answer = ask(ns.question, guard, llm or LLM())
    except (OSError, ValueError, sqlite3.Error, LLMError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for attempt in answer.attempts:
        print(attempt.sql + (f"\n  not run: {attempt.problem}" if attempt.problem else ""), file=sys.stderr)
    if answer.status == "no_answer":
        print("That is not in this database.")
    elif answer.status == "failed":
        print("I could not write a query that works.")
    else:
        print("\t".join(answer.table.columns))
        for row in answer.table.rows:
            print("\t".join("" if v is None else str(v) for v in row))
    return 0 if answer.status == "answered" else 1
