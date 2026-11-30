"""Testes de caracterização: fixam o comportamento observado da v1-coupled pela borda.

Rodam contra a aplicação no compose (padrão: http://localhost:8000) e usam o
provider simulado (padrão: http://localhost:8090) só para voltar ao modo normal.
"""
import json
import os
from pathlib import Path

import httpx
import pytest

HELPDESK_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
SNAPSHOTS = Path(__file__).parent / "snapshots"
TICKETS_FILE = Path(__file__).resolve().parents[2] / "data" / "tickets.jsonl"


@pytest.fixture(scope="session", autouse=True)
def provider_normal():
    httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10).raise_for_status()


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=HELPDESK_URL, timeout=60) as c:
        yield c


@pytest.fixture(scope="session")
def tickets():
    with TICKETS_FILE.open(encoding="utf-8") as f:
        return {t["id"]: t for t in map(json.loads, f)}


def snapshot(name: str):
    return json.loads((SNAPSHOTS / name).read_text(encoding="utf-8"))


def validation_errors(response):
    """Resumo estável dos erros de validação do FastAPI: (tipo, campo)."""
    return [(e["type"], e["loc"]) for e in response.json()["detail"]]
