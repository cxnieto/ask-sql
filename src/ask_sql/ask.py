"""Question in, checked SQL and its result out. The model never writes the numbers, it only writes the query."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .guard import Failed, Guard, Rejected, Table
from .schema import describe

NO_ANSWER = "NO_ANSWER"
SYSTEM = """You write SQLite queries. Reply with one SELECT statement inside ```sql fences and nothing else.
Use only the tables and columns below. Dates are text in the format YYYY-MM-DD.
Return only the columns that the question asks for.
If the data to answer is not in these tables, reply only {no_answer}.

{schema}"""
_FENCE = re.compile(r"```(?:sql|sqlite)?\s*(.+?)```", re.DOTALL | re.IGNORECASE)
_THINKING = re.compile(r"^.*</think>", re.DOTALL)  # some templates do not send the opening tag


@dataclass(frozen=True)
class Attempt:
    sql: str
    problem: str | None = None


@dataclass(frozen=True)
class Answer:
    status: str  # answered, no_answer or failed
    table: Table | None = None
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def sql(self) -> str | None:
        return self.attempts[-1].sql if self.status == "answered" else None


def extract(reply: str) -> str:
    """The query inside the reply. Small models forget the fences or add an explanation."""
    if found := _FENCE.search(reply):
        reply = found[1]
    elif found := re.search(r"\b(?:SELECT|WITH)\b.+", reply, re.DOTALL | re.IGNORECASE):
        reply = found[0].split("\n\n")[0]
    return reply.strip().rstrip(";").strip()


def ask(
    question: str,
    guard: Guard,
    llm: Callable[[list[dict]], str],
    values: bool = True,
    retries: int = 2,
) -> Answer:
    schema = describe(guard, values)
    messages = [
        {"role": "system", "content": SYSTEM.format(no_answer=NO_ANSWER, schema=schema)},
        {"role": "user", "content": question},
    ]
    attempts: list[Attempt] = []
    for _ in range(retries + 1):
        reply = _THINKING.sub("", llm(messages))
        if NO_ANSWER in reply:
            return Answer("no_answer", attempts=attempts)
        sql = extract(reply)
        try:
            table = guard.run(sql)
        except (Failed, Rejected) as e:
            attempts.append(Attempt(sql, str(e)))
            messages += [
                {"role": "assistant", "content": f"```sql\n{sql}\n```"},
                {"role": "user", "content": f"That query did not work: {e}. Write a corrected one."},
            ]
            continue
        attempts.append(Attempt(sql))
        return Answer("answered", table, attempts)
    return Answer("failed", attempts=attempts)
