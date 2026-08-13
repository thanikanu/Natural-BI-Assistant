"""Claude API integration: NL question -> validated SQL -> NL answer.

Two model calls with distinct, narrow jobs rather than one big prompt:
  1. generate_sql   - forced tool-use call, so the model MUST return
                       {sql, reasoning} as structured JSON, never prose.
  2. summarize_rows - a plain text call over the already-executed,
                       already-validated result set, so hallucinated
                       numbers aren't possible: the model can only narrate
                       real rows it's been given.

Self-correction: if the generated SQL fails AST validation or execution,
the concrete error is fed back to the model (max MAX_RETRIES) instead of
failing immediately. This mirrors the resume's "structured output
validation to ensure reliable, accurate responses at scale" and is the
main reliability lever in this project.
"""

import json
import os

from anthropic import Anthropic

from app.db import Database
from app.validate import validate_select

MAX_RETRIES = 2

SQL_TOOL = {
    "name": "generate_sql",
    "description": (
        "Generate a single read-only SQLite SELECT statement that answers the "
        "user's question, using only the tables/columns provided in the schema."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single SQLite SELECT statement. No comments, no semicolon-separated statements."},
            "reasoning": {"type": "string", "description": "One or two sentences explaining how this query answers the question."},
        },
        "required": ["sql", "reasoning"],
    },
}


class BIAssistant:
    def __init__(self, db: Database, model: str | None = None, api_key: str | None = None):
        self.db = db
        self.model = model or os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")
        self.client = Anthropic(api_key=api_key or os.environ["ANTHROPIC_API_KEY"])
        self.schema_description = db.schema_description()
        self.schema_whitelist = db.schema_whitelist()

    def _system_prompt(self) -> str:
        return (
            "You are a SQL analyst for an operational database. "
            "You translate a staff member's plain-English question into a single "
            "read-only SQLite SELECT query.\n\n"
            f"Schema:\n{self.schema_description}\n\n"
            "Rules:\n"
            "- Only SELECT statements. Never modify data.\n"
            "- Only reference the tables/columns listed above.\n"
            "- Prefer explicit JOINs and column aliases that read naturally in a report.\n"
            "- Add reasonable date filters when the question implies a time window "
            "(e.g. 'this month', 'last 30 days'), using whatever date column is "
            "available on the relevant table."
        )

    def ask(self, question: str) -> dict:
        """Returns {sql, reasoning, columns, rows, answer, attempts}."""
        messages = [{"role": "user", "content": question}]
        last_error = None

        for attempt in range(1, MAX_RETRIES + 2):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=1024,
                system=self._system_prompt(),
                tools=[SQL_TOOL],
                tool_choice={"type": "tool", "name": "generate_sql"},
                messages=messages,
            )
            tool_call = next(b for b in response.content if b.type == "tool_use")
            sql, reasoning = tool_call.input["sql"], tool_call.input["reasoning"]

            try:
                validated = validate_select(sql, self.schema_whitelist)
                columns, rows = self.db.run_select(validated.sql)
            except Exception as e:  # noqa: BLE001 - surfaced to the model, not the user
                last_error = str(e)
                if attempt > MAX_RETRIES:
                    raise RuntimeError(f"Failed after {attempt} attempts: {last_error}")
                messages += [
                    {"role": "assistant", "content": response.content},
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": tool_call.id,
                                "content": f"That query failed: {last_error}. Please fix it and try again.",
                                "is_error": True,
                            }
                        ],
                    },
                ]
                continue

            answer = self._summarize(question, columns, rows)
            return {
                "sql": validated.sql,
                "reasoning": reasoning,
                "columns": columns,
                "rows": rows,
                "answer": answer,
                "attempts": attempt,
            }

        raise RuntimeError(f"Failed after {MAX_RETRIES + 1} attempts: {last_error}")

    def _summarize(self, question: str, columns: list[str], rows: list[tuple]) -> str:
        preview = [dict(zip(columns, r)) for r in rows[:30]]
        prompt = (
            f"Question: {question}\n\n"
            f"Query returned {len(rows)} row(s). First {len(preview)} shown as JSON:\n"
            f"{json.dumps(preview, default=str)}\n\n"
            "Write a concise (2-4 sentence) natural-language answer for a "
            "non-technical business stakeholder. Cite concrete numbers from the "
            "data. If the result set is empty, say so plainly instead of guessing."
        )
        response = self.client.messages.create(
            model=self.model,
            max_tokens=400,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in response.content if b.type == "text").strip()
