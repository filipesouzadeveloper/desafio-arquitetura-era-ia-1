# 0001. Acessar modelos de IA só por um gateway da empresa, com teto mensal de gasto por aplicação

- Status: aceita
- Data: 2026-11-30
- Nível: corporativa

## Contexto

O helpdesk colocou IA em produção sem regra da empresa: cada feature escolheu provider "porque funcionou melhor no teste", as chaves dos providers ficaram na configuração da aplicação, e ninguém sabia quanto se gastava até a conta chegar. O diagnóstico da v1 mostrou o custo disso:

- um relatório do mês que termina em 504 continua consumindo tokens por ~5,5 min sem ninguém para receber (projeção de ~US$ 0,86 por pedido perdido);
- na queda de um provider, metade do helpdesk parou, embora o outro provider tivesse um modelo equivalente;
- credenciais de provider espalhadas por aplicação significam rotação e auditoria espalhadas.

Essas são decisões sobre **qual problema a empresa aceita ter** (quem pode usar quais providers, com qual credencial, até quanto), e valem para qualquer sistema que use IA, não só o helpdesk.

## Opções consideradas

1. Deixar cada time decidir provider, credencial e limite (situação da v1).
2. Política única: providers aprovados (hoje, OpenAI e Anthropic) acessados **somente** por um AI Gateway self-hosted da empresa, que guarda as credenciais; cada aplicação recebe uma chave do gateway com teto mensal de gasto.
3. Contratar um gateway SaaS.

## Decisão

Opção 2.

- Aplicações **não** recebem credenciais de provider; usam uma chave do gateway, emitida por aplicação.
- Todo provider usado precisa ter um equivalente aprovado em outro provider (condição para o fallback técnico, ADR [0005](0005-resiliencia-e-fallback.md)).
- Teto de gasto mensal com IA por aplicação, aplicado pelo gateway: **US$ 50 a cada 30 dias** para o helpdesk (`max_budget: 50`, `budget_duration: 30d` na chave `helpdesk-app`).
- Gateway SaaS (opção 3) descartado: credenciais e dados de tickets sairiam da empresa, e o ambiente precisa subir localmente (inclusive para avaliação e testes).

## Consequências

- Melhor: credencial, custo e limite ficam num único lugar auditável; trocar ou adicionar provider é decisão de plataforma, não de cada time.
- Pior: o gateway passa a ser infraestrutura crítica (se cair, nenhuma IA funciona), e precisa de banco e operação (ADRs [0002](0002-ai-gateway-litellm.md) e [0009](0009-servico-gateway-db.md)).
- Ao estourar o teto, as chamadas do helpdesk são recusadas pelo gateway e as features respondem com falha explícita (`503`); quem aumenta o teto é a governança, não o time.

## Evidência

- `docker compose config` e `docker compose exec app env`: o serviço `app` só recebe `GATEWAY_URL` e `GATEWAY_API_KEY`.
- `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retorna nada.
- Teto da chave do app: `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"` mostra `max_budget: 50.0` e `budget_duration: 30d` (criada por [gateway/init-keys.sh](../../gateway/init-keys.sh)).
