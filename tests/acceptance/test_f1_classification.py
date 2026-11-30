"""F1 síncrona: resultado completo em até 3 s; com o primário travado, responde em até 15 s."""
import time

from conftest import LARGE_DOWN, TICKET, sequence

EXPECTED = {"ticket_id": "TK-00144", "category": "payment", "priority": "high"}


def test_resultado_completo_em_ate_3s(client, provider):
    start = time.monotonic()
    r = client.post("/tickets/classification", json=TICKET)
    elapsed = time.monotonic() - start

    assert r.status_code == 200
    assert r.json() == EXPECTED
    assert elapsed <= 3


def test_primario_em_timeout_responde_em_ate_15s(client, provider):
    provider.fail(("openai", "gpt-fake-large", "timeout"))

    start = time.monotonic()
    r = client.post("/tickets/classification", json=TICKET)
    elapsed = time.monotonic() - start

    assert r.status_code == 200
    assert r.json() == EXPECTED
    assert elapsed <= 15
    assert sequence(provider.calls("classify"))[-1] == ("claude-fake-large", 200)


def test_primario_em_500_usa_o_equivalente_do_outro_provider(client, provider):
    provider.fail(("openai", "gpt-fake-large", "error_500"))

    r = client.post("/tickets/classification", json=TICKET)

    assert r.status_code == 200
    assert r.json() == EXPECTED
    assert sequence(provider.calls("classify")) == [("gpt-fake-large", 500), ("gpt-fake-large", 500),
                                                    ("claude-fake-large", 200)]


def test_sem_large_responde_com_o_mini(client, provider):
    provider.fail(*LARGE_DOWN)

    r = client.post("/tickets/classification", json=TICKET)

    assert r.status_code == 200
    assert r.json() == EXPECTED
    assert sequence(provider.calls("classify"))[-1] == ("gpt-fake-mini", 200)
