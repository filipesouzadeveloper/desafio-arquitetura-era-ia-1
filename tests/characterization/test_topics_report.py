"""F3 — POST /reports/topics (na v1: síncrono, JSON).

Usa 2 dias (274 tickets, 2 lotes de chamada) para caber nos 30 s da borda:
o mês inteiro termina em 504 na v1 (ver "Diagnóstico da v1" no README).
"""
from conftest import snapshot, validation_errors


def test_relatorio_de_dois_dias(client):
    r = client.post("/reports/topics", json={"start": "2026-08-01", "end": "2026-08-02"})

    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    body = r.json()
    assert body == snapshot("topics_2026-08-01_2026-08-02.json")
    assert body["total_tickets"] == 274
    assert sum(t["count"] for t in body["topics"]) == 274


def test_periodo_invertido_e_recusado(client):
    r = client.post("/reports/topics", json={"start": "2026-08-31", "end": "2026-08-01"})

    assert r.status_code == 422
    assert r.json() == {"detail": "A data inicial é posterior à data final"}


def test_data_invalida_e_recusada(client):
    r = client.post("/reports/topics", json={"start": "ontem", "end": "2026-08-01"})

    assert r.status_code == 422
    assert validation_errors(r) == [("date_from_datetime_parsing", ["body", "start"])]
