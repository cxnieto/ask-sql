# ask-sql

[![ci](https://github.com/cxnieto/ask-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/cxnieto/ask-sql/actions/workflows/ci.yml)

Ask a SQLite database in Spanish or English. A language model writes the query, and the database itself refuses whatever is not a safe read. You always see the SQL next to the answer.

![A question whose first query fails, with its corrected version and the result](docs/web.png)

*The demo database, an invented hardware store. The answers of the model are recorded from the measurement below.*

## Try it

It needs a model server with the OpenAI format. With [Ollama](https://ollama.com):

```bash
ollama pull qwen2.5-coder:7b
pip install -e .
python evals/shop.py shop.db
ask-sql shop.db "¿Cuántos pedidos están pendientes?" --private customers.email --private customers.phone
ask-sql shop.db
```

Without a question it opens a web page at `http://127.0.0.1:8002`. For another server or model there are `ASK_SQL_LLM`, `ASK_SQL_LLM_URL` and `ASK_SQL_LLM_KEY`.

## Results

There are 48 questions, half of each kind in Spanish and in English: 40 with an answer and 8 that this database can't answer. An answer is right if its rows are the same as those of a query written by hand. The models ran in GitHub Actions, on CPU ([workflow](.github/workflows/evals.yml), [every answer](evals/results)).

| Model | Prompt | Right | Said no when it should |
| --- | --- | ---: | ---: |
| qwen2.5-coder 1.5B | Tables and columns | 16 of 40 | 0 of 8 |
| | + values of short columns | 26 of 40 | 1 of 8 |
| | + up to 2 corrections | 29 of 40 | 1 of 8 |
| qwen2.5-coder 3B | Tables and columns | 20 of 40 | 5 of 8 |
| | + values of short columns | 30 of 40 | 4 of 8 |
| | + up to 2 corrections | 31 of 40 | 4 of 8 |
| qwen2.5-coder 7B | Tables and columns | 20 of 40 | 8 of 8 |
| | + values of short columns | 33 of 40 | 8 of 8 |
| | + up to 2 corrections | 34 of 40 | 8 of 8 |

- **Showing the values matters most.** With only the names of the columns, a model can't know that a delivered order is `'entregado'`. That adds between 10 and 13 right answers, more than going from the smallest model to the biggest.
- **Corrections help the small model.** They add 3 answers to the 1.5B and 1 to the others.
- **Small models don't know when to say no.** The 1.5B invents an answer for 7 of the 8 impossible questions.

Of the 6 mistakes of the 7B, 3 have the right answer with a column that nobody asked for, 1 is a refusal and 2 are wrong numbers that look fine. Those 2 are the reason to always show the query.

With so few questions, a difference of one or two answers means nothing.

## Safety

The text of the query is never inspected. All the limits are in SQLite:

- The file is opened read-only.
- An [authorizer](https://www.sqlite.org/c3ref/set_authorizer.html) allows only `SELECT`, the tables of the database and a list of functions.
- The model sees views without the private columns. The real tables have a random name. If the database has a view that uses a private column, even under another name, the whole view is left out.
- A private column that does not exist is an error, so a typo does not leave the real one open.
- There are limits of time, rows, size of a value and length of the query.

`evals/attacks.json` has 36 attacks: changing data, reading private columns, opening files, filling the memory and others. All are stopped, on every version of Python and SQLite that the CI uses.

### The leak that the tests found

The first version denied the private columns in the authorizer, as the documentation suggests. One attack got through:

```sql
SELECT c.name FROM customers c NATURAL JOIN (SELECT 'ana@example.com' AS email)
```

It returns a name only if someone has that email, so it can confirm private data one guess at a time. SQLite does not report to the authorizer the columns that a `NATURAL JOIN` or a `USING` compares. That is why the model now gets views where those columns do not exist.

## Limits

- Only SQLite, and only databases whose tables fit in the prompt.
- The names and the short values of the tables go to the model. With a server that is not yours, they leave your computer.
- A safe query can still be wrong. This does not replace someone who understands the data.
- The questions and the database were made for this project. On a real one, with more tables and worse names, expect fewer right answers.

## Tests

```bash
pip install -e ".[dev]"
pytest -q
python evals/run_evals.py
python evals/run_evals.py --llm
```

MIT License
