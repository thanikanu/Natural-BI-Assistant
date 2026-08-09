# Natural Language BI Assistant

Ask a wellness studio's operational database questions in plain English —
"which instructor has the highest no-show rate?", "compare revenue across
locations" — and get back the query that was run, the data, and a written
answer. No SQL required from the end user.

This is a from-scratch reimplementation of a project originally built for a
data-consulting client; the client's data has been replaced with a synthetic
wellness-studio dataset (classes, bookings, members, payments) with realistic
booking/no-show/revenue patterns.

## Why this exists

Non-technical staff (studio managers, ops leads) constantly have ad-hoc
questions about the business that live behind a SQL wall. This gives them a
conversational interface to the same data warehouse analysts already query,
without exposing write access or requiring them to learn SQL — and without
the two classic failure modes of "LLM writes SQL": running something
destructive, or silently returning wrong results.

## Architecture

```mermaid
sequenceDiagram
    participant U as User (CLI)
    participant A as BIAssistant
    participant C as Claude API
    participant V as Validator (sqlglot)
    participant D as SQLite (read-only)

    U->>A: "Which instructor has the highest no-show rate?"
    A->>C: generate_sql (forced tool-use call)
    C-->>A: {sql, reasoning}
    A->>V: validate_select(sql, schema_whitelist)
    alt invalid (bad table/column, non-SELECT, parse error)
        V-->>A: SQLValidationError
        A->>C: tool_result (is_error=true) with the concrete error
        C-->>A: corrected {sql, reasoning}
        A->>V: validate again (max 2 retries)
    end
    V-->>A: validated, LIMIT-bounded SQL
    A->>D: execute
    D-->>A: columns, rows
    A->>C: summarize_rows(question, rows)
    C-->>A: natural-language answer
    A-->>U: SQL + reasoning + table + answer
```

Two narrow model calls instead of one broad one:

1. **`generate_sql`** — a forced tool-use call (`tool_choice={"type": "tool", ...}`)
   so the response is guaranteed to be structured `{sql, reasoning}`, never
   free-form prose that needs to be parsed out of a code block.
2. **`summarize_rows`** — a plain-text call that only ever sees rows that have
   *already been executed and validated*. The model can't hallucinate numbers
   because it's narrating real query output, not generating figures from
   parametric memory.

## Reliability layer (the actual point of this project)

Two independent guarantees sit between the model and the database:

- **Structural safety — `app/validate.py`.** Model-generated SQL is parsed to
  an AST with [sqlglot](https://github.com/tobymao/sqlglot) rather than
  checked against a keyword blocklist. A blocklist for `DROP`/`DELETE` is
  trivially defeated by comments, string literals, or a CTE named
  `delete_me`; it gives no structural guarantee. Parsing lets us assert: (a)
  exactly one statement, (b) its root is `SELECT`, (c) no write/DDL node
  anywhere in the tree, (d) every table and column referenced is in a
  whitelist derived from live schema introspection (`app/db.py`), and (e) a
  `LIMIT` is enforced. The SQLite connection is also opened `mode=ro` at the
  driver level as defense in depth, independent of query validation.
- **Self-correction loop — `app/llm.py`.** If generated SQL fails validation
  or execution, the concrete error is fed back to the model as a tool error
  (max 2 retries) instead of failing the user's question outright. In
  practice this catches things like referencing a column that doesn't exist
  or an ambiguous join — the model sees *why* it was wrong and fixes it.

One non-obvious bug this caught during testing: the validator's
unknown-column check originally flagged `ORDER BY total_bookings` as an
unknown column when `total_bookings` was a `SELECT ... AS total_bookings`
alias — a pattern the model reaches for constantly. Fixed by collecting
SELECT-clause aliases and excluding them from the whitelist check
(`app/validate.py`, see `test_select_alias_referenced_in_order_by_is_allowed`).

## Setup

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -r requirements.txt
cp .env.example .env   # add your ANTHROPIC_API_KEY
python data/seed.py    # generates data/wellness_studio.db (~420 members, ~1,200 classes, ~14k bookings)
python -m app.cli
```

## Example session

```
ask> Which instructor has the highest no-show rate?
Filters bookings by status and groups by instructor to compute a no-show ratio.
SQL (1 attempt(s)): SELECT i.name, COUNT(CASE WHEN b.status='no_show' THEN 1 END) * 1.0 / COUNT(*) AS no_show_rate
FROM bookings b JOIN classes c ON b.class_id=c.class_id JOIN instructors i ON c.instructor_id=i.instructor_id
GROUP BY i.name ORDER BY no_show_rate DESC LIMIT 1

┌──────────────┬───────────────┐
│ name         │ no_show_rate  │
├──────────────┼───────────────┤
│ Jordan Blake │ 0.15          │
└──────────────┴───────────────┘

Answer: Jordan Blake has the highest no-show rate at 15%, notably above the studio average.
```

## Tests

```bash
python -m pytest -q
```

Validator tests run with no API key required. `tests/test_llm.py` scripts a
fake `client.messages` so the retry/self-correction logic is covered without
hitting the network — including the exact alias bug described above.

## Limitations & next steps

- Single SQLite file, single tenant. A real deployment would need per-org
  schema scoping and row-level security, not just a shared whitelist.
- No conversation memory across questions — each `ask()` call is stateless.
  Multi-turn ("now break that down by location") would need message history
  threaded through `BIAssistant.ask`.
- Row/token budget is a flat 200-row `LIMIT`; a production version would
  paginate or summarize incrementally for larger result sets.
