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

# Chave da aplicação: só enxerga as capacidades lógicas do helpdesk.
create_key "$HELPDESK_APP_KEY" "{
  \"key\": \"$HELPDESK_APP_KEY\",
  \"key_alias\": \"helpdesk-app\",
  \"models\": [\"helpdesk-classify\", \"helpdesk-extract\", \"helpdesk-suggest\", \"helpdesk-topics\"]
}"
