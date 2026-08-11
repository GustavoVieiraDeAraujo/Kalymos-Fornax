"""Modelos de dados compartilhados entre todos os modulos do motor."""

from enum import Enum
from dataclasses import field, dataclass


class Estrategia(Enum):
    E1 = "sempre_ligado"
    E2 = "scale_to_zero"
    E3 = "pre_aquecimento_fixo"
    E4A = "pre_aquecimento_adaptativo"
    E4B = "desligamento_ativo"
    E4C = "bidirecional"
    E5 = "sinal_explicito"


class PerfilDeCarga(Enum):
    COMERCIAL = "pico_comercial"
    CONSTANTE = "constante"
    ESPORADICO = "esporadico"
    TRACE_REAL = "trace_real"


class EstadoDaRodada(Enum):
    PENDENTE = "pendente"
    EXECUTANDO = "executando"
    CONCLUIDA = "concluida"
    FALHA = "falha"


@dataclass
class ConfiguracaoDaRodada:
    semente: int
    estrategia: Estrategia
    perfil_de_carga: PerfilDeCarga
    tempo_limite_de_suspensao_segundos: float
    margem_de_conservadorismo: float
    horas_simuladas: int = 168
    identificador_do_trace: str | None = None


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
    acuracia_do_preditor: float | None = None
    custo_do_banco_ligado: float = 0.0
    custo_da_espera_por_cold_start: float = 0.0
    eventos: list[EventoDeRequisicao] = field(default_factory=list)

    @property
    def percentual_de_cold_starts(self) -> float:
        if self.numero_de_requisicoes == 0:
            return 0.0
        return 100.0 * self.numero_de_cold_starts / self.numero_de_requisicoes
