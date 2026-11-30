# 0005. Resiliência no gateway, com fallback técnico em toda capacidade e modelo fraco decidido por feature

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

Diagnóstico da v1: sem timeout nem retry configurados, valiam os padrões dos SDKs (600 s por tentativa, 2 retries). Com a `anthropic` em `error_500`, F2 e F3 devolveram `500` genérico depois de 3 tentativas, sem tentar o `gpt-fake-large`, que é equivalente e estava saudável. Com a `anthropic` em `timeout`, F2 e F3 terminaram em 504 da borda aos 30 s, com a chamada pendurada.

Fallback com modelo fraco é decisão de produto: **uma resposta pior é melhor que nenhuma, para quem consome esta feature?** Evidência coletada chamando cada tarefa nos 4 modelos, direto no provider, com a mesma entrada (ticket `TK-00002`, que cita a nota fiscal 530720 e o pedido #605065):

| Tarefa | gpt-large = claude-large | Mini comparado ao large |
|---|---|---|
| classify | sim | **idêntico** (`{"category": "product_defect", "priority": "medium"}`) |
| topics (150 tickets) | sim | **idêntico** (mesmos temas, contagens e exemplos) |
| suggest | sim | **pior**: 1.099 contra 2.451 caracteres; mesma abertura e mesmos passos, menos detalhe |
| extract | sim | **errado**: `{"order_number": "#530720"}` (o número da **nota fiscal**) no lugar de `#605065` |

Amostra maior, para medir **o quanto** o mini erra (os 200 primeiros tickets de `data/tickets.jsonl`, `gpt-fake-large` × `gpt-fake-mini`, direto no provider):

| Tarefa | Mini comparado ao large (200 tickets) |
|---|---|
| classify | **200/200 idênticos** |
| extract | **60/200 (30%) com algum campo errado**: 31 (16%) com `order_number` diferente (pega o primeiro número de 6 dígitos, que pode ser a nota fiscal) e **37 de 37 produtos perdidos** (`product: null` sempre) |

Exemplos medidos: `TK-00002` (large `#605065`, mini `#530720`, a nota fiscal), `TK-00015` (large `#972600`, mini `#197527`, a nota fiscal), `TK-00310` (large `air fryer`, mini `null`), `TK-00040` (large `smartwatch`, mini `null`).

## Opções consideradas

1. Resiliência na aplicação (timeout, retry e fallback em código).
2. **Resiliência no gateway**, com a aplicação limitada a timeout total e falha explícita.
3. Retry nos dois lugares (SDK da aplicação e gateway).

Para o modelo fraco, por feature: (a) aceitar o mini quando nenhum large estiver disponível; (b) falhar explicitamente.

## Decisão

Opção 2, configurada em [gateway/config.yaml](../../gateway/config.yaml):

- **Timeout explícito por tentativa**: 5 s (classify, extract); 5 s até o primeiro trecho no streaming da sugestão (`stream_timeout`); 15 s por lote de topics. **Timeout não é repetido**: vai direto para o próximo destino (repetir um destino travado só gastaria o orçamento).
- **Retry limitado com backoff** só para falhas transitórias (`500`, `503`, `429`): `retry_policy` com **1 retry**, ou seja, **no máximo 2 tentativas por destino**. Backoff exponencial do LiteLLM (0,5 s, 1 s, … + até 0,75 s de jitter) ou o `Retry-After` do provider. Erros não transitórios (`400`, `401`) não são repetidos.
- **Fallback técnico em toda capacidade**: o primário cai para o large equivalente do outro provider (`<capacidade>-alt`).
- **Sem cooldown** (`disable_cooldowns: true`): cada requisição tenta o primário de novo (circuit breaker está fora de escopo).
- Opção 3 descartada: retries se multiplicam (2 do SDK × 2 do gateway × destinos). O SDK da aplicação usa `max_retries=0`.
- Por que não 2 retries por destino: medido, com os dois providers fora do ar a F1 levou 14,6 s, perto demais dos 15 s; com 1 retry, ~8 s, com o `503` trazendo o motivo real do gateway.

Na aplicação ([app/helpdesk/adapters/gateway.py](../../app/helpdesk/adapters/gateway.py)): timeout total por chamada, de acordo com o orçamento de cada feature (13 s em F1 e F4; 10 s por trecho na F2; 50 s por lote na F3). Qualquer erro do gateway vira `GatewayUnavailable`, que `main.py` transforma em `503` com motivo (F2 depois do primeiro trecho: `event: error`; F3: estado `failed` com `reason`).

### Fallback com modelo fraco, por feature

Ordem: primário → large do outro provider → mini (só onde permitido).

#### F1 Classificar: **aceita o mini**

Evidência: a saída de classify do mini é **idêntica** à do large (200/200 na amostra). Quem consome é o cliente esperando a confirmação na abertura do ticket; responder com o mini não piora nada e evita uma falha visível. Sem large: `200` com a classificação (`gpt-fake-mini`).

#### F2 Sugerir: **aceita o mini**

Evidência: o mini gera uma sugestão **mais curta** (~1.100 contra ~2.450 caracteres), com a mesma abertura e os mesmos passos, só com menos detalhe. Quem consome é um **atendente humano que lê e edita** antes de enviar: um rascunho mais curto ainda adianta o trabalho, e o erro de qualidade é corrigido pela revisão humana. Sem large: `200` com a sugestão do mini em streaming (`claude-fake-mini`).

#### F3 Relatório: **aceita o mini**

Evidência: a saída de topics do mini é **idêntica** à do large (mesmos temas, contagens e exemplos num lote de 150). Consumidor: um painel interno, sem decisão automática sobre o resultado. Sem large: relatório completo, com os lotes no mini (`claude-fake-mini`).

#### F4 Extrair: **não aceita o mini, falha explicitamente**

Evidência: o mini **erra os campos que importam** em **30% dos tickets** da amostra. Num ticket com nota fiscal, devolve o número da nota (`#530720`) como número do pedido (`#605065` é o certo), o que aconteceu em 16% da amostra; e perdeu o produto em todos os 37 tickets que citavam um. O formato continua válido (`#` + 6 dígitos), então a validação da aplicação **não** pegaria o erro. Quem consome é uma automação de troca e devolução **sem revisão humana**: um pedido errado vira troca errada, que custa frete, estoque e cliente. Uma resposta pior é **pior** que nenhuma. Sem large: `503` com `{"detail": "A capacidade helpdesk-extract está indisponível (gateway respondeu 500)"}`, e a automação pode tentar de novo depois ou encaminhar para um humano.

## Consequências

- Melhor: a queda de um provider fica transparente para as quatro features (custo: a latência das tentativas, ~2–3 s); sem nenhum large, o comportamento de cada feature é uma decisão de produto registrada, não um acidente.
- Pior: o pior caso de latência cresce com o número de destinos; o orçamento de cada feature precisa caber nele (verificado: F1 com tudo fora do ar, `503` em ~8 s).
- Passa a ser necessário revisar este ADR se o mini mudar ou se um modelo novo entrar: a decisão de cada feature depende da evidência acima.

## Evidência

Tabelas de capacidades e de fallback no README, e testes em [tests/acceptance/](../../tests/acceptance/). Em `/admin/calls`, pela borda:

- Primário da F1 em `error_500`: `gpt-fake-large 500`, `gpt-fake-large 500`, `claude-fake-large 200` → `200` em ~3,8 s.
- Primário da F1 em `timeout`: `gpt-fake-large` (abandonado aos 5 s), `claude-fake-large 200` → `200` em ~6,6 s.
- Primário em `error_429`: 2 tentativas respeitando `Retry-After: 2`, depois o fallback → `200` em ~6,3 s.
- Os dois large em `error_500`: F1, F2 e F3 terminam em `gpt-fake-mini 200`/`claude-fake-mini 200`; a F4 faz 2× `gpt-fake-large 500` e 2× `claude-fake-large 500` e responde `503`, **sem nenhuma chamada a mini**.
