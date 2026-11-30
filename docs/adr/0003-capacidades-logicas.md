# 0003. Expor à aplicação capacidades lógicas, uma por feature, mapeadas para modelos físicos no gateway

- Status: aceita
- Data: 2026-11-30
- Nível: solução

## Contexto

Na v1, `config.py` tinha um modelo físico por feature (`CLASSIFICATION_MODEL = "gpt-fake-large"`, …), e trocar o modelo exigia editar código e reconstruir a imagem (dor 4 do diagnóstico: `docker compose restart app` não bastou; foi preciso `--build`). Fatos do provider simulado que pesam no mapeamento:

- os large dos dois providers são equivalentes (mesma saída para a mesma entrada, medido nas 4 tarefas);
- os mini são mais rápidos e baratos, mas pioram de forma diferente por tarefa (classify e topics idênticos ao large; suggest mais curto; extract errado). Ver ADR [0005](0005-resiliencia-e-fallback.md).

## Opções consideradas

1. Um nome lógico por tamanho de modelo (`large`, `mini`) compartilhado pelas features.
2. **Um nome lógico por capacidade/feature** (`helpdesk-classify`, `helpdesk-suggest`, `helpdesk-topics`, `helpdesk-extract`), cada um com seus destinos.
3. Manter o nome físico na aplicação, só movendo-o para variável de ambiente.

## Decisão

Opção 2. A aplicação pede uma **capacidade**; o gateway decide o modelo físico.

| Capacidade lógica | Feature | Primário | Fallback técnico | Modelo fraco |
|---|---|---|---|---|
| `helpdesk-classify` | F1 | `gpt-fake-large` | `claude-fake-large` | `gpt-fake-mini` |
| `helpdesk-suggest` | F2 | `claude-fake-large` | `gpt-fake-large` | `claude-fake-mini` |
| `helpdesk-topics` | F3 | `claude-fake-large` | `gpt-fake-large` | `claude-fake-mini` |
| `helpdesk-extract` | F4 | `gpt-fake-large` | `claude-fake-large` | (nenhum) |

- O primário de cada capacidade é o mesmo provider da v1, para não mudar comportamento na refatoração (os large são equivalentes; um mini mudaria as saídas fixadas pela suíte de caracterização).
- A opção 1 acoplaria features com necessidades diferentes: trocar "o large" para baratear o relatório trocaria também a extração, que não tolera um modelo pior. Uma capacidade por feature permite trocar o modelo de **uma** feature sem afetar as outras, e dar a cada uma sua política de fallback e timeout.
- A opção 3 ainda deixaria a aplicação sabendo que existe "gpt" e "claude" e exigiria reiniciá-la.
- Os destinos de fallback são nomes internos do gateway (`<capacidade>-alt`, `<capacidade>-weak`); a aplicação não os conhece nem os chama.
- Na configuração, cada modelo físico é uma âncora YAML (`*gpt-large`, `*claude-mini`, …) com provider, URL, credencial e preço; trocar o modelo de uma capacidade é trocar uma âncora.

## Consequências

- Melhor: trocar o modelo de uma feature é editar uma linha de `gateway/config.yaml` e rodar `docker compose restart gateway`; a aplicação não é reconstruída nem reiniciada.
- Pior: mais entradas no `model_list` (11 destinos para 4 capacidades) e a responsabilidade de manter o mapeamento coerente com o ADR de fallback.
- Os nomes lógicos viram contrato estável entre aplicação e plataforma: renomear uma capacidade exige mudar os dois lados.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` vazio; os nomes lógicos aparecem só em [app/helpdesk/main.py](../../app/helpdesk/main.py) (ponto de composição).
- Troca verificada: `helpdesk-classify` de `*gpt-large` para `*claude-large` + `docker compose restart gateway` → próxima F1 em `/admin/calls` como `anthropic claude-fake-large classify`, com o `StartedAt` do container `app` inalterado (roteiro em "Troca de modelo" no README).
