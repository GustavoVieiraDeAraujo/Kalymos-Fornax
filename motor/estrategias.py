"""Implementacao unificada das sete estrategias de gerenciamento de cold start."""

import random
from typing import Callable

from motor.modelos import ResultadoDaRodada, EventoDeRequisicao


CUSTO_POR_SEGUNDO_ATIVO = 1.0
CUSTO_DA_ESPERA_POR_SEGUNDO = 20.0 * CUSTO_POR_SEGUNDO_ATIVO


def _sortear_cold_start(gerador: random.Random, minimo: float = 0.3, maximo: float = 0.8) -> float:
    return gerador.uniform(minimo, maximo)


