import json
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass

from fastapi import HTTPException

from .ports import GatewayUnavailable, LLMGateway, TicketSource
from .schemas import PeriodInput, ReportStatus, Topic, TopicsReport


class TopicsReporter:
    """F3: temas dos tickets de um período, em lotes (o período não cabe numa chamada)."""

    def __init__(self, gateway: LLMGateway, capability: str, tickets: TicketSource, tickets_per_call: int,
                 timeout: float, max_parallel_calls: int):
        self._gateway = gateway
        self._capability = capability
        self._tickets = tickets
        self._tickets_per_call = tickets_per_call
        self._timeout = timeout
        self._max_parallel_calls = max_parallel_calls

    def validate(self, period: PeriodInput) -> None:
        if period.start > period.end:
            raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    def count(self, period: PeriodInput) -> int:
        return len(self._tickets.in_period(period.start, period.end))

    def topics(self, period: PeriodInput, on_progress: Callable[[int], None] = lambda done: None) -> TopicsReport:
        """Gera o relatório. Lotes em paralelo (limitado); na primeira falha, desiste do resto."""
        self.validate(period)
        selected = self._tickets.in_period(period.start, period.end)
        batches = [selected[i:i + self._tickets_per_call] for i in range(0, len(selected), self._tickets_per_call)]

        answers: list[dict | None] = [None] * len(batches)
        done_tickets = 0
        progress_lock = threading.Lock()

        def run(index: int) -> None:
            nonlocal done_tickets
            content = "\n".join(f"[{t['id']}] {t['text']}" for t in batches[index])
            answers[index] = json.loads(self._gateway.complete(self._capability, "topics", content, self._timeout))
            with progress_lock:
                done_tickets += len(batches[index])
                on_progress(done_tickets)

        pool = ThreadPoolExecutor(max_workers=self._max_parallel_calls)
        try:
            futures = [pool.submit(run, i) for i in range(len(batches))]
            finished, _ = wait(futures, return_when=FIRST_EXCEPTION)
            for future in finished:
                future.result()  # propaga a primeira falha
        finally:
            # Lotes ainda não iniciados são cancelados: ninguém vai usar o resultado.
            pool.shutdown(wait=False, cancel_futures=True)

        # Agrega na ordem dos lotes, como na versão sequencial: mesmo resultado, mesmos exemplos.
        totals: dict[str, dict] = {}
        for answer in answers:
            for item in answer["topics"]:
                current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
                current["count"] += item["count"]
                current["examples"] = (current["examples"] + item["examples"])[:3]

        items = [Topic(topic=name, **data) for name, data in totals.items()]
        items.sort(key=lambda t: (-t.count, t.topic))
        return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)


@dataclass
class _Job:
    period: PeriodInput
    total: int
    created: float
    state: str = "pending"
    processed: int = 0
    reason: str | None = None
    result: TopicsReport | None = None


class TopicsReportJobs:
    """Asynchronous Request-Reply da F3: aceita o pedido, processa em segundo plano e guarda
    o estado em memória (sobreviver a um reinício da aplicação está fora de escopo)."""

    def __init__(self, reporter: TopicsReporter, deadline_seconds: float):
        self._reporter = reporter
        self._deadline = deadline_seconds
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.Lock()

    def submit(self, period: PeriodInput) -> str:
        self._reporter.validate(period)
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = _Job(period=period, total=self._reporter.count(period), created=time.monotonic())
        threading.Thread(target=self._run, args=(job_id,), daemon=True, name=f"report-{job_id}").start()
        return job_id

    def status(self, job_id: str) -> ReportStatus | None:
        job = self._get(job_id)
        if job is None:
            return None
        return ReportStatus(state=job.state, progress=f"{job.processed}/{job.total}", reason=job.reason)

    def result(self, job_id: str) -> TopicsReport | None:
        job = self._get(job_id)
        return job.result if job else None

    def _get(self, job_id: str) -> _Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            # Rede de segurança: nenhuma tarefa fica presa em running além do prazo.
            if job and job.state in ("pending", "running") and time.monotonic() - job.created > self._deadline:
                job.state, job.reason = "failed", f"A geração excedeu o prazo de {self._deadline:g} s"
            return job

    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job.state == "failed":  # já expirou pelo prazo: não volta atrás
                return
            for name, value in fields.items():
                setattr(job, name, value)

    def _run(self, job_id: str) -> None:
        job = self._jobs[job_id]
        self._update(job_id, state="running")
        try:
            report = self._reporter.topics(job.period, on_progress=lambda done: self._update(job_id, processed=done))
        except GatewayUnavailable as exc:
            self._update(job_id, state="failed", reason=str(exc))
        except Exception as exc:  # qualquer falha vira estado visível, nunca running eterno
            self._update(job_id, state="failed", reason=f"Erro inesperado ao gerar o relatório: {exc}")
        else:
            self._update(job_id, state="done", result=report)
