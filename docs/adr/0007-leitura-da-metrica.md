# 0007. Medir o acoplamento com a régua fixa da Main Sequence e declarar `schemas` estável por natureza

- Status: aceita
- Data: 2026-11-30
- Nível: software

## Contexto

Sem número, "isso está acoplado demais" é opinião. O desafio fixa a régua (requisito 3) para que as medições sejam comparáveis: componente = cada `.py` de `app/helpdesk/` (subpastas inclusive, sem `__init__.py`); dependência = import relativo ou absoluto que resolve para outro componente; I = Ce/(Ce+Ca); A = classes `Protocol`/`ABC` ÷ total de classes; D = |A + I − 1|; zona de dor = A < 0,5, I < 0,5 e D ≥ 0,5.

A fórmula tem um ponto cego conhecido: um componente **concreto e muito usado** fica com I ≈ 0 e A = 0, e cai na zona de dor mesmo quando quase nunca muda (ex.: tipos de valor). A métrica aponta onde olhar; o ADR precisa dizer se a estrutura é um problema.

## Opções consideradas

1. Seguir a fórmula cegamente e "consertar" todo ponto na zona de dor (ex.: criar `Protocol`s artificiais em `schemas` ou imports só para mudar I).
2. **Usar a métrica como critério e ler o motivo de cada número**, declarando como exceção só o que é estável por natureza, com justificativa.
3. Mudar a régua (ex.: ignorar `schemas`).

## Decisão

Opção 2, com o script [metrics/coupling.py](../../metrics/coupling.py) aplicando a régua exata nas três medições (v1-coupled, v2-decoupled, main). A opção 1 é desenhar o código em função da fórmula; a opção 3 invalidaria a comparação.

### Exceção declarada: `schemas` (estável por natureza)

`schemas` (Ca = 5, Ce = 0, I = 0, A = 0, D = 1,00) contém só os **tipos de valor do contrato HTTP** (pydantic: `TicketInput`, `Classification`, `OrderData`, `PeriodInput`, `Topic`, `TopicsReport`, `ReportStatus`). Justificativa:

- não tem comportamento nem dependência de nada volátil (nenhum provider, modelo, SDK, configuração ou I/O); importa só `pydantic` e a biblioteca padrão;
- só muda quando **o contrato das features** muda, e o contrato é fixo pelo enunciado ("as quatro features são fixas no que recebem e no resultado que produzem"). Entre v1 e main, a única mudança foi tirar `ReplySuggestion` (a F2 passou a responder em SSE) e acrescentar `ReportStatus` (estado da F3 assíncrona), consequências diretas da decisão de modo de execução;
- abstrair esses tipos (`Protocol` para cada DTO) aumentaria A sem reduzir nenhum acoplamento real.

### Não são exceção (e não precisaram ser)

- **`adapters.gateway`** (o componente que chama o gateway) e **as features** (`classification`, `suggestion`, `extraction`, `report`) estão fora da zona de dor pela estrutura, não por exceção.
- **`adapters.tickets_file`**, para registro: está fora da zona (I = 0,50, D = 0,50) porque importa `ports` para herdar explicitamente de `TicketSource` (ADR [0008](0008-portas-e-adaptadores.md)). Como `TicketSource` é um `typing.Protocol`, essa herança seria opcional: sem ela, o componente ficaria com Ce = 0 e **cairia na zona de dor** (I = 0, D = 1). A herança foi mantida pelo motivo do ADR 0008 (declara a implementação de forma verificável, e o `adapters.gateway` faz o mesmo, já que precisa de `ports` também por `GatewayUnavailable`), **não** para mover o ponto no gráfico. Mesmo que caísse na zona, não seria dor real: é um detalhe concreto que **só o ponto de composição conhece** (Ca = 1), então uma mudança nele não se propaga para nenhuma feature, que é justamente o que a zona de dor tenta apontar.
- **`config`** foi avaliado e **rejeitado** como exceção no piloto ([docs/refactoring-plan.md](../refactoring-plan.md), Revisão 1): era um singleton global de parâmetros de implantação, não um tipo de valor, e declará-lo estável esconderia exatamente a dependência escondida que a métrica apontou. Foi removido (os parâmetros passaram a ser injetados pelo ponto de composição).

### Leitura das três medições

| Componente | v1-coupled (Ca/Ce/I/A/D) | v2-decoupled | main |
|---|---|---|---|
| llm | 4/1/0.20/0.00/**0.80** (dor) | — (substituído) | — |
| config | 6/0/0.00/0.00/**1.00** (dor) | — (removido) | — |
| tickets | 1/1/0.50/0.00/0.50 | — (virou adaptador) | — |
| ports | — | 6/0/0.00/1.00/0.00 | 7/0/0.00/0.67/0.33 |
| adapters.gateway | — | 1/1/0.50/0.00/0.50 | 1/1/0.50/0.00/0.50 |
| adapters.tickets_file | — | 1/1/0.50/0.00/0.50 | 1/1/0.50/0.00/0.50 |
| features (cada) | 1/3–4/0.75–0.80/0.00/0.20–0.25 | 1/2/0.67/0.00/0.33 | 1/2/0.67/0.00/0.33 |
| main | 0/5/1.00/0.00/0.00 | 0/7/1.00/0.00/0.00 | 0/8/1.00/0.00/0.00 |
| schemas | 5/0/0.00/0.00/**1.00** (exceção) | 5/0/0.00/0.00/**1.00** (exceção) | 5/0/0.00/0.00/**1.00** (exceção) |

- **v1**: A = 0 em todo o sistema, ou seja, nenhum contrato. As features dependiam diretamente de `llm` (SDKs, formatos, chaves) e de `config` (modelos físicos), os dois na zona de dor.
- **v2**: `llm` virou `ports` (abstrato e estável, sobre a Main Sequence) + `adapters.gateway` (concreto, conhecido só pela composição). As features passaram de Ce 3–4 para 2 (`ports`, `schemas`). `config` sumiu.
- **main**: `ports` passou de A = 1,00 para 0,67 porque agora declara também o erro do contrato (`GatewayUnavailable`, classe concreta) e ganhou o método `stream` para a F2; continua fora da zona (D = 0,33). `main` ganhou uma dependência (`ports`, para tratar `GatewayUnavailable` como `503`). Os modos de execução (SSE, assíncrono) entraram sem novos componentes na zona de dor.

## Consequências

- Melhor: o critério de pronto da refatoração ficou observável e reprodutível (rodar o script da main sobre um checkout da v1 reproduz o CSV versionado).
- Pior: a métrica não enxerga acoplamento por convenção (ex.: os nomes lógicos das capacidades como strings em `main.py`), que fica coberto pelos greps e pelos testes.
- `schemas` precisa continuar sem comportamento e sem dependências; se ganhar lógica ou I/O, a exceção deixa de valer.

## Evidência

- `python metrics/coupling.py app/helpdesk main` → [metrics/results/main.csv](../../metrics/results/main.csv): só `schemas` na zona de dor.
- `git worktree add ../v1 v1-coupled && python metrics/coupling.py ../v1/app/helpdesk v1-coupled` reproduz [metrics/results/v1-coupled.csv](../../metrics/results/v1-coupled.csv).
