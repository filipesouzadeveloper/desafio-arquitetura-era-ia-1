# 0008. Isolar o gateway e a fonte de tickets atrás de portas, com injeção no ponto de composição

- Status: aceita
- Data: 2026-11-30
- Nível: software

## Contexto

Na v1, cada feature importava `llm` (o código dos dois SDKs) e `config` (modelos físicos, chaves, caminho do arquivo); `report` importava `tickets`, que lia o caminho de `config`. Trocar provider, modelo ou fonte mexia nas features. O critério de aceite exige que o código que chama o gateway fique **num único componente**, que **nenhuma feature o importe**, e que só o ponto de composição dependa dele.

## Opções consideradas

1. Manter um módulo `llm` concreto, só apontado para o gateway (as features continuariam importando o detalhe).
2. Colocar uma classe abstrata dentro do próprio `llm` (sobe A pela fórmula, mas as features continuariam importando o módulo que tem o SDK).
3. **Portas e adaptadores**: contratos em `ports.py` (`typing.Protocol`), implementações em `adapters/`, features recebendo as portas pelo construtor, e `main.py` como único ponto de composição.

## Decisão

Opção 3.

- `ports.py`: `LLMGateway` (`complete` e `stream` por **capacidade lógica**, com timeout), `TicketSource` (`in_period`) e o erro do contrato `GatewayUnavailable`.
- `adapters/gateway.py` (**`GatewayClient`**): **o único componente de `app/` que chama o gateway** (SDK `openai` apontado para `GATEWAY_URL`, `max_retries=0`, tradução de erros do SDK para `GatewayUnavailable`).
- `adapters/tickets_file.py` (`TicketsFile`): leitura de `tickets.jsonl`.
- Features (`Classifier`, `ReplySuggester`, `OrderExtractor`, `TopicsReporter`/`TopicsReportJobs`) dependem só de `ports` e `schemas`; capacidade, timeout e parâmetros chegam pelo construtor.
- `main.py`: lê o ambiente, cria os adaptadores, monta as features e define as rotas. É o único componente que importa `adapters.*`.
- Os adaptadores herdam explicitamente das portas (`class GatewayClient(LLMGateway)`), declarando a implementação de forma verificável, em vez de depender só da tipagem estrutural.
- A opção 2 foi descartada por ser desenho em função da fórmula: tiraria `llm` da zona de dor sem mudar a direção da dependência.

## Consequências

- Melhor: features testáveis sem gateway nem arquivo (basta outra implementação da porta); trocar SDK, gateway ou fonte de tickets mexe num adaptador e na composição, não nas features; o critério "um único componente chama o gateway" é verificável por grep e pela métrica (`adapters.gateway` com Ca = 1, importado só por `main`).
- Pior: mais arquivos e uma camada de indireção; `main.py` concentra a montagem (é o lugar certo para isso, mas cresce com o número de features).

## Evidência

- `grep -rn "openai" app/helpdesk` → só `adapters/gateway.py`.
- `grep -rn "adapters" app/helpdesk --include=*.py` → só `main.py` importa adaptadores.
- [metrics/results/main.csv](../../metrics/results/main.csv): `adapters.gateway` com Ca = 1; features com Ce = 2 (`ports`, `schemas`).
