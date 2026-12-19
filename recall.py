import json
from datetime import date, timedelta
from pathlib import Path

from rich.console import Console
from rich.table import Table

DB = Path(__file__).with_name("cards.json")
INTERVALS = [0, 1, 3, 7, 14]  # days until a card comes back, by box
console = Console()


def load():
    return json.loads(DB.read_text(encoding="utf-8")) if DB.exists() else []


def save(cards):
    DB.write_text(json.dumps(cards, indent=2), encoding="utf-8")


def add():
    q = input("Question: ").strip()
    a = input("Answer: ").strip()
    if q and a:
        cards = load()
        cards.append({"q": q, "a": a, "box": 0, "due": str(date.today())})
        save(cards)
        console.print("[green]Card added.[/green]")


def review():
    cards = load()
    due = [c for c in cards if c["due"] <= str(date.today())]
    if not due:
        console.print("[yellow]Nothing due today.[/yellow]")
        return
    for c in due:
        console.print(f"\n[bold cyan]Q:[/] {c['q']}")
        input("Press Enter to show the answer...")
        console.print(f"[bold yellow]A:[/] {c['a']}")
        ok = input("Did you remember? (y/n): ").strip().lower().startswith("y")
        c["box"] = min(c["box"] + 1, len(INTERVALS) - 1) if ok else 0
        c["due"] = str(date.today() + timedelta(days=INTERVALS[c["box"]]))
    save(cards)
    console.print("[green]Review done.[/green]")


def show_all():
    cards = load()
    table = Table("#", "Question", "Answer", "Box", "Due")
    for i, c in enumerate(cards, 1):
        table.add_row(str(i), c["q"], c["a"], str(c["box"] + 1), c["due"])
    console.print(table)


def delete():
    show_all()
    cards = load()
    try:
        n = int(input("Card number to delete: "))
        cards.pop(n - 1)
        save(cards)
        console.print("[red]Deleted.[/red]")
    except (ValueError, IndexError):
        console.print("Invalid number.")


def main():
    actions = {"1": add, "2": review, "3": show_all, "4": delete}
    while True:
        console.print("\n[bold]RECALL[/bold]  1) Add  2) Review  3) List  4) Delete  q) Quit")
        choice = input("> ").strip().lower()
        if choice == "q":
            break
        actions.get(choice, lambda: console.print("Pick 1-4 or q."))()


if __name__ == "__main__":
    main()
