"""F4 — POST /tickets/extraction (síncrono, JSON)."""
import pytest

from conftest import validation_errors

CASES = [
    # nota fiscal 530720 no texto: o pedido certo é #605065
    ("TK-00002", "#605065", None),
    ("TK-00144", "#480180", None),
    ("TK-00019", "#296243", None),  # formato "pedido nº 296243"
    ("TK-00310", "#470453", "air fryer"),
    ("TK-00040", None, "smartwatch"),  # cita pedido sem número
    ("TK-00007", None, "notebook 14 polegadas"),
    ("TK-00022", None, None),
]


@pytest.mark.parametrize("ticket_id,order_number,product", CASES)
def test_extrai_dados_do_pedido(client, tickets, ticket_id, order_number, product):
    r = client.post("/tickets/extraction", json={"ticket_id": ticket_id, "text": tickets[ticket_id]["text"]})

    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.json() == {"ticket_id": ticket_id, "order_number": order_number, "product": product}


def test_texto_ausente_e_recusado(client):
    r = client.post("/tickets/extraction", json={"ticket_id": "TK-1"})

    assert r.status_code == 422
    assert validation_errors(r) == [("missing", ["body", "text"])]
