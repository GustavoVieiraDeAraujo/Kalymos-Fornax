# Cold Start Serverless: Pipeline

## Sumario

- [Papel deste repositorio](#papel-deste-repositorio)
- [Participantes](#participantes)
- [Tecnologias](#tecnologias)
- [Arquitetura: como funciona de ponta a ponta](#arquitetura-como-funciona-de-ponta-a-ponta)
- [Estrategias avaliadas](#estrategias-avaliadas)
- [Perfis de carga](#perfis-de-carga)
- [Cenarios de penalidade de cold start](#cenarios-de-penalidade-de-cold-start)
- [Modelos preditivos](#modelos-preditivos)
- [Metricas coletadas](#metricas-coletadas)
- [Ciclo de vida de uma rodada](#ciclo-de-vida-de-uma-rodada)
- [Execucao paralela](#execucao-paralela)
- [Analise estatistica](#analise-estatistica)
- [Grade experimental](#grade-experimental)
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
5 perfis de carga (incluindo traces reais do Alibaba), 3 cenarios de
penalidade de cold start, 3 modelos preditivos e 7 estrategias de
gerenciamento. Cada combinacao de parametros constitui uma rodada, e os
resultados de todas as rodadas sao persistidos em um banco SQLite para
consulta pelo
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
| SciPy | Testes estatisticos de Friedman, pos-hoc de Nemenyi e intervalos de confianca |
| psycopg2 | Cliente PostgreSQL para interacao com o Neon OSS durante a calibracao |
| PyYAML | Leitura do arquivo de configuracao `configuracao.yaml` |
| SQLite | Persistencia dos resultados de todas as rodadas |
| pytest | Framework de testes (102 testes, cobertura acima de 95%) |
| ruff | Lint e formatacao |

## Arquitetura: como funciona de ponta a ponta

O pipeline e dividido em tres etapas que rodam sequencialmente para cada
rodada: configuracao da grade de experimentos, execucao da simulacao e
persistencia dos resultados.

A grade de experimentos e definida no `configuracao.yaml` e combina todos
os valores possiveis de semente, perfil de carga, tempo limite de suspensao,
margem de conservadorismo, cenario de cold start e modelo preditivo. Para
cada combinacao, o motor executa todas as 7 estrategias, sendo que
estrategias preditivas (E4a, E4b, E4c) sao executadas com cada modelo
preditivo separadamente.

Cada rodada simula 168 horas de operacao: o perfil de carga gera requisicoes
seguindo processos de Poisson com taxas variadas ao longo do dia, o banco
pode estar ligado (resposta imediata) ou desligado (cold start com penalidade
de latencia conforme o cenario), e a estrategia decide quando ligar ou
desligar o banco. Ao final, 20 metricas agregadas sao calculadas e gravadas
no SQLite, incluindo percentis de latencia e metricas de estabilidade.

A execucao e paralelizada com multiprocessing.Pool, utilizando todos os
nucleos disponiveis menos um para manter o sistema responsivo.

## Estrategias avaliadas

| Codigo | Nome | Descricao |
|---|---|---|
| E1 | Sempre Ligado | O banco permanece ativo o tempo todo. Baseline de latencia zero e custo maximo. |
| E2 | Scale-to-Zero | Comportamento padrao de bancos serverless: desliga apos um timeout de inatividade e sofre cold start na proxima requisicao. |
| E3 | Pre-Aquecimento Fixo | Liga o banco em horarios pre-definidos (ex: 8h as 18h nos dias uteis) baseados em conhecimento previo do padrao de uso. |
| E4a | Pre-Aquecimento Adaptativo | Usa um modelo preditivo treinado no historico recente para prever quando havera demanda e ligar o banco preventivamente. |
| E4b | Desligamento Ativo | Em vez de esperar o timeout, preve periodos de ociosidade e desliga o banco proativamente para economizar custo. |
| E4c | Bidirecional | Combina E4a e E4b: preve tanto a demanda futura (para pre-aquecer) quanto a ociosidade (para desligar), atuando nas duas direcoes. |
| E5 | Oracle | Referencia teorica com conhecimento perfeito do futuro. Liga exatamente antes de cada requisicao e desliga no instante em que nao ha mais demanda. Limite inferior de custo mantendo latencia zero. |

## Perfis de carga

| Perfil | Descricao |
|---|---|
| `pico_comercial` | Derivado do trace real do Alibaba. Concentra requisicoes entre 8h e 18h com pico as 11h e queda acentuada a noite e madrugada. |
| `constante` | Taxa uniforme de requisicoes ao longo de todas as 168 horas. Controle experimental sem variacao temporal. |
| `esporadico` | Requisicoes em rajadas curtas separadas por longos intervalos de silencio. Cenario adverso para estrategias reativas. |
| `noturno` | Padrao invertido do comercial: pico entre 20h e 4h, silencio durante o dia. Cenario para cargas de processamento batch. |
| `rajada_periodica` | Rajadas previsiveis em intervalos regulares de 6 horas com duracao de 30 minutos, silencio entre elas. Cenario favoravel a estrategias preditivas. |

## Cenarios de penalidade de cold start

| Cenario | Faixa de latencia | Descricao |
|---|---|---|
| Leve | 0.1 a 0.3 segundos | Bancos com inicializacao rapida ou cache pre-carregado |
| Moderado | 0.3 a 0.8 segundos | Valor padrao, representativo de bancos serverless tipicos |
| Severo | 2.0 a 5.0 segundos | Bancos com carregamento pesado de estado ou conexoes lentas |

## Modelos preditivos

| Modelo | Descricao |
|---|---|
| RandomForest | Regressao baseada em ensemble de arvores de decisao, treinada em janelas deslizantes do historico. Modelo padrao com deteccao de aleatoriedade. |
| Media Movel | Estima o proximo intervalo usando a media dos ultimos 10 intervalos entre requisicoes. Simples e rapido, serve como baseline preditivo. |
| Regressao Linear | Ajusta uma reta aos intervalos recentes para capturar tendencias de aceleracao ou desaceleracao da carga. |

## Metricas coletadas

Cada rodada produz 20 metricas, das quais 9 sao derivadas automaticamente dos eventos:

| Metrica | Tipo | Descricao |
|---|---|---|
| custo_total | basica | Custo agregado (banco ligado + espera por cold start) |
| custo_do_banco_ligado | basica | Custo proporcional ao tempo de banco ativo |
| custo_da_espera_por_cold_start | basica | Custo da latencia acumulada de cold starts |
| custo_normalizado_por_requisicao | derivada | Custo total dividido pelo numero de requisicoes |
| numero_de_cold_starts | basica | Total de cold starts na rodada |
| percentual_de_cold_starts | basica | Fracao de requisicoes que sofreram cold start |
| latencia_media_segundos | basica | Media da latencia de cold start por requisicao |
| latencia_maxima_segundos | basica | Maior latencia observada |
| latencia_p50_segundos | derivada | Mediana (percentil 50) da latencia de cold start |
| latencia_p90_segundos | derivada | Percentil 90 da latencia |
| latencia_p95_segundos | derivada | Percentil 95 da latencia |
| latencia_p99_segundos | derivada | Percentil 99 da latencia |
| tempo_total_ativo_segundos | basica | Tempo total em que o banco ficou ligado |
| numero_de_transicoes_frio_quente | derivada | Quantas vezes o banco transitou de frio para quente |
| tempo_medio_entre_cold_starts_segundos | derivada | Intervalo medio entre cold starts consecutivos |
| tempo_ate_primeiro_cold_start_segundos | derivada | Tempo decorrido ate o primeiro cold start |
| maior_sequencia_sem_cold_start | derivada | Maior sequencia consecutiva de requisicoes sem cold start |
| acuracia_da_decisao_preditiva | basica | Significado depende da estrategia: em E4b/E4c e a **precisao das decisoes de desligamento** (decisoes corretas / decisoes totais de desligar antecipadamente, definicao do pre-projeto); em E4a (que nunca decide desligar) e a fracao de previsoes de gap com erro relativo abaixo de 30%. Nao comparar o valor entre E4a e E4b/E4c -- sao metricas diferentes sob o mesmo nome. |

## Ciclo de vida de uma rodada

1. O executor le a grade do `configuracao.yaml` e calcula todas as combinacoes
2. Para cada combinacao, verifica se ja existe resultado concluido no banco
3. O perfil de carga gera a sequencia de requisicoes ao longo de 168h via processo de Poisson
4. A penalidade de cold start e sorteada conforme o cenario (leve, moderado ou severo)
5. A estrategia decide quando ligar ou desligar o banco, utilizando o modelo preditivo correspondente
6. Ao final, 20 metricas sao calculadas (incluindo percentis e metricas de estabilidade)
7. O resultado e persistido no SQLite com a lista completa de eventos para analise granular

## Execucao paralela

O executor utiliza `multiprocessing.Pool` para distribuir rodadas entre
todos os nucleos disponiveis. Cada rodada e executada em processo isolado
(sem compartilhamento de estado), e os resultados sao salvos no SQLite pelo
processo principal. O numero de processos pode ser configurado no
`configuracao.yaml` (0 = automatico, usa cpu_count - 1).

## Analise estatistica

O modulo `motor/analise_estatistica.py` implementa testes estatisticos para
comparacao rigorosa entre estrategias:

- Teste de Friedman: teste nao parametrico para comparar multiplas
  estrategias pareadas por semente
- Pos-hoc de Nemenyi: identifica quais pares de estrategias diferem
  significativamente, com diferenca critica (CD)
- Delta de Cliff: tamanho de efeito nao parametrico entre dois grupos,
  classificado em insignificante, pequeno, medio ou grande
- Triagem de Morris: analise de sensibilidade via Elementary Effects para
  identificar quais parametros mais influenciam os resultados
- Bootstrap: intervalos de confianca para a media via reamostragem

## Grade experimental

A grade padrao gera todas as combinacoes de:

| Parametro | Valores | Quantidade |
|---|---|---|
| Sementes | 1 a 30 | 30 |
| Perfis de carga | comercial, constante, esporadico, noturno, rajada_periodica | 5 |
| Tempos limite de suspensao | 10, 30, 60, 120, 300, 600 segundos | 6 |
| Margens de conservadorismo | 0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0 | 7 |
| Cenarios de cold start | leve, moderado, severo | 3 |
| Modelos preditivos (E4a/E4b/E4c) | RandomForest, media movel, regressao linear | 3 |

Estrategias nao preditivas (E1, E2, E3, E5) usam o modelo padrao, enquanto
estrategias preditivas (E4a, E4b, E4c) sao testadas com cada modelo separadamente.

## Validacao e resultados

102 testes automatizados cobrindo todas as estrategias, perfis de carga,
cenarios de cold start, modelos preditivos, executor com multiprocessing,
migracao de schema, analise estatistica e persistencia. Cobertura acima de 95%.

## Limitacoes

- A simulacao modela o cold start como uma penalidade de latencia variavel
  conforme o cenario, sem capturar a variabilidade real do processo de
  inicializacao de um banco especifico
- O modelo preditivo e retreinado do zero a cada rodada, sem transferencia
  de aprendizado entre rodadas
- A execucao paralela requer que cada processo abra sua propria conexao
  SQLite, o que pode causar contenção em disco com muitos processos

## Estrutura do projeto

```
tcc-engine/
  configuracao.yaml          # Grade de experimentos e caminhos
  executar.py                # Ponto de entrada principal
  motor/
    modelos.py               # Enums (Estrategia, PerfilDeCarga, CenarioDeColdStart, ModeloPreditivo) e dataclasses
    estrategias.py           # Implementacao das 7 estrategias (E1-E5) com metricas derivadas
    perfis_de_carga.py       # 5 perfis de carga (comercial, constante, esporadico, noturno, rajada_periodica)
    preditor.py              # 3 modelos preditivos (RandomForest, media movel, regressao linear)
    executor.py              # Orquestrador com multiprocessing.Pool
    banco_de_dados.py        # Persistencia SQLite com migracao automatica
    configuracao.py          # Leitura do YAML com cenarios e modelos
    analise_estatistica.py   # Friedman, Nemenyi, Cliff delta, Morris, bootstrap
    controle_neon.py         # Controle do Neon OSS para calibracao
  testes/                    # 102 testes automatizados
  pyproject.toml             # Dependencias e configuracao do projeto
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
#   - numero_de_processos: 0 para automatico, ou um valor fixo

# Executar todos os experimentos
python executar.py

# Executar os testes
pytest

# O arquivo resultados.db sera gerado na raiz do projeto
# Copie-o para o Cold-Start-Serveless-Back-End para servir via API
```

