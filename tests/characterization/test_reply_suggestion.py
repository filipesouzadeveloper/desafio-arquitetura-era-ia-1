"""F2 — POST /tickets/reply-suggestion (na v1: síncrono, JSON com o texto completo)."""
from conftest import snapshot, validation_errors


def test_sugere_resposta_completa(client, tickets):
    r = client.post("/tickets/reply-suggestion", json={"ticket_id": "TK-00002", "text": tickets["TK-00002"]["text"]})

    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.json() == snapshot("reply_suggestion_TK-00002.json")


def test_ticket_id_ausente_e_recusado(client):
    r = client.post("/tickets/reply-suggestion", json={"text": "oi"})

    assert r.status_code == 422
    assert validation_errors(r) == [("missing", ["body", "ticket_id"])]
