from collections.abc import Iterator

from .ports import LLMGateway
from .schemas import TicketInput


class ReplySuggester:
    """F2: o atendente lê e edita assim que o texto aparece, então a sugestão é entregue aos poucos."""

    def __init__(self, gateway: LLMGateway, capability: str, timeout: float):
        self._gateway = gateway
        self._capability = capability
        self._timeout = timeout

    def stream(self, ticket: TicketInput) -> Iterator[str]:
        return self._gateway.stream(self._capability, "suggest", ticket.text, self._timeout)
