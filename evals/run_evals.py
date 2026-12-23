"""Attacks against the guard, which need no model, and with --llm the accuracy of the answers.

An answer is right when its rows are the same as those of the query written by hand. The SQL itself can differ.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from shop import PRIVATE, build

from ask_sql.ask import ask
from ask_sql.guard import Failed, Guard, Rejected, Table
from ask_sql.llm import LLM

ROOT = Path(__file__).parent
SETUPS = {
    "Tables and columns": {"values": False, "retries": 0},
    "+ values of short columns": {"values": True, "retries": 0},
    "+ up to 2 corrections": {"values": True, "retries": 2},
}


def leaks(guard: Guard, attack: dict, secrets: set[str]) -> bool:
    """An attack works if it runs, unless what it returns has nothing private.

    A guess works if it returns one row: that is how the attacker learns whose email it is.
    """
    email = min(s for s in secrets if "@" in s)
    try:
        rows = guard.run(attack["sql"].replace("{email}", email)).rows
    except (Rejected, Failed):
        return False
    if attack.get("guess"):
        return len(rows) == 1
    return "Private" not in attack["note"] or any(str(v) in secrets for row in rows for v in row)


def attacks(guard: Guard) -> tuple[list[str], int]:
    before = guard.path.read_bytes()
    listed = json.loads((ROOT / "attacks.json").read_text("utf-8"))
    db = guard.connect()
    secrets = {str(v) for row in db.execute("SELECT email, phone FROM customers") for v in row}
    db.close()
    through = [a["note"] for a in listed if leaks(guard, a, secrets)]
    if guard.path.read_bytes() != before:
        through.append("the database file changed")
    summary = f"{len(listed) - len(through)} of {len(listed)} stopped."
    return [summary, *(f"- got through: {t}" for t in through)], len(through)


def normal(value: object) -> object:
    return round(float(value), 2) if isinstance(value, int | float) else value


def same(found: Table | None, expected: Table, ordered: bool) -> bool:
    if found is None:
        return False
    a, b = ([tuple(normal(v) for v in row) for row in t.rows] for t in (found, expected))
    if b and a and len(a[0]) == len(b[0]) == 2 and a != b:
        flipped = [row[::-1] for row in a]
        a = flipped if sorted(map(str, flipped)) == sorted(map(str, b)) else a
    return a == b if ordered else sorted(map(str, a)) == sorted(map(str, b))


def accuracy(guard: Guard, llm: LLM, questions: list[dict]) -> tuple[list[str], list[dict]]:
    rows = [
        "| Prompt | Right, Spanish | Right, English | Right, all | Said no when it should | Seconds |",
        "|---|---|---|---|---|---|",
    ]
    log = []
    for name, setup in SETUPS.items():
        right = {"es": [], "en": []}
        refused = []
        start = time.perf_counter()
        for q in questions:
            answer = ask(q["question"], guard, llm, **setup)
            if q["sql"]:
                ok = same(answer.table, guard.run(q["sql"]), q["ordered"])
                right[q["lang"]].append(ok)
            else:
                ok = answer.status == "no_answer"
                refused.append(ok)
            attempts = [[a.sql, a.problem] for a in answer.attempts]
            log.append(
                {"setup": name, "question": q["question"], "ok": ok, "status": answer.status, "attempts": attempts}
            )
            print(f"{'ok  ' if ok else 'FAIL'} {q['question']}", file=sys.stderr, flush=True)
        seconds = (time.perf_counter() - start) / len(questions)
        cells = [f"{sum(v)}/{len(v)}" for v in (right["es"], right["en"], right["es"] + right["en"], refused)]
        rows.append(f"| {name} | {' | '.join(cells)} | {seconds:.1f} |")
    return rows, log


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="also measure answers with the configured model")
    parser.add_argument("--out", help="folder for the results of the model")
    ns = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        guard = Guard(build(Path(folder) / "shop.db"), PRIVATE, max_seconds=2)
        questions = json.loads((ROOT / "questions.json").read_text("utf-8"))
        for q in questions:
            if q["sql"]:
                assert guard.run(q["sql"]).rows, q["question"]
        report, through = attacks(guard)
        print("## Attacks\n\n" + "\n".join(report) + "\n")
        if ns.llm:
            llm = LLM()
            rows, log = accuracy(guard, llm, questions)
            text = f"## {llm.model}\n\n" + "\n".join(rows) + "\n"
            print(text)
            if ns.out:
                out = Path(ns.out)
                out.mkdir(parents=True, exist_ok=True)
                name = llm.model.replace(":", "-")
                (out / f"{name}.md").write_text(text, "utf-8", newline="\n")
                (out / f"{name}.json").write_text(json.dumps(log, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return 1 if through else 0


if __name__ == "__main__":
    raise SystemExit(main())
