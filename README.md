# Helpdesk com IA: da integração frágil à arquitetura resiliente

> Fork de [devfullcycle/desafio-arquitetura-era-ia-1](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1). O enunciado completo continua no repositório base.

## Visão geral

_Em construção: preenchida ao final da evolução (main)._

## Diagnóstico da v1

Ambiente: `cp .env.example .env && docker compose up -d --build --wait`, aplicação exatamente como recebida (`app/` do repositório base). Todas as chamadas às features passam pela borda (`localhost:8000`). Antes de cada cenário: `curl -s -X POST localhost:8090/admin/reset`.

Valores padrão dos SDKs instalados na imagem (medidos com `docker compose exec app python -c "from openai._constants import DEFAULT_TIMEOUT, DEFAULT_MAX_RETRIES; print(DEFAULT_TIMEOUT, DEFAULT_MAX_RETRIES)"`, idem para `anthropic`):

| SDK | Versão | Timeout padrão | Retries padrão |
|---|---|---|---|
| openai | 3.19.0 | connect 5 s, read/write/pool **600 s** | **2** |
| anthropic | 1.8.0 | connect 5 s, read/write/pool **600 s** | **2** |

A borda (`edge/nginx.conf`) encerra com **504** quando o upstream fica **30 s** sem enviar nenhum byte (`proxy_read_timeout 30s`). O timeout dos SDKs (600 s) é 20 vezes maior que a paciência da borda: na cadeia de proxies, quem decide é sempre a borda.

> No Windows (Git Bash), o curl pode enviar os acentos do JSON numa codificação que o FastAPI recusa com `400 There was an error parsing the body`. Use WSL/Linux/macOS, ou textos sem acento nos comandos.

### Dor 1: o relatório do mês nunca chega

```bash
curl -s -w "\nstatus=%{http_code} tempo=%{time_total}s\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# nos minutos seguintes:
curl -s "localhost:8090/admin/calls?last=100"
```

**Observado**
- `504 Gateway Time-out` da borda em **30,04 s**.
- Até o 504, `/admin/calls` tinha 4 chamadas `anthropic / claude-fake-large / topics`. Depois do 504, o registro **continuou crescendo**: 5 chamadas em +15 s, 7 em +30 s, 8 em +45 s e 10 em +60 s, todas com status 200.
- Em 60 s, foram consumidos 66.551 tokens de entrada e 3.214 de saída, sem ninguém para receber o resultado.
- Cada lote de 150 tickets leva cerca de 9,8 s no `claude-fake-large`. O mês tem 5.000 tickets, ou seja, 34 lotes: cerca de **5,5 min** em sequência. Projeção: cerca de 226 mil tokens de entrada e 12 mil de saída, aproximadamente US$ 0,86 pela tabela de preços, pagos por um relatório que nunca é entregue.

**Causa em `app/`**
- `app/helpdesk/report.py:15-18`: um laço **sequencial** chama `llm.call_anthropic` lote a lote, dentro da própria requisição HTTP. O tempo total (cerca de 5,5 min) passa muito dos 30 s da borda.
- `app/helpdesk/main.py:30-32`: a rota `POST /reports/topics` é síncrona (`def`) e só responde no fim. Como o FastAPI executa o handler numa thread do pool, o 504 da borda **não cancela** o trabalho: a thread segue até o último lote ("desistir não é cancelar").

### Dor 2: o atendente olha uma tela parada esperando a sugestão

```bash
curl -s -o /dev/null -w "status=%{http_code} primeiro_byte=%{time_starttransfer}s total=%{time_total}s\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=1"
```

**Observado**
- `200`, com o **primeiro byte em 15,98 s** e o total também em 15,98 s: nada chega à tela antes do texto inteiro (2.512 caracteres).
- `/admin/calls`: 1 chamada `anthropic / claude-fake-large / suggest`, `stream: false`, 606 tokens de saída, `duration_ms: 15951`. O provider gera a 40 tokens/s, e a aplicação espera a geração completa antes de responder.

**Causa em `app/`**
- `app/helpdesk/llm.py:20-26` (`call_anthropic`): `messages.create` é chamado **sem streaming** e devolve só o texto completo.
- `app/helpdesk/suggestion.py:6` e `app/helpdesk/main.py:20-22`: a feature e a rota devolvem um JSON único (`ReplySuggestion`), sem forma de entregar o texto aos poucos. Com uma resposta mais longa ou um provider em `slow`, os mesmos 30 s da borda viram 504.

### Dor 3: um provider fora do ar ou travado derruba parte do helpdesk

**3a. Provider fora do ar (`error_500`)**

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "error_500"}'
# chamar as 4 features pela borda (corpos acima; F3 com {"start":"2026-08-01","end":"2026-08-01"})
curl -s "localhost:8090/admin/calls?last=20"
```

| Feature | Provider | Resultado pela borda |
|---|---|---|
| F1 classification | openai | `200` em 1,12 s |
| F4 extraction | openai | `200` em 1,09 s |
| F2 reply-suggestion | anthropic | **`500 Internal Server Error`** em 1,28 s |
| F3 topics (1 dia) | anthropic | **`500 Internal Server Error`** em 1,48 s |

Em `/admin/calls`, cada requisição de F2 e de F3 gerou **3 chamadas** `anthropic / claude-fake-large`, todas com status 500: a tentativa original mais os 2 retries padrão do SDK. Não existe nenhuma tentativa em outro provider, apesar de o `gpt-fake-large` ser equivalente e estar saudável.

**3b. Provider travado (`timeout`)**

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "timeout"}'
```

| Feature | Resultado pela borda |
|---|---|
| F1 / F4 (openai) | `200` em cerca de 1,1 s |
| F2 reply-suggestion | **`504` da borda em 30,03 s** |
| F3 topics (1 dia) | **`504` da borda em 30,02 s** |

Em `/admin/calls`, as chamadas `suggest` e `topics` ficaram com `duration_ms: null` (penduradas). A aplicação continua esperando até 600 s por tentativa, com até 3 tentativas, e prende uma thread do pool por requisição. Com tráfego, o pool se esgota e o helpdesk inteiro para.

**Causa em `app/`**
- `app/helpdesk/llm.py:8-9`: os clientes são criados sem `timeout` nem `max_retries`, então valem os padrões (600 s, 2 retries) e não existe orçamento de latência.
- `app/helpdesk/suggestion.py:6`, `app/helpdesk/report.py:18`, `app/helpdesk/classification.py:11` e `app/helpdesk/extraction.py:12`: cada feature está **amarrada a um provider** (`call_anthropic` ou `call_openai`), sem fallback para o destino equivalente do outro.
- As exceções do SDK não são tratadas e viram um `500` genérico, sem motivo para o cliente.

### Dor 4: trocar o modelo de uma feature exige mudar código e reconstruir

Alteração temporária, desfeita antes da tag `v1-coupled`:

```bash
sed -i 's/CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id":"TK-1","text":"Fui cobrado duas vezes"}'; curl -s "localhost:8090/admin/calls?last=1"
docker compose restart app            # só reiniciar
docker compose up -d --build --wait app   # rebuild da imagem
git checkout -- app/helpdesk/config.py && docker compose up -d --build --wait app   # desfaz
```

| Passo | Modelo em `/admin/calls` |
|---|---|
| Código alterado, sem reiniciar | `gpt-fake-large` |
| `docker compose restart app` | `gpt-fake-large` (o código está dentro da imagem) |
| `docker compose up -d --build app` (rebuild de 6 s e recriação do container) | `gpt-fake-mini` |
| Revertido e reconstruído | `gpt-fake-large` |

**Causa em `app/`**
- `app/helpdesk/config.py:10-13`: os nomes dos **modelos físicos** estão fixos no código, um por feature.
- `app/helpdesk/config.py:3-7`: credenciais e base URLs dos providers ficam na própria aplicação (`FAKE_OPENAI_KEY` e `FAKE_ANTHROPIC_KEY` chegam por `env_file: .env` no `compose.yaml`).
- `app/helpdesk/llm.py`: o formato de cada API (Chat Completions × Messages) está no código. Trocar de provider muda a função chamada, não só o nome do modelo.

### Achado complementar: o modelo barato não é tão bom

Mesma entrada (ticket `TK-00002`, que cita a nota fiscal 530720 e o pedido #605065) enviada direto ao provider nos 4 modelos:

| Tarefa | gpt-large = claude-large | mini = large | Tempo large / mini |
|---|---|---|---|
| classify | sim | sim, idêntico | 1,1 s / 0,4 s |
| suggest | sim | **não**: 1.099 caracteres contra 2.451 | 16,1 s / 2,2 s |
| extract | sim | **não**: `#530720`, a nota fiscal, no lugar de `#605065` | 1,1 s / 0,4 s |
| topics (150 tickets) | sim | sim, idêntico | 9,8 s / 2,7 s |

Isso alimenta a decisão de fallback com modelo fraco (ADR de fallback).

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.12+ no host (para testes e métrica).

### Subir o ambiente

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

### Testes de caracterização

Exercitam as 4 features pela borda (`localhost:8000`) e fixam o corpo das respostas da v1-coupled (inclusive um erro de entrada por feature). Antes de rodar, a suíte chama `POST localhost:8090/admin/reset`.

```bash
pip install -r tests/requirements.txt
pytest tests/characterization -q
```

URLs alternativas: variáveis `HELPDESK_URL` e `PROVIDER_URL`. A suíte leva cerca de 1 min (a sugestão da F2 e o relatório de 2 dias da F3 são as chamadas mais longas).

### Métrica de acoplamento

`metrics/coupling.py` recebe a pasta `app/helpdesk/` de qualquer checkout e um nome, e grava `metrics/results/<nome>.csv` (`component,ca,ce,i,a,d`) e `metrics/results/<nome>.png` (A × I com a Main Sequence). Só usa a biblioteca padrão para medir (`ast`); o matplotlib é só para o gráfico.

```bash
pip install -r metrics/requirements.txt

# versão atual (working tree)
python metrics/coupling.py app/helpdesk main

# uma tag: o script da branch atual sobre um checkout da tag
git worktree add ../v1 v1-coupled
python metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree remove ../v1
```

## Métrica

Régua fixa (requisito 3): componente = cada `.py` de `app/helpdesk/` (subpastas inclusive, sem `__init__.py`), nomeado pelo caminho com pontos; dependência = import relativo ou absoluto que resolve para outro componente; Ca/Ce = componentes que importam este / que este importa; I = Ce/(Ce+Ca) (0 se ambos zero); A = classes que herdam de `typing.Protocol`/`abc.ABC` ÷ total de classes (0 sem classes); D = |A + I − 1|; 2 casas.

### v1-coupled

![A × I — v1-coupled](metrics/results/v1-coupled.png)

| component | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| classification | 1 | 3 | 0.75 | 0.00 | 0.25 |
| config | 6 | 0 | 0.00 | 0.00 | **1.00** |
| extraction | 1 | 3 | 0.75 | 0.00 | 0.25 |
| llm | 4 | 1 | 0.20 | 0.00 | **0.80** |
| main | 0 | 5 | 1.00 | 0.00 | 0.00 |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 |
| schemas | 5 | 0 | 0.00 | 0.00 | **1.00** |
| suggestion | 1 | 3 | 0.75 | 0.00 | 0.25 |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 |

Leitura: **nenhum componente tem abstração** (A = 0 em todos), então todo o sistema está no eixo horizontal. Três componentes caem na zona de dor (A < 0,5, I < 0,5, D ≥ 0,5):

- `llm` (I = 0,20, D = 0,80): é o componente que **conversa com os providers**. Concentra o que é mais volátil (SDKs, formatos de API, credenciais, padrões de timeout/retry) e mesmo assim 4 features dependem diretamente dele: qualquer mudança de provider se propaga para elas. É o problema real do diagnóstico.
- `config` (Ca = 6, D = 1,00): todo mundo importa, e ele guarda **detalhes voláteis** (nome do modelo físico, chaves e URLs dos providers). Trocar um modelo mexe no componente mais estável do sistema: a dor 4 na métrica.
- `schemas` (Ca = 5, D = 1,00): tipos de valor do contrato HTTP (pydantic), que só mudam quando o contrato muda. Candidato a "estável por natureza", a avaliar no ADR da métrica.

### v2-decoupled

![A × I — v2-decoupled](metrics/results/v2-decoupled.png)

| component | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| adapters.gateway | 1 | 1 | 0.50 | 0.00 | 0.50 |
| adapters.tickets_file | 1 | 1 | 0.50 | 0.00 | 0.50 |
| classification | 1 | 2 | 0.67 | 0.00 | 0.33 |
| extraction | 1 | 2 | 0.67 | 0.00 | 0.33 |
| main | 0 | 7 | 1.00 | 0.00 | 0.00 |
| ports | 6 | 0 | 0.00 | 1.00 | 0.00 |
| report | 1 | 2 | 0.67 | 0.00 | 0.33 |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 |
| suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 |

Leitura: `llm` (D = 0,80) se dividiu em **`ports`**, o contrato abstrato e estável no topo da Main Sequence (A = 1, I = 0), e **`adapters.gateway`**, o detalhe concreto que só a composição conhece (Ca = 1). `config` (D = 1,00) **deixou de existir**: o ambiente é lido no ponto de composição e cada componente recebe o que precisa por injeção (ver as revisões em [docs/refactoring-plan.md](docs/refactoring-plan.md)). As features perderam o acoplamento com provider e configuração (Ce = 2: `ports` e `schemas`). Resta `schemas` na zona de dor, a ser declarado como estável por natureza no ADR da métrica.

_A leitura da main é completada nas próximas fases._

## Tabela de capacidades

_Em construção._

## Tabela de fallback

_Em construção._

## Fluxos

_Em construção._

## Troca de modelo

_Em construção._

## Roteiro de governança

_Em construção._

## Mapa de decisões

_Em construção._
