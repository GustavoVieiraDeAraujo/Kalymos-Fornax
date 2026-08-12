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


def gerar_chegadas_esporadico(
    horas_simuladas: int,
    gerador: random.Random,
    taxa_de_rajadas_por_hora: float = 0.4,
    tamanho_minimo_da_rajada: int = 3,
    tamanho_maximo_da_rajada: int = 15,
    intervalo_medio_dentro_da_rajada_segundos: float = 20.0,
) -> list[float]:
    """Rajadas imprevisiveis seguidas de longos periodos de silencio."""
    chegadas = []
    instante = 0.0
    total_segundos = horas_simuladas * 3600
    while instante < total_segundos:
        intervalo_entre_rajadas = gerador.expovariate(taxa_de_rajadas_por_hora / 3600)
        instante += intervalo_entre_rajadas
        if instante >= total_segundos:
            break
        quantidade_na_rajada = gerador.randint(
            tamanho_minimo_da_rajada,
            tamanho_maximo_da_rajada,
        )
        instante_dentro_da_rajada = instante
        for _ in range(quantidade_na_rajada):
            instante_dentro_da_rajada += gerador.expovariate(
                1.0 / intervalo_medio_dentro_da_rajada_segundos,
            )
            if instante_dentro_da_rajada < total_segundos:
                chegadas.append(instante_dentro_da_rajada)
        instante = instante_dentro_da_rajada
    chegadas.sort()
    return chegadas


def carregar_trace_alibaba_pai(
    caminho_do_csv: Path,
    identificador_do_usuario: str,
) -> list[float]:
    """Le o trace real do Alibaba PAI e retorna os instantes de chegada em segundos."""
    chegadas = []
    with open(caminho_do_csv, newline="") as arquivo:
        leitor = csv.DictReader(arquivo)
        for linha in leitor:
            if linha.get("user") == identificador_do_usuario:
                instante = float(linha["start_time"])
                chegadas.append(instante)
    chegadas.sort()
    if not chegadas:
        return chegadas
    primeiro_instante = chegadas[0]
    return [instante - primeiro_instante for instante in chegadas]
