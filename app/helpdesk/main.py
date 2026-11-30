import json
import os
from collections.abc import Iterator
from itertools import chain

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from .adapters.gateway import GatewayClient
from .adapters.tickets_file import TicketsFile
from .classification import Classifier
from .extraction import OrderExtractor
from .ports import GatewayUnavailable
from .report import TopicsReporter, TopicsReportJobs
from .schemas import Classification, OrderData, PeriodInput, ReportStatus, TicketInput, TopicsReport
from .suggestion import ReplySuggester

# Ponto de composição: o único lugar que lê o ambiente e conhece os adaptadores concretos.
# A aplicação pede capacidades lógicas; o modelo físico por trás de cada uma é do gateway.
gateway = GatewayClient(
    base_url=os.environ["GATEWAY_URL"],
    api_key=os.environ["GATEWAY_API_KEY"],
    max_output_tokens=2000,
)
tickets = TicketsFile(os.environ.get("TICKETS_FILE", "/data/tickets.jsonl"))

# Modo de execução e orçamento de latência por feature (ADR de execução):
# F1 e F4 síncronas: respondem (via fallback do gateway) ou falham explicitamente em até 15 s
# (13 s de orçamento + folga para a borda).
classifier = Classifier(gateway, capability="helpdesk-classify", timeout=13)
extractor = OrderExtractor(gateway, capability="helpdesk-extract", timeout=13)
# F2 streaming: no máximo 10 s de espera por trecho (o gateway troca de destino aos 5 s).
suggester = ReplySuggester(gateway, capability="helpdesk-suggest", timeout=10)
# F3 assíncrona: lotes em paralelo; cada lote resolve (ou falha) em até 50 s no gateway.
reporter = TopicsReporter(gateway, capability="helpdesk-topics", tickets=tickets, tickets_per_call=150,
                          timeout=50, max_parallel_calls=8)
report_jobs = TopicsReportJobs(reporter, deadline_seconds=300)

app = FastAPI(title="Helpdesk")


@app.exception_handler(GatewayUnavailable)
def gateway_unavailable(request: Request, exc: GatewayUnavailable) -> JSONResponse:
    # Falha explícita: nenhum destino permitido para a capacidade respondeu.
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health")
def health():
    return {"status": "ok"}


# F1: síncrono
@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


# F2: streaming (Server-Sent Events)
def _sse(event: str | None, data: dict) -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _suggestion_events(ticket_id: str, chunks: Iterator[str]) -> Iterator[str]:
    try:
        for chunk in chunks:
            yield _sse(None, {"chunk": chunk})
    except GatewayUnavailable:
        # O status 200 já foi enviado: o erro vai como evento, e o stream termina.
        yield _sse("error", {"ticket_id": ticket_id, "message": "A geração foi interrompida"})
        return
    yield _sse("end", {"ticket_id": ticket_id})


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    chunks = suggester.stream(ticket)
    # Espera o primeiro trecho antes de responder: se nenhum destino do gateway responder,
    # ainda dá para devolver um 503 normal em vez de um stream vazio.
    first = next(chunks, None)
    events = _suggestion_events(ticket.ticket_id, chain([first] if first else [], chunks))
    return StreamingResponse(events, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# F4: síncrono
@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extractor.extract(ticket)


# F3: Asynchronous Request-Reply
@app.post("/reports/topics", status_code=202)
def request_topics_report(period: PeriodInput) -> Response:
    job_id = report_jobs.submit(period)
    return JSONResponse(status_code=202, content={"id": job_id, "state": "pending"},
                        headers={"Location": f"/reports/topics/status/{job_id}", "Retry-After": "5"})


@app.get("/reports/topics/status/{job_id}", response_model=ReportStatus)
def topics_report_status(job_id: str):
    status = report_jobs.status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    if status.state == "done":
        return RedirectResponse(f"/reports/topics/{job_id}", status_code=303)
    return JSONResponse(content=status.model_dump(exclude_none=True), headers={"Retry-After": "5"})


@app.get("/reports/topics/{job_id}")
def topics_report_result(job_id: str) -> TopicsReport:
    status = report_jobs.status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    if status.state != "done":
        raise HTTPException(status_code=409, detail=f"O relatório ainda não está pronto (estado: {status.state})")
    return report_jobs.result(job_id)
