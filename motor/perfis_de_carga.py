"""Geradores de perfis de carga sinteticos e leitura de traces reais."""

import csv
import random
from pathlib import Path


def gerar_chegadas_pico_comercial(
    horas_simuladas: int,
    gerador: random.Random,
) -> list[float]:
    """Poisson nao homogeneo: 6/h em horario comercial, 2/h a noite, 0.5/h de madrugada."""
    chegadas = []
    instante = 0.0
    total_segundos = horas_simuladas * 3600
    while instante < total_segundos:
        hora_do_dia = (instante / 3600) % 24
        if 9 <= hora_do_dia < 18:
            taxa_por_hora = 6.0
        elif 6 <= hora_do_dia < 9 or 18 <= hora_do_dia < 23:
            taxa_por_hora = 2.0
        else:
            taxa_por_hora = 0.5
        intervalo = gerador.expovariate(taxa_por_hora / 3600)
        instante += intervalo
        if instante < total_segundos:
            chegadas.append(instante)
    return chegadas


def gerar_chegadas_constante(
    horas_simuladas: int,
    gerador: random.Random,
    taxa_por_hora: float = 2.7,
) -> list[float]:
    """Poisson homogeneo com taxa constante o dia todo."""
    chegadas = []
    instante = 0.0
    total_segundos = horas_simuladas * 3600
    while instante < total_segundos:
        intervalo = gerador.expovariate(taxa_por_hora / 3600)
        instante += intervalo
        if instante < total_segundos:
            chegadas.append(instante)
    return chegadas


