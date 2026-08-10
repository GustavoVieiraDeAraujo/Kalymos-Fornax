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


