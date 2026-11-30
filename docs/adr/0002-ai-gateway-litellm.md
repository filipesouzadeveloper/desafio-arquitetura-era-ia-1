# 0002. Colocar o LiteLLM Proxy como AI Gateway entre a aplicação e os providers

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

Na v1, a aplicação dependia de detalhes concretos e voláteis da IA: dois SDKs (`openai`, `anthropic`), dois formatos de API (Chat Completions e Messages), nomes de modelos físicos, chaves e os padrões de timeout/retry de cada SDK (600 s e 2 retries). Na métrica, isso aparecia como `llm` (Ca = 4, D = 0,80) e `config` (Ca = 6, D = 1,00) na zona de dor. O ADR [0001](0001-politica-de-providers-e-teto-de-gasto.md) exige que credencial, custo e limite fiquem num gateway self-hosted.

O requisito 5 pede, do gateway: capacidades lógicas, credenciais fora da aplicação, troca de modelo por configuração, chaves com orçamento e limite de requisições, timeout, retry com backoff e fallback.

## Opções consideradas

1. Biblioteca dentro da aplicação (ex.: SDK do LiteLLM em Python) fazendo roteamento e fallback.
2. **LiteLLM Proxy** como serviço `gateway` no compose (`ghcr.io/berriai/litellm:v1.102.1`), API compatível com OpenAI.
3. Outro proxy self-hosted (ex.: Envoy AI Gateway, Kong AI) ou um proxy próprio.

## Decisão

Opção 2. O gateway fica **entre a aplicação e os providers**: a aplicação só conhece `http://gateway:4000` e uma virtual key; o gateway conhece providers, modelos físicos, preços, credenciais e políticas. A configuração é versionada em [gateway/config.yaml](../../gateway/config.yaml).

- A opção 1 manteria credenciais e política dentro da aplicação (contraria o ADR 0001) e faria trocar modelo exigir deploy.
- O LiteLLM entrega todas as capacidades do requisito 5 sem código próprio (virtual keys, `max_budget`, `rpm_limit`, `retry_policy`, `fallbacks`, timeout por destino), tem imagem pública testada pelo provider simulado e traduz o formato OpenAI para o Messages da Anthropic, o que permite à aplicação usar **um** cliente (SDK `openai` apontado para o gateway, só em `adapters.gateway`).
- Um proxy próprio (opção 3) seria código a manter sem relação com o problema.

Onde mora cada mecanismo:

| Mecanismo | Onde |
|---|---|
| Capacidades lógicas, modelos físicos, credenciais, preços | gateway (`model_list`) |
| Timeout por tentativa, retry com backoff, fallback técnico e com modelo fraco | gateway (`litellm_params.timeout`, `router_settings`) |
| Orçamento e limite de requisições | gateway (virtual keys no Postgres) |
| Timeout total da chamada (orçamento de latência da feature) e falha explícita `503` | aplicação (`adapters.gateway` + `main.py`) |
| Modo de execução (síncrono, SSE, assíncrono) | aplicação (ADR [0004](0004-modo-de-execucao-por-feature.md)) |

## Consequências

- Melhor: trocar modelo ou provider é mudança de configuração do gateway e restart só dele; a aplicação perdeu um SDK e toda dependência de provider.
- Pior: mais um salto de rede (medido: ~20 ms a mais no primeiro trecho do streaming, 0,80 s direto contra 0,82 s via gateway) e um serviço crítico a operar, que precisa de banco para chaves e orçamentos (ADR [0009](0009-servico-gateway-db.md)).
- Retries passam a existir **só** no gateway: o SDK da aplicação usa `max_retries=0` para não multiplicar tentativas.
- Limitação encontrada: o LiteLLM não conhece o preço dos modelos simulados; sem declarar `input_cost_per_token`/`output_cost_per_token`, o custo seria zero e nenhum orçamento estouraria. Os preços foram declarados no `config.yaml` (âncoras por modelo físico).

## Evidência

- `docker compose ps`: serviço `gateway` saudável; `grep -rE "gpt-fake|claude-fake" app/` vazio.
- `/admin/calls` mostra as chamadas chegando ao provider e modelo configurados no gateway; a troca de modelo do README muda o modelo sem reiniciar o `app`.
- Streaming medido de dentro do compose: primeiro texto 0,80 s direto no provider, 0,82 s via gateway.
