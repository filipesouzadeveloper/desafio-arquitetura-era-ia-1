# Plano de refatoração: v1-coupled → v2-decoupled

## Objetivo

Tirar da aplicação os detalhes voláteis da IA (provider, modelo físico, formato de API, credencial) e fazê-la depender de **capacidades lógicas** servidas por um AI Gateway, **sem mudar o comportamento externo**: mesmas rotas, mesmos modos de resposta, a suíte `tests/characterization/` passando sem alteração.

Juízes (determinísticos) de cada passo:

1. `pytest tests/characterization -q`: verde, sem alterar a suíte.
2. `python metrics/coupling.py app/helpdesk <nome>`: régua do requisito 3.
3. `grep -rE "gpt-fake|claude-fake|FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/`: vazio.
4. `/admin/calls` do provider: as chamadas continuam indo para os modelos large.

## Ponto de partida (v1-coupled)

| component | Ca | Ce | I | A | D | Zona de dor? |
|---|---|---|---|---|---|---|
| config | 6 | 0 | 0.00 | 0.00 | 1.00 | sim |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 | sim |
| llm | 4 | 1 | 0.20 | 0.00 | 0.80 | sim |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 | não (I = 0,50) |
| classification / extraction / suggestion | 1 | 3 | 0.75 | 0.00 | 0.25 | não |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 | não |
| main | 0 | 5 | 1.00 | 0.00 | 0.00 | não |

## Componentes-alvo e estratégia (plano original)

| Alvo | Problema | Estratégia | Resultado esperado |
|---|---|---|---|
| `llm` | Concreto, volátil (SDKs, formatos, chaves) e com Ca = 4: as features dependem do detalhe | **Inverter a dependência**: criar `ports.py` com o contrato `LLMGateway` (`typing.Protocol`), que é estável e abstrato; o código que chama o gateway vai para `adapters/gateway.py`, que implementa a porta. As features recebem a porta por injeção a partir de `main.py` | `ports` com A = 1 e I = 0 (D = 0); adaptador só importado pela composição (I alto, D baixo); `llm.py` deixa de existir |
| `config` | Ca = 6 e guarda modelo físico, chave e URL de provider | **Remover o volátil**: modelos físicos e chaves saem para o gateway; `config` passa a ter só URL do gateway, chave do gateway (via env) e nomes lógicos das capacidades | Sem nomes físicos nem chaves de provider em `app/`. Continua estável (Ca alto), mas sem nada volátil dentro |
| features (`classification`, `suggestion`, `extraction`, `report`) | Chamam `call_openai`/`call_anthropic`: escolhem provider e formato | **Compor em vez de acoplar**: dependem só de `ports` e `schemas`, recebem o gateway como parâmetro | Ce sem `llm`; nenhuma feature importa o adaptador |
| `tickets` | Leitura do arquivo, lê o caminho de `config` | Manter como está (fora da fronteira de IA) | Inalterado |
| `schemas` | Concreto e muito usado (tipos do contrato HTTP) | Manter: são tipos de valor que só mudam com o contrato | Candidato a "estável por natureza" no ADR da métrica |
| `main` | Rotas | Vira o **ponto de composição**: cria o adaptador e injeta nas features | Único componente que importa o adaptador |

## Critério de pronto (v2-decoupled)

1. Suíte de caracterização verde, sem alteração (`git diff v1-coupled -- tests/characterization/` vazio).
2. Nenhum componente na zona de dor (A < 0,5, I < 0,5, D ≥ 0,5), exceto os declarados no ADR da métrica como estáveis por natureza. O componente que chama o gateway e as features **não** podem ser exceção.
3. O código que chama o gateway fica num único componente, e só o ponto de composição (`main`) o importa.
4. Greps de modelo físico e chave de provider vazios em `app/`; `docker compose exec app env` sem as chaves dos providers.
5. `/admin/calls` mostra os mesmos modelos large da v1 por trás de cada capacidade.

## Gateway nesta etapa (mínimo da v2)

- Serviço `gateway` (LiteLLM Proxy) com `gateway/config.yaml`: 4 capacidades lógicas, cada uma no mesmo modelo large da v1 (os large são equivalentes, e um mini mudaria saídas fixadas pela suíte).
- O serviço `app` deixa de receber o `.env`: recebe só `GATEWAY_URL` e `GATEWAY_API_KEY` (uma virtual key do gateway).
- Governança, retries com backoff e fallback ficam para depois da tag (requisito 5).

## Piloto: componente `llm`

Escolhido por ser o componente da zona de dor que concentra o problema real (D = 0,80, Ca = 4, todo o volátil da IA). Executado exatamente como no plano original:

- `ports.py`: `LLMGateway(Protocol)` com `complete(capability, task, content) -> str`.
- `adapters/gateway.py`: `GatewayClient(LLMGateway)`, o SDK `openai` apontado para o gateway (`GATEWAY_URL`), virtual key `GATEWAY_API_KEY`, `max_retries=0` (retries são responsabilidade do gateway).
- `llm.py` removido; o SDK `anthropic` saiu de `requirements.txt`.
- Features recebem `gateway: LLMGateway` por parâmetro; `main.py` cria o `GatewayClient` e injeta.
- `config.py`: sem chaves nem modelos físicos; agora com URL do gateway e nomes lógicos (`helpdesk-classify` etc.).
- Gateway (LiteLLM) no compose com as 4 capacidades lógicas nos mesmos modelos large da v1; o `app` sem `env_file`, recebendo só `GATEWAY_URL` e `GATEWAY_API_KEY`.

Juízes depois do piloto:

- `pytest tests/characterization -q`: **20 passed**, suíte inalterada.
- Greps de modelo físico/chave em `app/`: vazios. `docker compose exec app env`: só `GATEWAY_URL` e `GATEWAY_API_KEY`.
- `/admin/calls`: `gpt-fake-large` para classify/extract e `claude-fake-large` para suggest/topics, 1 chamada por requisição.

Medição antes e depois do piloto:

| component | Antes (v1): Ca / Ce / I / A / D | Depois do piloto: Ca / Ce / I / A / D |
|---|---|---|
| llm | 4 / 1 / 0.20 / 0.00 / **0.80** (dor) | removido |
| ports | — | 5 / 0 / 0.00 / 1.00 / 0.00 |
| adapters.gateway | — | 1 / 1 / 0.50 / 0.00 / 0.50 |
| config | 6 / 0 / 0.00 / 0.00 / **1.00** (dor) | 6 / 0 / 0.00 / 0.00 / **1.00** (dor) |
| tickets | 1 / 1 / 0.50 / 0.00 / 0.50 | 1 / 1 / 0.50 / 0.00 / 0.50 |
| classification / extraction / suggestion | 1 / 3 / 0.75 / 0.00 / 0.25 | 1 / 3 / 0.75 / 0.00 / 0.25 |
| report | 1 / 4 / 0.80 / 0.00 / 0.20 | 1 / 4 / 0.80 / 0.00 / 0.20 |
| main | 0 / 5 / 1.00 / 0.00 / 0.00 | 0 / 7 / 1.00 / 0.00 / 0.00 |
| schemas | 5 / 0 / 0.00 / 0.00 / 1.00 | 5 / 0 / 0.00 / 0.00 / 1.00 |

O piloto cumpriu o que prometia para `llm`: o volátil virou um adaptador que só a composição conhece (Ca = 1), e o contrato virou uma porta abstrata e estável (D = 0).

## Revisões do plano

### Revisão 1: `config` (motivada pela medição do piloto)

**Plano original:** manter `config` como módulo de configuração, só sem o volátil (modelos físicos e chaves), e aceitar o Ca alto.

**O que a medição mostrou:** mesmo sem nada de provider dentro, `config` continuou com Ca = 6 e D = 1,00. Olhando *por que* o Ca é 6: cada feature importa um módulo global para descobrir o nome da sua capacidade, `tickets` importa para saber o caminho do arquivo, `report` para o tamanho do lote. São **dependências escondidas** num singleton de configuração: a feature não declara o que precisa, vai buscar. Declarar `config` como "estável por natureza" seria usar a exceção da métrica para esconder exatamente esse problema (não é tipo de valor do domínio, é parâmetro de implantação).

**Revisão:** a leitura do ambiente vai para o **ponto de composição** (`main.py`), e cada componente recebe, pelo construtor, o que precisa (capacidade lógica, tamanho do lote, caminho do arquivo). As features viram objetos pequenos (`Classifier`, `ReplySuggester`, `OrderExtractor`, `TopicsReporter`) configurados na composição. `config.py` deixa de existir.

### Revisão 2: `tickets` (consequência da revisão 1)

**Plano original:** manter `tickets` como está.

**O que a análise mostrou:** sem `config`, `tickets` fica com Ce = 0 e Ca = 1 (I = 0, A = 0, D = 1): cairia na zona de dor. E o motivo é real: `report` (feature) depende diretamente de um leitor de arquivo concreto, então não dá para trocar a fonte nem testar o relatório sem o arquivo.

**Revisão:** mesma estratégia do piloto: porta `TicketSource(Protocol)` em `ports.py` e adaptador `adapters/tickets_file.py` (`TicketsFile`), injetado em `TopicsReporter` por `main.py`.

### Estratégia revisada (para escalar)

| Alvo | Estratégia revisada |
|---|---|
| `config` | Removido; o ambiente é lido só em `main.py` (composição) e os parâmetros são injetados |
| `tickets` | Vira `adapters.tickets_file`, que implementa `ports.TicketSource` |
| features | Classes configuradas na composição, dependendo só de `ports` e `schemas` |
| `main` | Composição: lê o ambiente, cria adaptadores e features, define as rotas |
| `schemas` | Mantido; declarado como estável por natureza no ADR da métrica |

## Handoff para o agente

**Agente:** Claude Code (modelo Claude Opus 5.5), na extensão do VS Code, com acesso ao repositório, ao Docker e ao terminal. A pessoa de arquitetura aprova cada fase antes de o agente começar e revisa a evidência ao final de cada uma.

**O que foi entregue ao agente:**

1. O código de `app/` da v1-coupled e o diagnóstico (seção "Diagnóstico da v1" do README).
2. Este plano: alvos, estratégia e critério de pronto.
3. A rede de segurança e a régua: `tests/characterization/` (20 testes, corpo das respostas fixado) e `metrics/coupling.py`.
4. As restrições não negociáveis: não reescrever a aplicação (evoluir `app/`), mesmas rotas e modos de resposta, nenhum nome de modelo físico nem chave de provider em `app/`, um modelo large por trás de cada capacidade, e não desenhar o código em função da fórmula.

**Protocolo de aceite (a cada passo do agente):** só avança se os 4 juízes do topo deste documento passam (suíte, métrica, greps e `/admin/calls`). Qualquer falha devolve o passo. A métrica é lida pelo *motivo* do número, não só pelo número.

**O que foi aceito e o que foi rejeitado:**

| Passo | Resultado | Por quê |
|---|---|---|
| Piloto: `llm` → `ports.LLMGateway` + `adapters.gateway` | **Aceito** | Suíte 20/20 inalterada; `llm` (D = 0,80) substituído por `ports` (D = 0) + adaptador (Ca = 1, só `main`); greps vazios; `/admin/calls` com os mesmos large |
| Estratégia original para `config` ("manter só com nomes lógicos") | **Rejeitado pela métrica** | D continuou 1,00 com Ca = 6. Gerou a Revisão 1 |
| Saída fácil: declarar `config` "estável por natureza" | **Rejeitado** | `config` não é tipo de valor do domínio: são parâmetros de implantação lidos de um singleton global. Usar a exceção esconderia o acoplamento que a métrica apontou |
| Escala, 1ª execução: `git rm tickets.py config.py` | **Rejeitado antes dos juízes** | O `git rm` abortou (o `config.py` tinha alterações locais do piloto), então os dois módulos antigos continuavam no disco. Pego ao listar a árvore antes de medir: deixaria componentes mortos inflando a métrica. Refeito com remoção forçada e conferido |
| Escala: features como classes injetáveis, `TicketSource` + `adapters.tickets_file`, ambiente lido só em `main.py` | **Aceito** | Suíte 20/20 inalterada; só `schemas` na zona de dor (declarado no ADR da métrica); greps vazios; subida do zero (`down -v` e `up --wait`) sem passo manual |

## Resultado (v2-decoupled)

| component | Ca | Ce | I | A | D | Observação |
|---|---|---|---|---|---|---|
| adapters.gateway | 1 | 1 | 0.50 | 0.00 | 0.50 | Único componente que chama o gateway; só `main` o importa |
| adapters.tickets_file | 1 | 1 | 0.50 | 0.00 | 0.50 | Implementa `TicketSource` |
| classification / extraction / report / suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 | Dependem só de `ports` e `schemas` |
| main | 0 | 7 | 1.00 | 0.00 | 0.00 | Ponto de composição |
| ports | 6 | 0 | 0.00 | 1.00 | 0.00 | Contratos estáveis e abstratos, sobre a Main Sequence |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 | Zona de dor pela fórmula; estável por natureza (ADR da métrica) |

Critério de pronto: suíte inalterada e verde, só `schemas` (declarado) na zona de dor, gateway chamado por um único componente importado só pela composição, greps vazios, app sem chaves de provider, `/admin/calls` com os large da v1.
