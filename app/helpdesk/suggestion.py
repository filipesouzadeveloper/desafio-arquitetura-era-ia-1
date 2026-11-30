from .ports import LLMGateway
from .schemas import ReplySuggestion, TicketInput


class ReplySuggester:
    def __init__(self, gateway: LLMGateway, capability: str, timeout: float):
        self._gateway = gateway
        self._capability = capability
        self._timeout = timeout

    def suggest(self, ticket: TicketInput) -> ReplySuggestion:
        text = self._gateway.complete(self._capability, "suggest", ticket.text, self._timeout)
        return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
