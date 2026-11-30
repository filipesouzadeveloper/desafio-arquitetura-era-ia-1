# Helpdesk com IA: da integração frágil à arquitetura resiliente

> Fork de [devfullcycle/desafio-arquitetura-era-ia-1](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1). O enunciado completo continua no repositório base.

## Visão geral

O helpdesk usa IA em quatro features (classificar, sugerir resposta, relatório de temas, extrair dados do pedido). Nesta versão, a aplicação (FastAPI, `app/`) **não conhece nenhum provider**: pede **capacidades lógicas** (`helpdesk-classify`, `helpdesk-suggest`, `helpdesk-topics`, `helpdesk-extract`) a um **AI Gateway self-hosted** (LiteLLM, serviço `gateway`) com uma virtual key própria. Modelo físico, provider, credencial, preço, orçamento, limite, timeout, retry e fallback vivem em [gateway/config.yaml](gateway/config.yaml); trocar de modelo é editar esse arquivo e reiniciar só o gateway. O código que chama o gateway está num único componente, **`adapters.gateway`** ([app/helpdesk/adapters/gateway.py](app/helpdesk/adapters/gateway.py)), que só o ponto de composição (`main.py`) conhece. Cada feature tem o modo de execução que o seu contrato pede: F1 e F4 síncronas, F2 em streaming (SSE), F3 assíncrona (202 + consulta de status).

**Quando um provider cai**, o gateway tenta o primário no máximo 2 vezes (1 retry com backoff, só para `5xx`/`429`; timeout não é repetido) e passa para o modelo equivalente do outro provider: as quatro features continuam respondendo, só com alguns segundos a mais. Se **nenhum modelo large** estiver disponível, F1, F2 e F3 respondem com o modelo mini (a saída de classify e topics é idêntica; a sugestão é mais curta, mas é revisada por um atendente), e a F4 **falha explicitamente com `503`**, porque o mini confunde o número do pedido com o da nota fiscal, e a extração alimenta trocas automáticas sem revisão humana. Nenhum cenário termina em 504 da borda.

## Diagnóstico da v1

**Tudo nesta seção se refere à tag `v1-coupled`**, a aplicação exatamente como recebida (`app/` idêntico ao do repositório base). Para reproduzir:

```bash
git checkout v1-coupled
cp .env.example .env
docker compose up -d --build --wait
```

Todas as chamadas às features passam pela borda (`localhost:8000`). Antes de cada cenário: `curl -s -X POST localhost:8090/admin/reset`. Os trechos de código citados apontam para os arquivos **nessa tag**: na `main`, `llm.py` e `config.py` não existem mais (ver [docs/refactoring-plan.md](docs/refactoring-plan.md)). Para voltar: `git checkout main`.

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
- [`app/helpdesk/report.py:15-18`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/report.py#L15-L18): um laço **sequencial** chama `llm.call_anthropic` lote a lote, dentro da própria requisição HTTP. O tempo total (cerca de 5,5 min) passa muito dos 30 s da borda.
- [`app/helpdesk/main.py:30-32`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/main.py#L30-L32): a rota `POST /reports/topics` é síncrona (`def`) e só responde no fim. Como o FastAPI executa o handler numa thread do pool, o 504 da borda **não cancela** o trabalho: a thread segue até o último lote ("desistir não é cancelar").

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
- [`app/helpdesk/llm.py:20-26`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/llm.py#L20-L26) (`call_anthropic`): `messages.create` é chamado **sem streaming** e devolve só o texto completo.
- [`app/helpdesk/suggestion.py:6`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/suggestion.py#L6) e [`app/helpdesk/main.py:20-22`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/main.py#L20-L22): a feature e a rota devolvem um JSON único (`ReplySuggestion`), sem forma de entregar o texto aos poucos. Com uma resposta mais longa ou um provider em `slow`, os mesmos 30 s da borda viram 504.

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
- [`app/helpdesk/llm.py:8-9`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/llm.py#L8-L9): os clientes são criados sem `timeout` nem `max_retries`, então valem os padrões (600 s, 2 retries) e não existe orçamento de latência.
- [`app/helpdesk/suggestion.py:6`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/suggestion.py#L6), [`app/helpdesk/report.py:18`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/report.py#L18), [`app/helpdesk/classification.py:11`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/classification.py#L11) e [`app/helpdesk/extraction.py:12`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/extraction.py#L12): cada feature está **amarrada a um provider** (`call_anthropic` ou `call_openai`), sem fallback para o destino equivalente do outro.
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
- [`app/helpdesk/config.py:10-13`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/config.py#L10-L13): os nomes dos **modelos físicos** estão fixos no código, um por feature.
- [`app/helpdesk/config.py:3-7`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/config.py#L3-L7): credenciais e base URLs dos providers ficam na própria aplicação (`FAKE_OPENAI_KEY` e `FAKE_ANTHROPIC_KEY` chegam por `env_file: .env` no `compose.yaml`).
- [`app/helpdesk/llm.py`](https://github.com/filipesouzadeveloper/desafio-arquitetura-era-ia-1/blob/v1-coupled/app/helpdesk/llm.py): o formato de cada API (Chat Completions × Messages) está no código. Trocar de provider muda a função chamada, não só o nome do modelo.

### Achado complementar: o modelo barato não é tão bom

Mesma entrada (ticket `TK-00002`, que cita a nota fiscal 530720 e o pedido #605065) enviada direto ao provider nos 4 modelos:

| Tarefa | gpt-large = claude-large | mini = large | Tempo large / mini |
|---|---|---|---|
| classify | sim | sim, idêntico | 1,1 s / 0,4 s |
| suggest | sim | **não**: 1.099 caracteres contra 2.451 | 16,1 s / 2,2 s |
| extract | sim | **não**: `#530720`, a nota fiscal, no lugar de `#605065` | 1,1 s / 0,4 s |
| topics (150 tickets) | sim | sim, idêntico | 9,8 s / 2,7 s |

Amostra maior, para medir **o quanto** o mini erra (os 200 primeiros tickets de `data/tickets.jsonl`, `gpt-fake-large` × `gpt-fake-mini`, direto no provider):

| Tarefa | Mini comparado ao large (200 tickets) |
|---|---|
| classify | **200/200 idênticos** |
| extract | **60/200 (30%) com algum campo errado**: 31 (16%) com `order_number` diferente (pega o primeiro número de 6 dígitos, que pode ser a nota fiscal) e **37 de 37 produtos perdidos** (`product: null` sempre) |

Exemplos medidos: `TK-00002` (large `#605065`, mini `#530720`, a nota fiscal), `TK-00015` (large `#972600`, mini `#197527`, a nota fiscal), `TK-00310` (large `air fryer`, mini `null`), `TK-00040` (large `smartwatch`, mini `null`).

Isso alimenta a decisão de fallback com modelo fraco ([ADR 0005](docs/adr/0005-resiliencia-e-fallback.md)).

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.12+ no host (para testes e métrica).

### Subir o ambiente

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Serviços do compose: `provider-fake` (provider simulado), `edge` (borda, nginx), `app` (helpdesk), `gateway` (LiteLLM), `gateway-db` (Postgres das virtual keys, [ADR 0009](docs/adr/0009-servico-gateway-db.md)) e `gateway-init` (cria as chaves e termina, [ADR 0010](docs/adr/0010-servico-gateway-init.md)).

Sobe os 6 serviços (a primeira vez leva ~1 min, por causa da imagem do LiteLLM e das migrações do banco). O `gateway-init` cria as virtual keys e termina com `Exited (0)`; é esperado. Portas no host: `8000` (borda, a entrada oficial), `8090` (provider simulado e `/admin`), `4000` (gateway, usado no roteiro de governança).

Para recomeçar do zero (zera chaves e gastos do gateway): `docker compose down -v && docker compose up -d --build --wait`.

### Testes de caracterização

Exercitam as 4 features pela borda (`localhost:8000`) e fixam o corpo das respostas da v1-coupled (inclusive um erro de entrada por feature). Antes de rodar, a suíte chama `POST localhost:8090/admin/reset`.

```bash
pip install -r tests/requirements.txt
pytest tests/characterization -q
```

URLs alternativas: variáveis `HELPDESK_URL` e `PROVIDER_URL`. A suíte leva cerca de 1 min (a sugestão da F2 e o relatório de 2 dias da F3 são as chamadas mais longas). Na main, os testes da F2 e da F3 seguem o contrato novo (streaming e assíncrono) e verificam que o texto e o relatório são os mesmos gravados na v1; nas tags `v1-coupled` e `v2-decoupled`, a suíte fixa o contrato antigo.

### Testes de aceitação (main)

Requisitos de experiência e cenários de falha, pela borda, provocando falhas no provider e conferindo `/admin/calls` (tempos de F1/F2/F3, `midstream_error`, timeout do primário, fallback técnico e sem large nas 4 features, providers fora do ar):

```bash
pytest tests/acceptance -v     # ~3,5 min
```

Rode as duas suítes em comandos separados (cada pasta tem o seu `conftest.py`).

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

Leitura: `llm` (D = 0,80) se dividiu em **`ports`**, o contrato abstrato e estável no topo da Main Sequence (A = 1, I = 0), e **`adapters.gateway`**, o detalhe concreto que só a composição conhece (Ca = 1). `config` (D = 1,00) **deixou de existir**: o ambiente é lido no ponto de composição e cada componente recebe o que precisa por injeção (ver as revisões em [docs/refactoring-plan.md](docs/refactoring-plan.md)). As features perderam o acoplamento com provider e configuração (Ce = 2: `ports` e `schemas`). `tickets` virou `adapters.tickets_file`, atrás da porta `TicketSource`.

### main

![A × I — main](metrics/results/main.png)

| component | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| adapters.gateway | 1 | 1 | 0.50 | 0.00 | 0.50 |
| adapters.tickets_file | 1 | 1 | 0.50 | 0.00 | 0.50 |
| classification | 1 | 2 | 0.67 | 0.00 | 0.33 |
| extraction | 1 | 2 | 0.67 | 0.00 | 0.33 |
| main | 0 | 8 | 1.00 | 0.00 | 0.00 |
| ports | 7 | 0 | 0.00 | 0.67 | 0.33 |
| report | 1 | 2 | 0.67 | 0.00 | 0.33 |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 |
| suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 |

Leitura: os modos de execução (SSE na F2, Request-Reply assíncrono na F3) entraram **sem nenhum componente novo na zona de dor**: a orquestração assíncrona ficou dentro da própria feature (`report`), e o streaming virou um método da porta (`LLMGateway.stream`). `ports` passou de A = 1,00 para 0,67 porque agora também declara o erro do contrato (`GatewayUnavailable`, uma classe concreta), e continua perto da Main Sequence (D = 0,33). `main` ganhou uma dependência (`ports`, para transformar `GatewayUnavailable` em `503`).

### Exceções declaradas

- **`schemas`** (D = 1,00 nas três versões): tipos de valor do contrato HTTP (pydantic), sem comportamento nem dependência volátil, que só mudam quando o contrato das features muda. Declarado estável por natureza no [ADR 0007](docs/adr/0007-leitura-da-metrica.md).
- O componente que chama o gateway (`adapters.gateway`) e as features **não** são exceção: estão fora da zona de dor pela estrutura. `config` foi avaliado e rejeitado como exceção (Revisão 1 do plano). Transparência: `adapters.tickets_file` está fora da zona porque herda explicitamente da porta `TicketSource`; sem essa herança, cairia nela. O [ADR 0007](docs/adr/0007-leitura-da-metrica.md) explica por que a herança existe e por que, mesmo na zona, esse adaptador não seria dor real.

## Tabela de capacidades

A aplicação conhece **só os nomes lógicos** (coluna 1); o resto vive em [gateway/config.yaml](gateway/config.yaml). Resiliência no gateway (LiteLLM): timeout explícito por tentativa, **1 retry** com backoff exponencial (0,5 s, 1 s, … + até 0,75 s de jitter, ou o `Retry-After` do provider) para `500`/`503`/`429`, **sem retry em timeout** (vai direto ao próximo destino), e fallback em ordem. Na aplicação, o SDK tem `max_retries=0` (os retries não se multiplicam) e cada feature tem seu timeout de chamada ao gateway.

| Capacidade lógica | Feature | Modelo primário | Fallback técnico (outro provider) | Política com modelo fraco | Máx. de tentativas por destino |
|---|---|---|---|---|---|
| `helpdesk-classify` | F1 classificar | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | **Aceita**: `gpt-fake-mini` | primário 2, fallback técnico 2, fraco 2 (timeout: 1 por destino) |
| `helpdesk-suggest` | F2 sugerir | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | **Aceita**: `claude-fake-mini` | primário 2, fallback técnico 2, fraco 2 (timeout: 1 por destino) |
| `helpdesk-topics` | F3 relatório | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | **Aceita**: `claude-fake-mini` | primário 2, fallback técnico 2, fraco 2 (timeout: 1 por destino), por lote |
| `helpdesk-extract` | F4 extrair | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | **Não aceita** (falha explícita) | primário 2, fallback técnico 2 (timeout: 1 por destino) |

Timeouts por tentativa no gateway: 5 s (classify, extract), 5 s até o primeiro trecho no streaming da sugestão (`stream_timeout`), 15 s por lote de topics. Timeout da chamada da aplicação ao gateway: 13 s em F1 e F4 (síncronas, respondem ou falham em até 15 s), 10 s de espera por trecho na F2, 50 s por lote na F3.

Evidência (`/admin/calls`, pela borda), com `openai/gpt-fake-large` em `error_500`, F1: `gpt-fake-large 500`, `gpt-fake-large 500` (+1,2 s de backoff), `claude-fake-large 200`; resposta `200` em 3,8 s. Com o primário em `timeout`: `gpt-fake-large` (pendurado, abandonado aos 5 s), `claude-fake-large 200`; resposta `200` em 6,6 s. Com `error_429`: 2 tentativas respeitando `Retry-After: 2`, depois `claude-fake-large 200`; `200` em 6,3 s.

## Tabela de fallback

O que acontece quando **não há modelo large disponível** (`gpt-fake-large` e `claude-fake-large` em `error_500`):

| Feature | Comportamento | Resposta | Evidência em `/admin/calls` |
|---|---|---|---|
| F1 classificar | Responde com o mini (saída de classify idêntica à do large) | `200` com `{"ticket_id","category","priority"}` | 2× `gpt-fake-large 500`, 2× `claude-fake-large 500`, `gpt-fake-mini 200` |
| F2 sugerir | Responde com o mini (texto mais curto: ~1.100 contra ~2.450 caracteres; o atendente revisa antes de enviar) | `200` `text/event-stream` com a sugestão do mini, terminando em `event: end` | 2× `claude-fake-large 500`, 2× `gpt-fake-large 500`, `claude-fake-mini 200` |
| F3 relatório | Usa o mini nos lotes (saída de topics idêntica à do large) | `202`, depois status `303`, relatório completo | por lote: 2× `claude-fake-large 500`, 2× `gpt-fake-large 500`, `claude-fake-mini 200` |
| F4 extrair | **Falha explicitamente**: o mini erra 30% das extrações (16% com o número da nota fiscal no lugar do pedido, 100% dos produtos perdidos, numa amostra de 200 tickets), e o resultado alimenta trocas automáticas sem revisão humana | `503` `{"detail": "A capacidade helpdesk-extract está indisponível (gateway respondeu 500)"}` | 2× `gpt-fake-large 500`, 2× `claude-fake-large 500`, **nenhuma** chamada a mini |

Com os **dois providers inteiros** em `error_500` (sem nenhum destino): F1, F2 e F4 respondem `503` com motivo (F1 em ~8 s, depois de 2 tentativas em cada um dos 3 destinos; a F2 falha antes do primeiro trecho, então ainda devolve `503` JSON e não um stream); a F3 chega a `failed` com motivo na URL de status.

## Fluxos

Decisões e justificativas no [ADR 0004: modo de execução](docs/adr/0004-modo-de-execucao-por-feature.md). Todos os comandos são pela borda (`localhost:8000`).

| Feature | Modo | Como consumir |
|---|---|---|
| F1 classificar | Síncrono | `POST`, resultado no corpo (`200`), em até 3 s; `503` com motivo se nenhum destino responder |
| F2 sugerir | Streaming (SSE) | `POST`, `200 text/event-stream`: eventos `data: {"chunk"}`, depois `event: end`; erro no meio vira `event: error` |
| F3 relatório | Asynchronous Request-Reply | `POST` → `202` + `Location` + `Retry-After`; consultar a URL de status até `303`; seguir para o resultado |
| F4 extrair | Síncrono | `POST`, resultado no corpo (`200`); `503` com motivo se nenhum large responder (sem mini) |

### F1: síncrono

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","category":"delivery","priority":"high"}
```

### F2: streaming (SSE)

```bash
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

```
data: {"chunk": "Olá!"}
data: {"chunk": " Sin"}
...
event: end
data: {"ticket_id": "TK-00042"}
```

Falha no meio da geração (status `200` já enviado): o stream termina com

```
event: error
data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}
```

A aplicação espera o primeiro trecho antes de responder: se nenhum destino do gateway responder, devolve `503` JSON com motivo (não um stream vazio). O header `X-Accel-Buffering: no` faz a borda (nginx) repassar cada trecho sem acumular. Medido pela borda com `curl -N`: 608 trechos, o primeiro em ~0,9 s, metade em ~8,7 s e o último em ~16,4 s, com no máximo 0,04 s entre dois trechos (chegam aos poucos, não em bloco).

### F3: Asynchronous Request-Reply

```bash
# 1) Pede o relatório do mês e guarda a URL de status (header Location do 202)
STATUS=$(curl -s -o /dev/null -D - -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}' | tr -d '\r' | awk 'tolower($1)=="location:" {print $2}')
echo "$STATUS"

# 2) Consulta o estado (repita a cada Retry-After segundos)
curl -si "localhost:8000$STATUS"

# 3) Quando a consulta responder 303, segue o Location até o relatório
curl -sL "localhost:8000$STATUS"
```

Respostas, na ordem:

```
POST /reports/topics
  202 Accepted
  location: /reports/topics/status/02c67d27e988
  retry-after: 5
  {"id":"02c67d27e988","state":"pending"}

GET /reports/topics/status/02c67d27e988
  200 {"state":"running","progress":"2400/5000"}        (pending | running | failed, este com "reason")
  303 See Other, location: /reports/topics/02c67d27e988  (quando done)

GET /reports/topics/02c67d27e988
  200 {"start":"2026-08-01","end":"2026-08-31","total_tickets":5000,"topics":[...]}
```

Campos adicionais em relação aos contratos sugeridos: o corpo do `202` traz `{"id", "state"}`; o status `failed` traz `reason`. `GET` do resultado antes de `done` responde `409`; id desconhecido, `404`. Medido pela borda: `202` em ~0,07 s; o mês inteiro (34 lotes, até 8 em paralelo) fica pronto em ~45 s. Com os dois providers em `error_500`, a tarefa chega a `failed` com motivo em ~8 s; uma rede de segurança marca como `failed` qualquer tarefa que passe de 300 s.

### F4: síncrono

```bash
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00002", "text": "Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065."}'
# 200 {"ticket_id":"TK-00002","order_number":"#605065","product":null}
```

## Troca de modelo

Arquivo: [gateway/config.yaml](gateway/config.yaml). Cada capacidade aponta para um modelo físico por uma âncora YAML (`*gpt-large`, `*gpt-mini`, `*claude-large`, `*claude-mini`), que carrega provider, URL, credencial e preço.

1. Na capacidade desejada, troque a âncora. Exemplo, F1 passa a usar o large da Anthropic:

   ```yaml
     - model_name: helpdesk-classify
       litellm_params: {<<: *claude-large, timeout: 5}   # antes: *gpt-large
   ```

2. Reinicie **só o gateway** (a aplicação não é reconstruída nem reiniciada):

   ```bash
   docker compose restart gateway
   ```

3. Confira: a próxima chamada aparece em `/admin/calls` com o novo modelo.

   ```bash
   curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
     -d '{"ticket_id":"TK-1","text":"Fui cobrado duas vezes"}'
   curl -s "localhost:8090/admin/calls?last=1"
   docker compose ps app   # o app não foi reiniciado
   ```

Verificado: antes `openai gpt-fake-large classify`; depois de editar e rodar `docker compose restart gateway` (~18 s até ficar saudável), `anthropic claude-fake-large classify`, com o `StartedAt` do container `app` inalterado.

## Roteiro de governança

O gateway expõe a porta `4000` no host. O `gateway-init` cria, sem passo manual, além da chave da aplicação (`HELPDESK_APP_KEY`, teto de US$ 50 a cada 30 dias), duas chaves de demonstração (valores no `.env.example`):

- `sk-demo-budget-0001`: orçamento `max_budget` de US$ 0,0001 (uma chamada de classify no `gpt-fake-large` custa ~US$ 0,000135);
- `sk-demo-rpm-0001`: limite de **2 requisições por minuto** (`rpm_limit`).

```bash
curl -s -X POST localhost:8090/admin/reset

# 1) Orçamento: a 1a chamada passa e estoura o orçamento; as seguintes são recusadas (429 budget_exceeded)
for i in 1 2 3; do
  curl -s -o /dev/null -w "orcamento req $i: %{http_code}\n" localhost:4000/v1/chat/completions \
    -H "Authorization: Bearer sk-demo-budget-0001" -H "Content-Type: application/json" \
    -d '{"model":"helpdesk-classify","messages":[{"role":"user","content":"TASK: classify\nFui cobrado duas vezes"}]}'
done
curl -s "localhost:8090/admin/calls?last=50" | grep -o '"id"' | wc -l    # 1 chamada no provider

# 2) Limite de requisições: as 2 primeiras passam; a 3a e a 4a são recusadas (429 rate limit)
for i in 1 2 3 4; do
  curl -s -o /dev/null -w "rpm req $i: %{http_code}\n" localhost:4000/v1/chat/completions \
    -H "Authorization: Bearer sk-demo-rpm-0001" -H "Content-Type: application/json" \
    -d '{"model":"helpdesk-classify","messages":[{"role":"user","content":"TASK: classify\nFui cobrado duas vezes"}]}'
done
curl -s "localhost:8090/admin/calls?last=50" | grep -o '"id"' | wc -l    # 3 chamadas no provider (1 + 2)
```

Resultado observado: orçamento `200, 429, 429` (`"Budget has been exceeded! ... Max budget: 0.0001"`) com `/admin/calls` parado em 1; limite `200, 200, 429, 429` (`"Rate limit exceeded ... Limit type: requests. Current limit: 2"`) com `/admin/calls` parado em 3. As recusas acontecem no gateway, antes de qualquer chamada ao provider.

> O orçamento da chave de demonstração é consumido uma vez: rodando o roteiro de novo, a 1a chamada também é recusada (o gasto fica guardado no gateway). Para recomeçar do zero: `docker compose down -v && docker compose up -d --build --wait`. O limite por minuto se renova a cada minuto.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-politica-de-providers-e-teto-de-gasto.md) | corporativa | Modelos de IA só via gateway da empresa (credenciais fora das aplicações, provider com equivalente em outro provider) e teto mensal de US$ 50 para o helpdesk |
| [0002](docs/adr/0002-ai-gateway-litellm.md) | solução | LiteLLM Proxy self-hosted entre a aplicação e os providers; onde mora cada mecanismo |
| [0003](docs/adr/0003-capacidades-logicas.md) | solução | Uma capacidade lógica por feature, mapeada para modelos físicos no gateway (troca por configuração) |
| [0004](docs/adr/0004-modo-de-execucao-por-feature.md) | solução | Modo de execução por feature: F1 e F4 síncronas, F2 streaming (SSE), F3 Asynchronous Request-Reply |
| [0005](docs/adr/0005-resiliencia-e-fallback.md) | solução | Timeout, 1 retry com backoff e fallback técnico no gateway; mini aceito em F1/F2/F3 e recusado na F4, com a evidência |
| [0006](docs/adr/0006-governanca-de-chaves.md) | solução | Virtual key por consumidor: app com teto mensal, chave demo com orçamento e chave demo com limite de requisições |
| [0007](docs/adr/0007-leitura-da-metrica.md) | software | Régua fixa da Main Sequence, leitura das três medições e `schemas` como estável por natureza |
| [0008](docs/adr/0008-portas-e-adaptadores.md) | software | Portas (`LLMGateway`, `TicketSource`) e adaptadores, com injeção no ponto de composição (`main.py`) |
| [0009](docs/adr/0009-servico-gateway-db.md) | solução | Serviço `gateway-db` (Postgres), exigido para virtual keys, orçamentos e limites |
| [0010](docs/adr/0010-servico-gateway-init.md) | software | Serviço one-shot `gateway-init`, que cria as chaves sem passo manual |

Plano de refatoração, piloto, revisões e handoff para o agente: [docs/refactoring-plan.md](docs/refactoring-plan.md).
