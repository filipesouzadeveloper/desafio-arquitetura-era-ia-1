"""F1 — POST /tickets/classification (síncrono, JSON)."""
import pytest

from conftest import validation_errors

CASES = [
    ("TK-00144", "payment", "high"),
    ("TK-00022", "exchange_return", "medium"),
    ("TK-00019", "delivery", "low"),
    ("TK-00004", "other", "medium"),
    ("TK-00018", "product_defect", "medium"),
]


@pytest.mark.parametrize("ticket_id,category,priority", CASES)
def test_classifica_ticket(client, tickets, ticket_id, category, priority):
    r = client.post("/tickets/classification", json={"ticket_id": ticket_id, "text": tickets[ticket_id]["text"]})

    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.json() == {"ticket_id": ticket_id, "category": category, "priority": priority}


def test_exemplo_do_enunciado(client):
    r = client.post("/tickets/classification",
                    json={"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})

    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}


def test_texto_vazio_e_recusado(client):
    r = client.post("/tickets/classification", json={"ticket_id": "TK-1", "text": ""})

    assert r.status_code == 422
    assert validation_errors(r) == [("string_too_short", ["body", "text"])]
