import os
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from app.db import Database
from app.llm import BIAssistant

EXAMPLE_QUESTIONS = [
    "What was total revenue last month?",
    "Which instructor has the highest no-show rate?",
    "Show me the 5 most popular classes by attendance.",
    "How many active members joined in the last 90 days?",
    "Compare revenue across locations.",
]


def main():
    load_dotenv()
    console = Console()
    db_path = os.environ.get("DB_PATH", "data/wellness_studio.db")

    if not os.path.exists(db_path):
        console.print(f"[yellow]No database found at {db_path}. Run `python data/seed.py` first.[/yellow]")
        sys.exit(1)

    if "ANTHROPIC_API_KEY" not in os.environ:
        console.print("[red]ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.[/red]")
        sys.exit(1)

    db = Database(db_path)
    assistant = BIAssistant(db)

    console.print("[bold cyan]Natural Language BI Assistant[/bold cyan] -- wellness studio operations data")
    console.print("Try things like:")
    for q in EXAMPLE_QUESTIONS:
        console.print(f"  - {q}")
    console.print("Type 'exit' to quit.\n")

    while True:
        try:
            question = console.input("[bold green]ask>[/bold green] ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            continue
        if question.lower() in {"exit", "quit"}:
            break

        try:
            result = assistant.ask(question)
        except Exception as e:  # noqa: BLE001
            console.print(f"[red]Error: {e}[/red]")
            continue

        console.print(f"\n[dim]{result['reasoning']}[/dim]")
        console.print(f"[dim]SQL ({result['attempts']} attempt(s)):[/dim] [italic]{result['sql']}[/italic]\n")

        if result["rows"]:
            table = Table(show_header=True, header_style="bold magenta")
            for col in result["columns"]:
                table.add_column(col)
            for row in result["rows"][:20]:
                table.add_row(*[str(v) for v in row])
            console.print(table)
            if len(result["rows"]) > 20:
                console.print(f"[dim]...and {len(result['rows']) - 20} more row(s)[/dim]")

        console.print(Markdown(f"**Answer:** {result['answer']}"))
        console.print()

    db.close()


if __name__ == "__main__":
    main()
