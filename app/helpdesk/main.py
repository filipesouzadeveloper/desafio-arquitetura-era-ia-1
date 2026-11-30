import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .adapters.gateway import GatewayClient
from .adapters.tickets_file import TicketsFile
from .classification import Classifier
from .extraction import OrderExtractor
from .ports import GatewayUnavailable
from .report import TopicsReporter
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)
from .suggestion import ReplySuggester

# Ponto de composição: o único lugar que lê o ambiente e conhece os adaptadores concretos.
# A aplicação pede capacidades lógicas; o modelo físico por trás de cada uma é do gateway.
gateway = GatewayClient(
    base_url=os.environ["GATEWAY_URL"],
    api_key=os.environ["GATEWAY_API_KEY"],
    max_output_tokens=2000,
)
tickets = TicketsFile(os.environ.get("TICKETS_FILE", "/data/tickets.jsonl"))

# Orçamento de latência por feature (timeout explícito na chamada ao gateway). F1 e F4 são
# síncronas: respondem (via fallback do gateway) ou falham explicitamente em até 15 s
# (13 s de orçamento + folga para a borda).
classifier = Classifier(gateway, capability="helpdesk-classify", timeout=13)
extractor = OrderExtractor(gateway, capability="helpdesk-extract", timeout=13)
suggester = ReplySuggester(gateway, capability="helpdesk-suggest", timeout=60)
reporter = TopicsReporter(gateway, capability="helpdesk-topics", tickets=tickets, tickets_per_call=150,
                          timeout=60)

app = FastAPI(title="Helpdesk")


@app.exception_handler(GatewayUnavailable)
def gateway_unavailable(request: Request, exc: GatewayUnavailable) -> JSONResponse:
    # Falha explícita: nenhum destino permitido para a capacidade respondeu.
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggester.suggest(ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extractor.extract(ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return reporter.topics(period)
