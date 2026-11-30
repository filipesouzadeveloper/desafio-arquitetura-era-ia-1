"""F2 em streaming (SSE): primeiro trecho em até 1,5 s e antes da metade do tempo total."""
import time

from conftest import LARGE_DOWN, TICKET, read_sse, sequence


def stream(client):
    sent_at = time.monotonic()
    with client.stream("POST", "/tickets/reply-suggestion", json=TICKET) as r:
        return r.status_code, r.headers.get("content-type", ""), read_sse(r, sent_at)


def test_primeiro_trecho_rapido_e_texto_continua_ate_completar(client, provider):
    status, content_type, events = stream(client)

    assert status == 200
    assert content_type.startswith("text/event-stream")
    chunks = [e for e in events if e[0] == "message"]
    first_at, total = chunks[0][2], events[-1][2]
    assert first_at <= 1.5
    assert first_at < total / 2
    assert len(chunks) > 100  # chega aos poucos, não em bloco
    assert events[-1][:2] == ("end", {"ticket_id": "TK-00144"})
    text = "".join(e[1]["chunk"] for e in chunks)
    assert text.startswith("Olá! Entendo a sua preocupação com o pagamento")


def test_erro_no_meio_do_stream_vira_evento_error(client, provider):
    provider.fail(("anthropic", "claude-fake-large", "midstream_error"))

    status, _, events = stream(client)

    assert status == 200
    assert any(e[0] == "message" for e in events)
    assert events[-1][:2] == ("error", {"ticket_id": "TK-00144", "message": "A geração foi interrompida"})
    assert not any(e[0] == "end" for e in events)


def test_primario_em_500_transmite_pelo_outro_provider(client, provider):
    provider.fail(("anthropic", "claude-fake-large", "error_500"))

    status, _, events = stream(client)

    assert status == 200
    assert events[-1][0] == "end"
    assert sequence(provider.calls("suggest")) == [("claude-fake-large", 500), ("claude-fake-large", 500),
                                                   ("gpt-fake-large", 200)]


def test_sem_large_transmite_a_sugestao_do_mini(client, provider):
    provider.fail(*LARGE_DOWN)

    status, _, events = stream(client)

    assert status == 200
    assert events[-1][0] == "end"
    assert sequence(provider.calls("suggest"))[-1] == ("claude-fake-mini", 200)
