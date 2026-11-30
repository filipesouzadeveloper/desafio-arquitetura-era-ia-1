from datetime import date
from typing import Protocol


class GatewayUnavailable(Exception):
    """Nenhum destino da capacidade respondeu (primário, fallbacks) dentro do orçamento."""


class LLMGateway(Protocol):
    """Contrato da aplicação com o AI Gateway: pede uma capacidade lógica, não um modelo."""

    def complete(self, capability: str, task: str, content: str, timeout: float) -> str:
        """Executa a tarefa na capacidade lógica e devolve o texto gerado.

        Levanta GatewayUnavailable se o gateway não conseguir responder em `timeout` segundos.
        """
        ...


class TicketSource(Protocol):
    """Fonte dos tickets do helpdesk."""

    def in_period(self, start: date, end: date) -> list[dict]:
        """Tickets criados entre start e end (inclusive), na ordem da fonte."""
        ...
