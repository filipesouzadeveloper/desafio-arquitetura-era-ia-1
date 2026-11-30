import json
from datetime import date, datetime

from ..ports import TicketSource


class TicketsFile(TicketSource):
    """Lê os tickets de um arquivo JSON Lines (um ticket por linha)."""

    def __init__(self, path: str):
        self._path = path

    def in_period(self, start: date, end: date) -> list[dict]:
        selected = []
        with open(self._path, encoding="utf-8") as file:
            for line in file:
                ticket = json.loads(line)
                day = datetime.fromisoformat(ticket["created_at"]).date()
                if start <= day <= end:
                    selected.append(ticket)
        return selected
