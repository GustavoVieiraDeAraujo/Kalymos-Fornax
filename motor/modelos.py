"""Modelos de dados compartilhados entre todos os modulos do motor."""

from enum import Enum
from dataclasses import field, dataclass


class Estrategia(Enum):
    E1 = "sempre_ligado"
    E2 = "scale_to_zero"
    E3 = "pre_aquecimento_fixo"
    HIST = "hist"
    E4A = "pre_aquecimento_adaptativo"
    E4B = "desligamento_ativo"
    E4C = "bidirecional"
    E5 = "sinal_explicito"


class PerfilDeCarga(Enum):
    COMERCIAL = "pico_comercial"
    CONSTANTE = "constante"
    ESPORADICO = "esporadico"
    NOTURNO = "noturno"
    RAJADA_PERIODICA = "rajada_periodica"
    TRACE_REAL = "trace_real"


class CenarioDeColdStart(Enum):
    LEVE = "leve"
    MODERADO = "moderado"
    SEVERO = "severo"


class ModeloPreditivo(Enum):
    RANDOM_FOREST = "random_forest"
    MEDIA_MOVEL = "media_movel"
    REGRESSAO_LINEAR = "regressao_linear"
    CLASSIFICADOR_BINARIO = "classificador_binario"


class EstadoDaRodada(Enum):
    PENDENTE = "pendente"
    EXECUTANDO = "executando"
    CONCLUIDA = "concluida"
    FALHA = "falha"


FAIXAS_DE_COLD_START = {
    CenarioDeColdStart.LEVE: (0.1, 0.3),
    CenarioDeColdStart.MODERADO: (0.3, 0.8),
    CenarioDeColdStart.SEVERO: (2.0, 5.0),
}


@dataclass
class ConfiguracaoDaRodada:
    semente: int
    estrategia: Estrategia
    perfil_de_carga: PerfilDeCarga
    tempo_limite_de_suspensao_segundos: float
    margem_de_conservadorismo: float
    horas_simuladas: int = 168
    identificador_do_trace: str | None = None
    cenario_de_cold_start: CenarioDeColdStart = CenarioDeColdStart.MODERADO
    modelo_preditivo: ModeloPreditivo = ModeloPreditivo.RANDOM_FOREST
    # Penalidade de custo por segundo de espera causado por cold start.
    # Parametro da analise de sensibilidade do modelo de custo (pre-projeto
    # secao 7, Estagio A): testado em 10, 20 e 40 unidades/s para quantificar
    # como a escolha desse valor afeta a comparacao relativa entre estrategias.
    # 20.0 e o valor de referencia (reflete GPU ociosa durante cold start).
    penalidade_de_cold_start: float = 20.0


@dataclass
class EventoDeRequisicao:
    instante_segundos: float
    houve_cold_start: bool = False
    latencia_cold_start_segundos: float = 0.0
    banco_estava_ativo: bool = True


@dataclass
class ResultadoDaRodada:
    numero_de_cold_starts: int = 0
    numero_de_requisicoes: int = 0
    custo_total: float = 0.0
    tempo_total_ativo_segundos: float = 0.0
    latencia_media_segundos: float = 0.0
    latencia_maxima_segundos: float = 0.0
    tempo_total_de_espera_segundos: float = 0.0
    # Nome deliberadamente neutro: o significado exato depende da estrategia.
    # Em E4b/E4c e a PRECISAO DAS DECISOES DE DESLIGAMENTO (definicao do
    # pre-projeto: decisoes corretas / decisoes totais de desligar
    # antecipadamente). Em E4a (que nunca decide desligar) e a fracao de
    # previsoes de gap com erro relativo abaixo de 30% -- uma nocao de
    # acuracia diferente, ja que nao ha decisao de desligamento para medir.
    acuracia_da_decisao_preditiva: float | None = None
    # Recall das decisoes de desligamento (E4b/E4c): dos gaps reais >= S que
    # ocorreram apos o burn-in, qual fracao o sistema identificou e atuou
    # (desligou antecipadamente). Metrica secundaria do pre-projeto (secao 2):
    # "O recall de desligamento e reportado como metrica secundaria para
    # caracterizar o trade-off entre conservadorismo e economia." None para
    # estrategias que nao fazem desligamento ativo (E1/E2/E3/HIST/E4a/E5).
    recall_de_desligamento: float | None = None
    # Quantas vezes E4b/E4c decidiram desligar antecipadamente (pos burn-in).
    # Distinto de numero_de_cold_starts: um desligamento antecipado correto
    # NAO gera cold start (o banco e re-aquecido a tempo); so os incorretos
    # (gap_real < S) geram cold starts evitaveis. Permite decompor o custo.
    numero_de_desligamentos_antecipados: int = 0
    # {nome_da_feature: importancia}, preenchido depois de executar_* em
    # executor.py (quando o modelo_preditivo e random_forest) via
    # PreditorDeProximaChegada.obter_importancia_das_features() -- pre-projeto
    # secao 8 item 3 ("o trabalho reportara a importancia relativa de cada
    # feature"), nunca implementado antes da auditoria de 08/11/2026.
    importancia_das_features: dict[str, float] | None = None
    custo_do_banco_ligado: float = 0.0
    custo_da_espera_por_cold_start: float = 0.0
    eventos: list[EventoDeRequisicao] = field(default_factory=list)
    latencia_p50_segundos: float = 0.0
    latencia_p90_segundos: float = 0.0
    latencia_p95_segundos: float = 0.0
    latencia_p99_segundos: float = 0.0
    numero_de_transicoes_frio_quente: int = 0
    tempo_medio_entre_cold_starts_segundos: float = 0.0
    tempo_ate_primeiro_cold_start_segundos: float = 0.0
    maior_sequencia_sem_cold_start: int = 0
    custo_normalizado_por_requisicao: float = 0.0

    @property
    def percentual_de_cold_starts(self) -> float:
        if self.numero_de_requisicoes == 0:
            return 0.0
        return 100.0 * self.numero_de_cold_starts / self.numero_de_requisicoes
