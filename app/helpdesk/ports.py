from collections.abc import Iterator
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

    def stream(self, capability: str, task: str, content: str, timeout: float) -> Iterator[str]:
        """Executa a tarefa entregando o texto aos poucos, trecho a trecho.

        Levanta GatewayUnavailable antes do primeiro trecho (nenhum destino respondeu) ou
        durante a iteração (a geração foi interrompida no meio).
        """
        ...


class TicketSource(Protocol):
    """Fonte dos tickets do helpdesk."""

    def in_period(self, start: date, end: date) -> list[dict]:
        """Tickets criados entre start e end (inclusive), na ordem da fonte."""
        ...
