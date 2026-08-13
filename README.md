# Natural Language BI Assistant

Ask a SQLite database questions in plain English and get back the query
that was run, the data, and a written answer — no SQL required from the end
user. Works against any schema: the assistant reads the target database's
tables/columns at startup and grounds every query in that live schema, so
it isn't tied to one domain.

`app/cli.py` scans `data/` for `*.db` files and lets you pick which one to
query, so multiple datasets can sit side by side. `data/seed.py` generates
an example dataset to try it against — a synthetic sales operation
(regions, sales reps, customers, products, orders, order line items) with
realistic revenue, churn, and cancellation/return patterns — but the app
itself has no sales-specific logic; point it at a different `.db` file and
it adapts to that schema instead.

## Why this exists

Non-technical staff constantly have ad-hoc questions about the business
that live behind a SQL wall. This gives them a conversational interface to
the same data warehouse analysts already query, without exposing write
access or requiring them to learn SQL — and without the two classic failure
modes of "LLM writes SQL": running something destructive, or silently
returning wrong results.

## Architecture

```mermaid
sequenceDiagram
    participant U as User (CLI)
    participant A as BIAssistant
    participant C as Claude API
    participant V as Validator (sqlglot)
    participant D as SQLite (read-only)

    U->>A: "<plain-English question about the chosen database>"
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
unknown-column check originally flagged `ORDER BY total_revenue` as an
unknown column when `total_revenue` was a `SELECT ... AS total_revenue`
alias — a pattern the model reaches for constantly. Fixed by collecting
SELECT-clause aliases and excluding them from the whitelist check
(`app/validate.py`, see `test_select_alias_referenced_in_order_by_is_allowed`).

## Setup

**Prerequisites:** Python 3.12+ and an Anthropic API key (create one at
[console.anthropic.com/settings/keys](https://console.anthropic.com/settings/keys)
if you don't have one).

**1. Create and activate a virtual environment**

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate      # on Windows: .venv\Scripts\activate
```

(No `uv`? `python3.12 -m venv .venv && source .venv/bin/activate` works too —
just use `pip install -r requirements.txt` in the next step instead.)

**2. Install dependencies**

```bash
uv pip install -r requirements.txt
```

**3. Create your `.env` file and add your API key**

```bash
cp .env.example .env
```

Then open `.env` in an editor and fill it in:

```
ANTHROPIC_API_KEY=sk-ant-your-actual-key-here
CLAUDE_MODEL=claude-sonnet-5
```

- `ANTHROPIC_API_KEY` — required. Paste the key you generated above.
- `CLAUDE_MODEL` — optional, defaults to `claude-sonnet-5` if omitted.

`.env` is listed in `.gitignore`, so it's never committed — your key stays
local.

**4. Generate the example database**

```bash
python data/seed.py
```

This creates `data/sales.db`, a synthetic sales dataset (~500 customers,
~3,000 orders, ~9,000 line items). To use a different database instead,
drop another `.db` file into `data/` (or write your own seed script) — it'll
show up as another option in step 5, no code changes needed.

**5. Run it**

```bash
python -m app.cli
```

It'll list the `.db` files found in `data/` and ask which one to query, then
drop you into an `ask>` prompt. Type a question in plain English, or `exit`
to quit.

## Example session

Using the example sales dataset from `data/seed.py`:

```
Available databases:
  1. sales.db
Select a database (number or name): 1

ask> Which sales rep closed the most orders this quarter?
Filters orders by date and status, groups by rep, and counts completed orders.
SQL (1 attempt(s)): SELECT r.name, COUNT(*) AS total_orders
FROM orders o JOIN sales_reps r ON o.rep_id=r.rep_id
WHERE o.status='completed' AND o.order_date >= date('now','-3 months')
GROUP BY r.name ORDER BY total_orders DESC LIMIT 1

┌──────────────┬───────────────┐
│ name         │ total_orders  │
├──────────────┼───────────────┤
│ Jordan Blake │ 47            │
└──────────────┴───────────────┘

Answer: Jordan Blake closed the most orders this quarter with 47 completed orders, ahead of the next closest rep.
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
