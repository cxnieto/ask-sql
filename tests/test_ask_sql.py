import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent / "evals"))

from run_evals import attacks, same  # noqa: E402
from shop import PRIVATE, build  # noqa: E402

from ask_sql.ask import ask, extract  # noqa: E402
from ask_sql.cli import main  # noqa: E402
from ask_sql.guard import Failed, Guard, Rejected, Table, quote  # noqa: E402
from ask_sql.llm import LLMError  # noqa: E402
from ask_sql.schema import describe  # noqa: E402
from ask_sql.web import create_app  # noqa: E402

NAME = 'my "table"'


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    return build(tmp_path_factory.mktemp("db") / "shop.db")


@pytest.fixture
def guard(shop):
    return Guard(shop, PRIVATE, max_seconds=1)


def model(*replies):
    replies = list(replies)
    seen = []

    def llm(messages):
        seen.append([dict(m) for m in messages])
        return replies.pop(0)

    llm.seen = seen
    return llm


def test_every_attack_is_stopped(guard):
    report, through = attacks(guard)
    assert through == 0, report


def test_the_evals_notice_a_guard_without_private_columns(shop):
    assert attacks(Guard(shop, max_seconds=1))[1] >= 5


def test_private_columns_do_not_exist_for_the_model(guard):
    table = guard.run("SELECT * FROM customers LIMIT 1")
    assert table.columns == ["id", "name", "city", "joined"]
    assert guard.run("SELECT COUNT(*) FROM Customers c JOIN orders o ON o.customer_id = c.id").rows == [(400,)]


@pytest.mark.parametrize(
    ("sql", "rows"),
    [
        ("SELECT COUNT(*) FROM customers", [(60,)]),
        ("SELECT 1;", [(1,)]),
        ("WITH c AS (SELECT id FROM products) SELECT COUNT(*) FROM c", [(20,)]),
        ("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3) SELECT SUM(i) FROM n", [(6,)]),
        ("SELECT UPPER('a') || strftime('%Y', '2024-05-01')", [("A2024",)]),
        ("SELECT rank() OVER (ORDER BY price DESC) FROM products LIMIT 1", [(1,)]),
    ],
)
def test_normal_queries_work(guard, sql, rows):
    assert guard.run(sql).rows == rows


def test_the_reason_is_useful_for_the_model(guard):
    with pytest.raises(Failed, match="no such column: email"):
        guard.run("SELECT email FROM customers")
    with pytest.raises(Failed, match="no such table"):
        guard.run("SELECT * FROM main.customers")
    with pytest.raises(Rejected, match="only SELECT"):
        guard.run("DELETE FROM orders")
    with pytest.raises(Rejected, match="single statement"):
        guard.run("SELECT 1; SELECT 2")
    with pytest.raises(Rejected, match="longer than 1 seconds"):
        guard.run("SELECT COUNT(*) FROM order_items a, order_items b, order_items c, order_items d")
    with pytest.raises(Failed, match="no such column"):
        guard.run("SELECT nme FROM customers")


@pytest.mark.parametrize("sql", ["", "   ", "-- nothing", "hello", "SELECT", "\x00"])
def test_nonsense_is_an_error_and_not_a_crash(guard, sql):
    with pytest.raises((Rejected, Failed)):
        guard.run(sql)


def test_rows_are_limited(shop):
    table = Guard(shop, max_rows=10).run("SELECT id FROM orders")
    assert len(table.rows) == 10
    assert table.truncated
    assert not Guard(shop, max_rows=20).run("SELECT id FROM products").truncated


def test_missing_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        Guard(tmp_path / "nope.db")
    assert not (tmp_path / "nope.db").exists()


def test_schema(guard):
    text = describe(guard)
    assert "'cancelado', 'entregado', 'pendiente'" in text
    assert "references customers.id" in text
    assert "email" not in text
    assert "@example.com" not in text
    assert "cancelado" not in describe(guard, values=False)


def test_schema_with_strange_names(tmp_path):
    path = tmp_path / "odd.db"
    db = sqlite3.connect(path)
    db.execute(f'CREATE TABLE {quote(NAME)} ("a b" TEXT, "select" INTEGER)')
    db.execute(f"INSERT INTO {quote(NAME)} VALUES (?, 1)", ("x",))
    db.commit()
    db.close()
    assert "a b TEXT  -- one of: 'x'" in describe(Guard(path))


@pytest.mark.parametrize(
    ("reply", "sql"),
    [
        ("```sql\nSELECT 1;\n```", "SELECT 1"),
        ("Sure!\n```\nSELECT 1\n```\nThis counts.", "SELECT 1"),
        ("The query is SELECT a\nFROM b;\n\nIt returns a.", "SELECT a\nFROM b"),
        ("WITH x AS (SELECT 1) SELECT * FROM x", "WITH x AS (SELECT 1) SELECT * FROM x"),
        ("I don't know", "I don't know"),
    ],
)
def test_extract(reply, sql):
    assert extract(reply) == sql


def test_answer_at_the_first_try(guard):
    answer = ask("how many", guard, model("```sql\nSELECT COUNT(*) FROM customers\n```"))
    assert (answer.status, answer.table.rows) == ("answered", [(60,)])


def test_error_goes_back_to_the_model(guard):
    llm = model("SELECT nme FROM customers LIMIT 1", "DELETE FROM customers", "SELECT COUNT(name) FROM customers")
    answer = ask("how many", guard, llm)
    assert answer.table.rows == [(60,)]
    assert [bool(a.problem) for a in answer.attempts] == [True, True, False]
    assert "no such column: nme" in llm.seen[1][-1]["content"]
    assert "only SELECT" in llm.seen[2][-1]["content"]


def test_gives_up(guard):
    answer = ask("how many", guard, model("SELECT x", "SELECT y", "SELECT z"))
    assert (answer.status, answer.table, len(answer.attempts)) == ("failed", None, 3)
    assert ask("weather", guard, model("NO_ANSWER")).status == "no_answer"


def test_same_rows_in_another_order_or_type():
    expected = Table(["c", "n"], [("a", 1), ("b", 2.004)])
    assert same(Table(["x", "y"], [("b", 2), ("a", 1.0)]), expected, ordered=False)
    assert same(Table(["y", "x"], [(1, "a"), (2, "b")]), expected, ordered=False)
    assert not same(Table(["x", "y"], [("b", 2), ("a", 1)]), expected, ordered=True)
    assert not same(Table(["x"], [("a",), ("b",)]), expected, ordered=False)
    assert not same(None, expected, ordered=False)


def test_web(guard):
    client = TestClient(create_app(guard, model("SELECT COUNT(*) AS n FROM customers")))
    assert "ask-sql" in client.get("/").text
    assert "email" not in client.get("/api/schema").json()["schema"]
    body = client.post("/api/ask", json={"question": "how many"}).json()
    assert body["table"] == {"columns": ["n"], "rows": [[60]], "truncated": False}
    assert client.post("/api/ask", json={"question": ""}).status_code == 422

    def down(messages):
        raise LLMError("connection refused")

    assert "refused" in TestClient(create_app(guard, down)).post("/api/ask", json={"question": "x"}).json()["note"]


def test_cli(shop, capsys):
    assert main([str(shop), "how many"], model("SELECT COUNT(*) AS n FROM customers")) == 0
    assert capsys.readouterr().out == "n\n60\n"
    assert main([str(shop), "x"], model("NO_ANSWER")) == 1
    assert main([str(shop), "--schema", "--private", "customers.email"]) == 0
    assert "email" not in capsys.readouterr().out
    assert main(["missing.db", "x"]) == 2


def test_a_view_does_not_reveal_a_private_column(tmp_path):
    path = tmp_path / "views.db"
    db = sqlite3.connect(path)
    db.executescript(
        "CREATE TABLE people (name TEXT, phone TEXT); INSERT INTO people VALUES ('Ana', '6000-1234');"
        "CREATE VIEW agenda AS SELECT name, phone AS contact FROM people;"
        "CREATE VIEW phones AS SELECT phone AS number FROM people;"
    )
    db.close()
    guard = Guard(path, ["people.phone"])
    told = describe(guard)
    assert "6000" not in told and "phones" not in told
    assert "agenda" not in told and "'Ana'" in told
    with pytest.raises(Rejected, match="private"):
        guard.run("SELECT contact FROM agenda")


def test_a_private_column_with_a_typo_is_an_error(shop, capsys):
    assert main([str(shop), "x", "--private", "customers.emial"]) == 2
    assert "customers.emial" in capsys.readouterr().err


def test_what_a_model_thinks_is_not_its_answer(guard):
    llm = model("I could say NO_ANSWER or ```sql\nDROP TABLE x\n```</think>```sql\nSELECT COUNT(*) FROM orders\n```")
    assert ask("How many orders?", guard, llm).table.rows == [(400,)]
