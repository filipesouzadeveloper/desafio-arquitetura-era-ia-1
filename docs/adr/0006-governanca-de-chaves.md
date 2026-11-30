# 0006. Emitir uma virtual key por consumidor, com orçamento e limite de requisições aplicados pelo gateway

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

O ADR [0001](0001-politica-de-providers-e-teto-de-gasto.md) define que credenciais de provider ficam só no gateway e que cada aplicação tem um teto mensal de gasto. O requisito 5 pede ao menos uma chave com orçamento e uma com limite de requisições, e que uma requisição fora do limite seja recusada **antes de chegar ao provider**. Fatos de ferramenta:

- virtual keys, orçamentos e limites do LiteLLM exigem banco (ADR [0009](0009-servico-gateway-db.md));
- sem preço declarado para os modelos simulados, o LiteLLM calcula custo zero e nenhum orçamento estoura;
- as chaves precisam existir sem passo manual (ADR [0010](0010-servico-gateway-init.md)).

## Opções consideradas

1. A aplicação usa a master key do gateway.
2. **Virtual keys por consumidor**, criadas automaticamente, cada uma com escopo de modelos, orçamento e/ou limite.
3. Limites implementados na aplicação (contador próprio).

## Decisão

Opção 2. A master key (`LITELLM_MASTER_KEY`) é só de administração e nunca chega à aplicação.

| Chave | Uso | Modelos permitidos | Orçamento | Limite |
|---|---|---|---|---|
| `helpdesk-app` (`HELPDESK_APP_KEY`) | a aplicação | as 4 capacidades lógicas | US$ 50 a cada 30 dias (teto do ADR 0001) | — |
| `demo-budget` (`DEMO_BUDGET_KEY`) | roteiro de governança | as 4 capacidades | US$ 0,0001 | — |
| `demo-rpm` (`DEMO_RPM_KEY`) | roteiro de governança | as 4 capacidades | — | 2 requisições/min |

- Preços declarados por modelo físico em `gateway/config.yaml` (US$/token, tabela do README do provider), para o custo ser real.
- A opção 1 daria à aplicação poder de administração e não permitiria orçamento por consumidor. A opção 3 espalharia a política de volta pelas aplicações, contra o ADR 0001.
- As chaves de demonstração existem para o roteiro de governança ser executável e verificável sem gastar o orçamento da aplicação.

## Consequências

- Melhor: limites e gasto ficam visíveis e controlados por consumidor, no mesmo lugar; a recusa acontece no gateway, sem custo no provider.
- Pior: o gasto da chave fica no estado do gateway (banco + cache); o orçamento da chave de demonstração é consumido uma vez (para repetir o roteiro do zero: `docker compose down -v`).
- Quando a aplicação estoura o teto, o gateway responde `429 budget_exceeded`, e a aplicação devolve `503` com motivo: falha explícita, não silenciosa.

## Evidência

Roteiro de governança do README (validado numa subida do zero):

- `demo-budget`: `200`, `429`, `429` (`"Budget has been exceeded! ... Max budget: 0.0001"`); `/admin/calls` fica em 1 chamada.
- `demo-rpm`: `200`, `200`, `429`, `429` (`"Rate limit exceeded ... Limit type: requests. Current limit: 2"`); `/admin/calls` fica em 3 chamadas.
