# 0009. Adicionar o serviço `gateway-db` (Postgres) para as virtual keys, orçamentos e limites do gateway

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

O requisito 5 exige que a aplicação use uma chave do próprio gateway (virtual key) e que existam chaves com orçamento e com limite de requisições. No LiteLLM Proxy (ADR [0002](0002-ai-gateway-litellm.md)), virtual keys, gasto por chave e orçamentos ficam num banco Postgres (`DATABASE_URL`). Sem banco, só existe a master key: não há como emitir uma chave por consumidor nem aplicar orçamento. Cada serviço além de `app` e `gateway` precisa ser justificado por um requisito.

## Opções consideradas

1. Sem banco: a aplicação usa a master key; orçamento e limite implementados na aplicação.
2. **Postgres dedicado ao gateway** (`postgres:16-alpine`), só na rede interna do compose.
3. Outro gateway que guarde chaves em arquivo.

## Decisão

Opção 2: serviço `gateway-db`, sem porta exposta no host, usado só pelo `gateway`, com healthcheck (`pg_isready`) do qual o `gateway` depende.

- A opção 1 contraria o requisito 5 (credencial de administração na aplicação; governança fora do gateway) e o ADR [0006](0006-governanca-de-chaves.md).
- A opção 3 trocaria uma ferramenta que entrega todas as capacidades por outra só para evitar um banco.

## Consequências

- Melhor: o gateway entrega virtual keys, orçamento e limites como capacidades nativas, sem código na aplicação.
- Pior: mais um serviço a operar (subida, saúde, volume); a primeira subida do gateway espera as migrações do banco (~30 s).
- O estado fica no volume do container. Para recomeçar do zero (ex.: reexecutar o roteiro de governança com orçamento novo): `docker compose down -v`.

## Evidência

- `docker compose ps`: `gateway-db` saudável; o `gateway` só fica saudável depois dele.
- `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"` responde com a chave persistida (alias `helpdesk-app`, `max_budget: 50.0`).
