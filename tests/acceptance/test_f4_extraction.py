"""F4 síncrona e sem fallback com modelo fraco: sem large, falha explicitamente."""
import time

from conftest import ALL_DOWN, LARGE_DOWN, TICKET, sequence


def test_primario_em_500_usa_o_equivalente_do_outro_provider(client, provider):
    provider.fail(("openai", "gpt-fake-large", "error_500"))

    r = client.post("/tickets/extraction", json=TICKET)

    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00144", "order_number": "#480180", "product": None}
    assert sequence(provider.calls("extract")) == [("gpt-fake-large", 500), ("gpt-fake-large", 500),
                                                   ("claude-fake-large", 200)]


def test_sem_large_falha_explicitamente_sem_chamar_o_mini(client, provider):
    provider.fail(*LARGE_DOWN)

    start = time.monotonic()
    r = client.post("/tickets/extraction", json=TICKET)
    elapsed = time.monotonic() - start

    assert r.status_code == 503
    assert "helpdesk-extract" in r.json()["detail"]
    assert elapsed <= 15
    assert {c["model"] for c in provider.calls("extract")} == {"gpt-fake-large", "claude-fake-large"}


def test_primario_em_timeout_responde_em_ate_15s(client, provider):
    provider.fail(("openai", "gpt-fake-large", "timeout"))

    start = time.monotonic()
    r = client.post("/tickets/extraction", json=TICKET)

    assert r.status_code == 200
    assert time.monotonic() - start <= 15


def test_providers_fora_do_ar_respondem_503_com_motivo(client, provider):
    provider.fail(*ALL_DOWN)

    start = time.monotonic()
    r = client.post("/tickets/extraction", json=TICKET)

    assert r.status_code == 503
    assert r.json()["detail"]
    assert time.monotonic() - start <= 15
