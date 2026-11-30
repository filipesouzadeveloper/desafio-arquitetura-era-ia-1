"""F3 — POST /reports/topics.

Contrato da main: Asynchronous Request-Reply (202 + Location; status 200/303; resultado).
O relatório final é o mesmo que a v1 devolvia de forma síncrona (snapshot gravado na
v1-coupled). Nas tags v1-coupled e v2-decoupled, este arquivo fixa o contrato antigo.
"""
import time

from conftest import snapshot, validation_errors


def test_relatorio_de_dois_dias(client):
    r = client.post("/reports/topics", json={"start": "2026-08-01", "end": "2026-08-02"})
    assert r.status_code == 202
    location = r.headers["location"]

    deadline = time.monotonic() + 60
    status = client.get(location)
    while status.status_code == 200 and time.monotonic() < deadline:
        assert status.json()["state"] in ("pending", "running")
        time.sleep(1)
        status = client.get(location)
    assert status.status_code == 303

    result = client.get(status.headers["location"])
    assert result.status_code == 200
    assert result.headers["content-type"] == "application/json"
    body = result.json()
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
