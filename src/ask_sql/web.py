from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .ask import ask
from .guard import Guard
from .llm import LLMError
from .schema import describe


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)


def create_app(guard: Guard, llm: Callable[[list[dict]], str]) -> FastAPI:
    app = FastAPI(title="ask-sql")
    page = (Path(__file__).parent / "page.html").read_text("utf-8")

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return page

    @app.get("/api/schema")
    def schema() -> dict:
        return {"schema": describe(guard)}

    @app.post("/api/ask")
    def question(body: Question) -> dict:
        try:
            answer = ask(body.question, guard, llm)
        except LLMError as e:
            return {"status": "failed", "table": None, "attempts": [], "note": str(e)}
        return {
            "status": answer.status,
            "table": asdict(answer.table) if answer.table else None,
            "attempts": [asdict(a) for a in answer.attempts],
            "note": "",
        }

    return app
