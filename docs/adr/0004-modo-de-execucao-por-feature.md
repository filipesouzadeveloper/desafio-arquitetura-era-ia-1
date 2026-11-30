# 0004. Decidir o modo de execução feature por feature: síncrono (F1, F4), streaming (F2) e assíncrono (F3)

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

Na v1, as quatro features eram síncronas e o resultado vinha inteiro no corpo da resposta. A borda (`edge/nginx.conf`, que não pode ser alterada) encerra com **504** quando a aplicação passa **30 s** sem enviar nenhum byte, e um 504 não cancela o trabalho na aplicação. Números medidos no provider simulado:

| Tarefa | Large | Mini |
|---|---|---|
| classify | ~1,1 s | ~0,4 s |
| extract | ~1,1 s | ~0,4 s |
| suggest | ~16 s no total; primeiro texto em ~0,8 s quando em streaming | ~2,2 s |
| topics (lote de 150) | ~9,8 s; o mês = 34 lotes = ~5,5 min em sequência | ~2,7 s |

Requisitos de experiência (pela borda): F1 completa em até 3 s; F2 com o primeiro trecho em até 1,5 s; F3 aceita o mês em até 1 s com o relatório disponível depois; nada termina em 504; features síncronas respondem ou falham explicitamente em até 15 s.

A pergunta não é "qual modo adotar", é "qual modo para cada caso de uso", usando a árvore de decisão: **alguém está esperando agora? cabe no orçamento de latência? é consumível aos poucos?**

## Opções consideradas

1. Manter tudo síncrono, só aumentando timeouts (impossível: a borda limita a 30 s e não pode ser alterada).
2. Tudo assíncrono (uniforme, mas F1 e F4 pagariam estado distribuído e polling sem ganho; a F2 perderia a leitura progressiva).
3. **Um modo por feature**, a partir das características do contrato (detalhado abaixo).

## Decisão

Opção 3.

### F1 Classificar ticket: síncrono

- Características do contrato: roda na abertura do ticket, **com o cliente esperando a confirmação na tela**; saída curta, de valores fixos.
- Árvore: alguém está esperando agora? **Sim.** Cabe no orçamento de latência? **Sim**: ~1,1 s no large, contra 3 s permitidos; mesmo no pior caso de falha (2 tentativas em cada um dos 3 destinos), o gateway resolve em ~8 s. É consumível aos poucos? Não: dois valores fixos, nada a mostrar pela metade.
- Implementação: `POST /tickets/classification` → `200` com o JSON. Timeout explícito de 13 s na chamada ao gateway (`Classifier(..., timeout=13)`): responde (via fallback) ou devolve `503` com motivo em até 15 s, nunca 504.

### F2 Sugerir resposta: streaming (SSE)

- Características do contrato: **o atendente está olhando a tela** e começa a ler e editar assim que o texto aparece; saída longa.
- Árvore: alguém está esperando agora? **Sim.** Cabe no orçamento de latência? **Não** como resposta inteira (~16 s, e com uma resposta maior ou um provider lento passaria dos 30 s da borda). É consumível aos poucos? **Sim**: texto corrido que o atendente lê enquanto chega. Streaming muda a espera percebida (primeiro texto em ~0,8 s) e mantém a borda recebendo bytes continuamente.
- Por que não assíncrono: a pessoa já está na tela; polling atrasaria a leitura e não daria texto parcial.
- Implementação: `POST /tickets/reply-suggestion` → `200 text/event-stream`, eventos `data: {"chunk": "..."}` e, no fim, `event: end` com `{"ticket_id"}`. Erro no meio (status 200 já enviado) → `event: error` com `{"ticket_id", "message": "A geração foi interrompida"}`, e o stream termina. A aplicação espera o primeiro trecho antes de abrir o stream: se nenhum destino responder, devolve `503` JSON em vez de um stream vazio. Header `X-Accel-Buffering: no` para a borda (nginx, com `proxy_buffering` padrão ligado) repassar cada trecho sem acumular. Timeout de 10 s por trecho na aplicação; no gateway, `stream_timeout: 5` troca de destino se o primeiro trecho não vier.

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

- Características do contrato: lê o período em `data/tickets.jsonl` (o mês = 5.000 tickets, que não cabem numa chamada); quem pede é **um painel interno no navegador, que não expõe callback**; **ninguém fica esperando olhando para ele**.
- Árvore: alguém está esperando agora? **Não.** Cabe no orçamento de latência? **Não**: ~5,5 min em sequência na v1; mesmo com lotes em paralelo, ~45 s, acima dos 30 s da borda. É consumível aos poucos? Não: o resultado é uma agregação que só faz sentido completa.
- Por que não streaming: a conexão ficaria aberta minutos para alguém que não está esperando, e um relatório parcial não serve. Por que não callback/webhook: o painel não expõe callback, então o padrão é Request-Reply com polling.
- Implementação: `POST /reports/topics` → `202 Accepted` com `Location: /reports/topics/status/{id}` e `Retry-After: 5`, em ~0,07 s. A URL de status responde `200` com `{"state": "pending" | "running", "progress": "1800/5000"}` ou `{"state": "failed", "reason": "..."}`, e `303 See Other` para `/reports/topics/{id}` quando `done`. Os 34 lotes rodam até 8 em paralelo (de ~5,5 min para ~45 s), e o resultado é agregado na ordem dos lotes (o mesmo relatório da versão sequencial). Na primeira falha de lote, a tarefa vai para `failed` e os lotes que ainda não começaram são cancelados (com os dois providers em `error_500`, `failed` em ~8 s). Cada lote tem limite de 50 s na aplicação (3 destinos × 15 s no gateway), e uma rede de segurança marca `failed` qualquer tarefa que passe de 300 s: nenhuma fica presa em `running`.
- Estado em memória, numa thread da própria aplicação: **sem fila, banco ou worker extra**. Sobreviver a um reinício com tarefas em andamento está fora de escopo, e cada serviço a mais exigiria justificativa e operação. Custo assumido: um reinício do `app` perde as tarefas em andamento (o painel recebe `404` na URL de status e pode pedir de novo).

### F4 Extrair dados do pedido: síncrono

- Características do contrato: alimenta **uma automação de troca e devolução sem revisão humana**; um campo errado gera uma troca errada.
- Árvore: alguém está esperando agora? **Sim**: a automação aguarda o resultado para seguir o fluxo. Cabe no orçamento de latência? **Sim**: ~1,1 s. É consumível aos poucos? Não: dois campos estruturados, inúteis pela metade.
- Implementação: `POST /tickets/extraction` → `200` com o JSON, com timeout de 13 s. Sem modelo large disponível, responde `503` explícito em vez de um dado possivelmente errado (ADR [0005](0005-resiliencia-e-fallback.md)): para uma automação, um erro claro é tratável; um pedido errado vira troca errada.

## Consequências

- Melhor: nenhuma feature depende da paciência da borda; o tempo percebido da F2 caiu de ~16 s para ~0,8 s; o relatório do mês passou de "nunca chega" para ~45 s, sem gastar tokens depois de um 504.
- Pior: o contrato de F2 e F3 mudou (evolução deliberada, depois da tag `v2-decoupled`; clientes precisam consumir SSE e fazer polling). A F3 passou a ter estado (tarefas em memória) e concorrência a controlar.
- Desistir não cancela tudo: quando a F3 vai para `failed`, os lotes que ainda não começaram são cancelados, mas os que já estavam em andamento (no máximo 8, o limite de paralelismo) terminam suas tentativas no gateway. O custo desperdiçado fica limitado a essas chamadas; interromper uma chamada em andamento está fora de escopo.
- Passa a ser necessário vigiar: a concorrência da F3 (8 chamadas simultâneas ao gateway por relatório) e o crescimento do registro de tarefas em memória.

## Evidência

Testes em [tests/acceptance/](../../tests/acceptance/) (`pytest tests/acceptance -v`), todos pela borda:

- F1: `200` em ≤ 3 s; com o primário em `timeout`, `200` em ~6,6 s (≤ 15 s).
- F2: `curl -N` mostra o primeiro trecho em ~0,8 s (total ~16 s, `Content-Type: text/event-stream`); com o primário em `midstream_error`, o stream termina em `event: error` no formato acima.
- F2, nada acumula no caminho (app → borda): carimbando cada trecho recebido pelo `curl -N`, 608 trechos chegaram com o 1º em 0,89 s, 25% em 4,77 s, 50% em 8,66 s, 75% em 12,55 s e o último em 16,41 s; o maior intervalo entre trechos foi 0,04 s. Com um buffer no caminho (framework, compressão, gateway ou nginx), os trechos chegariam juntos no fim.
- F3: `202` em ~0,07 s com `Location` e `Retry-After`; `303` em ~45 s; relatório com `total_tickets` 5000 e 34 chamadas `topics` em `/admin/calls`; com os dois providers em `error_500`, `failed` com `reason` em ~8 s.
- Nenhuma dessas verificações produz 504.
