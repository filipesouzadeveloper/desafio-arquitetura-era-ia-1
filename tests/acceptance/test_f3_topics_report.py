"""F3 assíncrona (Asynchronous Request-Reply)."""
import time

from collections import Counter

from conftest import ALL_DOWN, LARGE_DOWN, wait_report

TWO_DAYS = {"start": "2026-08-01", "end": "2026-08-02"}  # 274 tickets, 2 lotes


def request_month(client):
    start = time.monotonic()
    r = client.post("/reports/topics", json={"start": "2026-08-01", "end": "2026-08-31"})
    return r, time.monotonic() - start


def test_mes_inteiro_aceito_em_ate_1s_e_relatorio_completo_depois(client, provider):
    r, elapsed = request_month(client)

    assert r.status_code == 202
    assert elapsed <= 1
    assert r.headers["location"].startswith("/reports/topics/status/")
    assert int(r.headers["retry-after"]) > 0

    running = client.get(r.headers["location"])
    assert running.status_code == 200
    assert running.json()["state"] in ("pending", "running")
    assert running.json()["progress"].endswith("/5000")

    status, _ = wait_report(client, r.headers["location"], limit_seconds=240)
    assert status.status_code == 303
    report = client.get(status.headers["location"])
    assert report.status_code == 200
    body = report.json()
    assert body["start"] == "2026-08-01" and body["end"] == "2026-08-31"
    assert body["total_tickets"] == 5000
    assert sum(t["count"] for t in body["topics"]) == 5000
    topics_calls = [c for c in provider.calls("topics") if c["status"] == 200]
    assert len(topics_calls) == 34  # 5.000 tickets em lotes de 150


def test_providers_fora_do_ar_chega_a_failed_com_motivo_em_ate_60s(client, provider):
    provider.fail(*ALL_DOWN)
    r, _ = request_month(client)

    status, elapsed = wait_report(client, r.headers["location"], limit_seconds=60)

    assert status.status_code == 200
    assert status.json()["state"] == "failed"
    assert status.json()["reason"]
    assert elapsed <= 60
    # Lotes que já estavam em andamento terminam as tentativas (os não iniciados são
    # cancelados): espera esvaziar para não contaminar o registro do próximo teste.
    provider.wait_idle()


def report_of(client, period):
    r = client.post("/reports/topics", json=period)
    assert r.status_code == 202
    status, _ = wait_report(client, r.headers["location"], limit_seconds=120)
    assert status.status_code == 303
    report = client.get(status.headers["location"])
    assert report.status_code == 200
    return report.json()


def test_primario_em_500_cada_lote_usa_o_equivalente_do_outro_provider(client, provider):
    provider.fail(("anthropic", "claude-fake-large", "error_500"))

    body = report_of(client, TWO_DAYS)

    assert body["total_tickets"] == 274
    # por lote: no máximo 2 tentativas no primário, depois sucesso no outro provider
    calls = Counter((c["model"], c["status"]) for c in provider.calls("topics"))
    assert calls == {("claude-fake-large", 500): 4, ("gpt-fake-large", 200): 2}


def test_sem_large_o_relatorio_sai_completo_com_o_mini(client, provider):
    provider.fail(*LARGE_DOWN)

    body = report_of(client, TWO_DAYS)

    assert body["total_tickets"] == 274
    assert sum(t["count"] for t in body["topics"]) == 274
    calls = Counter((c["model"], c["status"]) for c in provider.calls("topics"))
    assert calls == {("claude-fake-large", 500): 4, ("gpt-fake-large", 500): 4, ("claude-fake-mini", 200): 2}


def test_relatorio_desconhecido(client, provider):
    assert client.get("/reports/topics/status/naoexiste").status_code == 404
    assert client.get("/reports/topics/naoexiste").status_code == 404
