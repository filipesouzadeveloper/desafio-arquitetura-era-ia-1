"""F2 — POST /tickets/reply-suggestion.

Contrato da main: streaming (SSE). O texto entregue aos poucos é o mesmo que a v1 devolvia
inteiro no JSON (snapshot gravado na v1-coupled). Nas tags v1-coupled e v2-decoupled, este
arquivo fixa o contrato antigo (síncrono, JSON).
"""
import json

from conftest import snapshot, validation_errors


def test_sugere_resposta_em_streaming(client, tickets):
    with client.stream("POST", "/tickets/reply-suggestion",
                       json={"ticket_id": "TK-00002", "text": tickets["TK-00002"]["text"]}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        lines = [line for line in r.iter_lines() if line]

    chunks = [json.loads(line[6:])["chunk"] for line in lines[:-2]]
    assert all(line.startswith("data: ") for line in lines[:-2])
    assert lines[-2:] == ["event: end", 'data: {"ticket_id": "TK-00002"}']
    assert "".join(chunks) == snapshot("reply_suggestion_TK-00002.json")["suggestion"]


def test_ticket_id_ausente_e_recusado(client):
    r = client.post("/tickets/reply-suggestion", json={"text": "oi"})

    assert r.status_code == 422
    assert validation_errors(r) == [("missing", ["body", "ticket_id"])]
