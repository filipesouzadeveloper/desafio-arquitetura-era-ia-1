#!/bin/sh
# Cria as virtual keys do gateway sem passo manual. Idempotente: se a chave já
# existe (volume do banco reaproveitado), não faz nada.
set -eu

GATEWAY="${GATEWAY_URL:-http://gateway:4000}"
AUTH="Authorization: Bearer ${LITELLM_MASTER_KEY}"

create_key() {
  key="$1"
  body="$2"
  if curl -sf -o /dev/null -H "$AUTH" "$GATEWAY/key/info?key=$key"; then
    echo "chave $key já existe"
    return
  fi
  curl -sf -o /dev/null -X POST "$GATEWAY/key/generate" -H "$AUTH" -H "Content-Type: application/json" -d "$body"
  echo "chave $key criada"
}

CAPABILITIES='"helpdesk-classify", "helpdesk-extract", "helpdesk-suggest", "helpdesk-topics"'

# Chave da aplicação: só enxerga as capacidades lógicas e tem o teto mensal de gasto com IA
# do helpdesk (ADR de política corporativa): US$ 50 a cada 30 dias.
create_key "$HELPDESK_APP_KEY" "{
  \"key\": \"$HELPDESK_APP_KEY\", \"key_alias\": \"helpdesk-app\",
  \"models\": [$CAPABILITIES], \"max_budget\": 50, \"budget_duration\": \"30d\"
}"

# Roteiro de governança: chave com orçamento mínimo (a 1a chamada consome o orçamento,
# as seguintes são recusadas pelo gateway, sem chegar ao provider).
create_key "$DEMO_BUDGET_KEY" "{
  \"key\": \"$DEMO_BUDGET_KEY\", \"key_alias\": \"demo-budget\",
  \"models\": [$CAPABILITIES], \"max_budget\": 0.0001
}"

# Roteiro de governança: chave com limite de 2 requisições por minuto.
create_key "$DEMO_RPM_KEY" "{
  \"key\": \"$DEMO_RPM_KEY\", \"key_alias\": \"demo-rpm\",
  \"models\": [$CAPABILITIES], \"rpm_limit\": 2
}"
