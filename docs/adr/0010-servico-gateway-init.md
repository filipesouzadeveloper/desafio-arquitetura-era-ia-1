# 0010. Criar as virtual keys com um serviço one-shot `gateway-init`, sem passo manual

- Status: aceita
- Data: 2026-11-30
- Nível: software

## Contexto

As virtual keys do LiteLLM (ADR [0006](0006-governanca-de-chaves.md)) são criadas pela API de administração (`POST /key/generate` com a master key), não pelo `config.yaml`. O critério de aceite exige que `cp .env.example .env && docker compose up -d --build --wait` suba tudo **sem passos manuais adicionais**, e a aplicação precisa da sua chave já válida ao iniciar. Cada serviço além de `app` e `gateway` precisa ser justificado por um requisito.

## Opções consideradas

1. Passo manual documentado no README (`curl /key/generate` depois de subir).
2. A aplicação cria a própria chave ao iniciar (exigiria entregar a master key à aplicação).
3. **Serviço one-shot `gateway-init`** (`curlimages/curl`) que roda [gateway/init-keys.sh](../../gateway/init-keys.sh) depois que o gateway está saudável e termina.

## Decisão

Opção 3.

- O script cria `helpdesk-app`, `demo-budget` e `demo-rpm` com valores fixos de chave (vindos do `.env`), de forma **idempotente**: se a chave já existe (volume reaproveitado), não faz nada.
- O `app` depende de `gateway-init` com `condition: service_completed_successfully`, então só sobe com a chave criada; o `docker compose up --wait` termina com código 0 com o `gateway-init` em `Exited (0)`.
- A opção 1 viola o "sem passos manuais"; a opção 2 dá poder de administração à aplicação.
- O arquivo `.gitattributes` força LF em `*.sh`, para o script rodar no container mesmo em checkout no Windows.

## Consequências

- Melhor: subida reprodutível com um comando; as chaves do roteiro de governança existem sempre.
- Pior: mais um serviço no compose (de vida curta) e um script a manter em sincronia com as políticas do ADR 0006. Mudar os limites de uma chave já criada exige recriar o volume (`docker compose down -v`), porque o script não sobrescreve chaves existentes.

## Evidência

- `docker compose ps -a`: `gateway-init` em `Exited (0)`; `docker compose logs gateway-init` mostra `chave ... criada` (ou `já existe`).
- Subida do zero (`docker compose down -v && docker compose up -d --build --wait`): código de saída 0 em ~40 s, e `curl -s localhost:8000/health` responde 200 em seguida.
