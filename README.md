# Cold Start Serverless: Pipeline

## Sumario

- [Papel deste repositorio](#papel-deste-repositorio)
- [Participantes](#participantes)
- [Tecnologias](#tecnologias)
- [Arquitetura: como funciona de ponta a ponta](#arquitetura-como-funciona-de-ponta-a-ponta)
- [Estrategias avaliadas](#estrategias-avaliadas)
- [Perfis de carga](#perfis-de-carga)
- [Ciclo de vida de uma rodada](#ciclo-de-vida-de-uma-rodada)
- [Modelo preditivo](#modelo-preditivo)
- [Validacao e resultados](#validacao-e-resultados)
- [Limitacoes](#limitacoes)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Requisitos](#requisitos)
- [Como executar](#como-executar)

## Papel deste repositorio

Motor de simulacao de eventos discretos que avalia experimentalmente 7
estrategias de pre-aquecimento e desligamento ativo para mitigacao de cold
start em bancos de dados serverless. Parte central do TCC "Avaliacao
Experimental de Estrategias de Pre-Aquecimento e Desligamento Ativo para
Mitigacao de Cold Start em Bancos de Dados Serverless", desenvolvido na
Universidade de Brasilia (UnB).

O motor simula 168 horas (1 semana) de operacao de um banco serverless sob
diferentes perfis de carga derivados de traces reais do Alibaba, aplicando
cada estrategia de gerenciamento e registrando metricas de custo (tempo de
banco ligado + tempo de espera por cold start), latencia (media e maxima
por requisicao), numero de cold starts e percentual de cold starts. Cada
combinacao de estrategia, perfil de carga, timeout de suspensao e semente
de aleatoriedade constitui uma rodada, e os resultados de todas as rodadas
sao persistidos em um banco SQLite para consulta pelo
[`Cold-Start-Serveless-Back-End`](https://github.com/GustavoVieiraDeAraujo/Cold-Start-Serveless-Back-End)
e visualizacao no
[`Cold-Start-Serveless-Front-End`](https://github.com/GustavoVieiraDeAraujo/Cold-Start-Serveless-Front-End).

## Participantes

| Nome | Matricula |
|---|---|
| Gustavo Vieira de Araujo | 211068440 |

## Tecnologias

| Tecnologia | Uso |
|---|---|
| Python 3.12 | Linguagem principal de todo o motor |
| scikit-learn | Treinamento do modelo preditivo RandomForest para a estrategia adaptativa |
| NumPy | Operacoes numericas na simulacao e nos perfis de carga |
| psycopg2 | Cliente PostgreSQL para interacao com o Neon OSS durante a calibracao |
| PyYAML | Leitura do arquivo de configuracao `configuracao.yaml` |
| SQLite | Persistencia dos resultados de todas as rodadas |
| pytest | Framework de testes (84 testes, cobertura acima de 95%) |
| ruff | Lint e formatacao |

## Arquitetura: como funciona de ponta a ponta

O pipeline e dividido em tres etapas que rodam sequencialmente para cada
rodada: configuracao da grade de experimentos, execucao da simulacao e
persistencia dos resultados.

A grade de experimentos e definida no `configuracao.yaml` e combina todos
os valores possiveis de semente, perfil de carga, tempo limite de suspensao
e margem de conservadorismo. Para cada combinacao, o motor executa todas
as 7 estrategias, totalizando centenas de rodadas por execucao completa.

Cada rodada simula 168 horas de operacao segundo-a-segundo: o perfil de
carga gera requisicoes a cada instante, o banco pode estar ligado (resposta
imediata) ou desligado (cold start com penalidade de latencia), e a
estrategia decide quando ligar ou desligar o banco. Ao final, as metricas
agregadas sao gravadas no SQLite.

O trace do Alibaba (`pai_job_table.csv`) alimenta o perfil `pico_comercial`,
que reproduz o padrao real de concentracao de demanda em horario comercial
com queda abrupta a noite, enquanto os perfis `constante` e `esporadico`
servem como controles experimentais.

## Estrategias avaliadas

| Codigo | Nome | Descricao |
|---|---|---|
| E1 | Sempre Ligado | O banco permanece ativo o tempo todo. Baseline de latencia zero e custo maximo. |
| E2 | Scale-to-Zero | Comportamento padrao de bancos serverless: desliga apos um timeout de inatividade e sofre cold start na proxima requisicao. |
| E3 | Pre-Aquecimento Fixo | Liga o banco em horarios pre-definidos (ex: 8h as 18h nos dias uteis) baseados em conhecimento previo do padrao de uso. |
| E4a | Pre-Aquecimento Adaptativo | Usa um modelo RandomForest treinado no historico recente para prever quando havera demanda e ligar o banco preventivamente. |
| E4b | Desligamento Ativo | Em vez de esperar o timeout, preve periodos de ociosidade e desliga o banco proativamente para economizar custo. |
| E4c | Bidirecional | Combina E4a e E4b: preve tanto a demanda futura (para pre-aquecer) quanto a ociosidade (para desligar), atuando nas duas direcoes. |
| E5 | Oracle | Referencia teorica com conhecimento perfeito do futuro. Liga exatamente antes de cada requisicao e desliga no instante em que nao ha mais demanda. Limite inferior de custo mantendo latencia zero. |

## Perfis de carga

| Perfil | Descricao |
|---|---|
| `pico_comercial` | Derivado do trace real do Alibaba. Concentra requisicoes entre 8h e 18h com pico as 11h e queda acentuada a noite e madrugada. |
| `constante` | Taxa uniforme de requisicoes ao longo de todas as 168 horas. Controle experimental sem variacao temporal. |
| `esporadico` | Requisicoes em rajadas curtas separadas por longos intervalos de silencio. Cenario adverso para estrategias reativas. |

## Ciclo de vida de uma rodada

1. O executor le a grade do `configuracao.yaml` e calcula todas as combinacoes
2. Para cada combinacao, instancia a estrategia com seus parametros
3. O perfil de carga gera a sequencia de requisicoes ao longo de 168h
4. A cada requisicao, o motor verifica o estado do banco (ligado/desligado), aplica a latencia correspondente e registra o evento
5. A estrategia e consultada a cada segundo para decidir se liga ou desliga o banco
6. Ao final, as metricas agregadas (custo, latencia, cold starts) sao calculadas e gravadas no SQLite
7. O resultado inclui tambem a lista completa de eventos (instante, latencia, cold_start) para analise granular

## Modelo preditivo

As estrategias E4a, E4b e E4c utilizam um RandomForest treinado em janelas
deslizantes do historico recente de requisicoes. O modelo recebe features
temporais (hora do dia, dia da semana, media movel de requisicoes nas
ultimas N horas) e preve a probabilidade de haver demanda na proxima janela.
A margem de conservadorismo controla o limiar de decisao: valores mais
baixos fazem a estrategia pre-aquecer com mais antecedencia (mais custo,
menos cold starts), enquanto valores mais altos economizam custo ao custo
de eventuais cold starts.

## Validacao e resultados

84 testes automatizados cobrindo todas as estrategias, perfis de carga,
modelo preditivo, executor e persistencia. Cobertura acima de 95%.

Os resultados das simulacoes confirmam o tradeoff esperado: E1 tem custo
maximo e zero cold starts, E2 tem custo minimo mas muitos cold starts, e
as estrategias preditivas (E4a-E4c) encontram pontos intermediarios
dependendo da margem de conservadorismo e do perfil de carga. O Oracle (E5)
estabelece o limite teorico inferior.

## Limitacoes

- A simulacao modela o cold start como uma penalidade fixa de latencia,
  sem capturar a variabilidade real do tempo de inicializacao de um banco
- O modelo preditivo e retreinado do zero a cada rodada, sem transferencia
  de aprendizado entre rodadas
- Os perfis de carga sao deterministicos para uma dada semente, sem
  modelagem de eventos anomalos ou picos imprevistos

## Estrutura do projeto

```
tcc-engine/
  configuracao.yaml        # Grade de experimentos e caminhos
  executar.py              # Ponto de entrada principal
  motor/
    estrategias/           # Implementacao das 7 estrategias (E1-E5)
    perfis/                # Perfis de carga (pico_comercial, constante, esporadico)
    modelos/               # RandomForest e features temporais
    executor.py            # Orquestrador das rodadas
    banco_de_resultados.py # Persistencia SQLite
    simulador.py           # Loop de simulacao segundo-a-segundo
  testes/                  # 84 testes automatizados
  pyproject.toml           # Dependencias e configuracao do projeto
```

## Requisitos

- Python 3.12 ou superior
- Trace do Alibaba (`pai_job_table.csv`) para o perfil `pico_comercial`
- Neon OSS instalado localmente (opcional, apenas para calibracao de latencia real)

## Como executar

```bash
# Instalar dependencias
pip install -e ".[desenvolvimento]"

# Configurar caminhos no configuracao.yaml:
#   - caminho_do_trace_alibaba: caminho para o CSV do Alibaba
#   - caminho_do_banco_de_resultados: onde o resultados.db sera criado

# Executar todos os experimentos
python executar.py

# Executar os testes
pytest

# O arquivo resultados.db sera gerado na raiz do projeto
# Copie-o para o Cold-Start-Serveless-Back-End para servir via API
```
