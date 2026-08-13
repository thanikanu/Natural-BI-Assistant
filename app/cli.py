import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from app.db import Database
from app.llm import BIAssistant

EXAMPLE_QUESTIONS = [
    "What was total revenue last month?",
    "Which sales rep closed the most orders?",
    "Show me the 5 best-selling products by revenue.",
    "How many active customers signed up in the last 90 days?",
    "Compare revenue across regions.",
]

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def choose_database(console: Console) -> str:
    db_files = sorted(DATA_DIR.glob("*.db"))
    if not db_files:
        console.print(f"[yellow]No .db files found in {DATA_DIR}. Run `python data/seed.py` first.[/yellow]")
        sys.exit(1)

    console.print("[bold]Available databases:[/bold]")
    for i, path in enumerate(db_files, start=1):
        console.print(f"  {i}. {path.name}")

    while True:
        choice = console.input("[bold green]Select a database (number or name):[/bold green] ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(db_files):
            return str(db_files[int(choice) - 1])
        matches = [p for p in db_files if choice in (p.name, p.stem)]
        if matches:
            return str(matches[0])
        console.print("[red]Not a valid choice, try again.[/red]")


def main():
    load_dotenv()
    console = Console()

    if "ANTHROPIC_API_KEY" not in os.environ:
        console.print("[red]ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.[/red]")
        sys.exit(1)

    db_path = choose_database(console)
    db = Database(db_path)
    assistant = BIAssistant(db)

    console.print("[bold cyan]Natural Language BI Assistant[/bold cyan] -- sales operations data")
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
