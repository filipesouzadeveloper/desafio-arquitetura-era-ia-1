"""Testes de aceitação da main: requisitos de experiência e cenários de falha, medidos pela
borda (HELPDESK_URL, padrão http://localhost:8000) e conferidos em /admin/calls do provider."""
import json
import os
import time

import httpx
import pytest

HELPDESK_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")

TICKET = {"ticket_id": "TK-00144",
          "text": "Fui cobrado duas vezes no cartão pelo pedido #480180, é uma cobrança duplicada."}

LARGE_DOWN = [("openai", "gpt-fake-large", "error_500"), ("anthropic", "claude-fake-large", "error_500")]
ALL_DOWN = [("openai", None, "error_500"), ("anthropic", None, "error_500")]


class Provider:
    def reset(self):
        httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10).raise_for_status()

    def fail(self, *failures):
        for provider, model, mode in failures:
            body = {"provider": provider, "mode": mode} | ({"model": model} if model else {})
            httpx.post(f"{PROVIDER_URL}/admin/failures", json=body, timeout=10).raise_for_status()

    def wait_idle(self, stable_seconds=3, limit_seconds=60):
        """Espera o registro parar de crescer e não ter chamada em andamento (duration_ms nulo)."""
        last, stable_since, start = None, time.monotonic(), time.monotonic()
        while time.monotonic() - start < limit_seconds:
            calls = self.calls()
            snapshot = (len(calls), sum(c["duration_ms"] is None for c in calls))
            if snapshot != last:
                last, stable_since = snapshot, time.monotonic()
            elif snapshot[1] == 0 and time.monotonic() - stable_since >= stable_seconds:
                return
            time.sleep(0.5)

    def calls(self, task=None):
        """Chamadas recebidas, da mais antiga para a mais recente."""
        calls = httpx.get(f"{PROVIDER_URL}/admin/calls?last=500", timeout=10).json()[::-1]
        return [c for c in calls if task is None or c["task"] == task]


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=HELPDESK_URL, timeout=120, follow_redirects=False) as c:
        yield c


@pytest.fixture
def provider():
    """Provider em modo normal e com o registro limpo antes e depois de cada teste."""
    p = Provider()
    p.reset()
    yield p
    p.reset()


def sequence(calls):
    return [(c["model"], c["status"]) for c in calls]


def read_sse(response, sent_at):
    """Lê um stream SSE: devolve [(evento, dados, segundos desde o envio da requisição)]."""
    events, event, start = [], None, sent_at
    for line in response.iter_lines():
        if line.startswith("event: "):
            event = line[len("event: "):]
        elif line.startswith("data: "):
            events.append((event or "message", json.loads(line[len("data: "):]), time.monotonic() - start))
            event = None
    return events


def wait_report(client, location, limit_seconds):
    """Consulta a URL de status até sair de pending/running; devolve (resposta, segundos)."""
    start = time.monotonic()
    while True:
        r = client.get(location)
        elapsed = time.monotonic() - start
        if r.status_code != 200 or r.json()["state"] not in ("pending", "running") or elapsed > limit_seconds:
            return r, elapsed
        time.sleep(1)
