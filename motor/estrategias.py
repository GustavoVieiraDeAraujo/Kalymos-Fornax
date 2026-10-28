"""Implementacao unificada das sete estrategias de gerenciamento de cold start."""

import random
import numpy as np
from typing import Callable

from motor.modelos import (
    ResultadoDaRodada,
    EventoDeRequisicao,
    CenarioDeColdStart,
    FAIXAS_DE_COLD_START,
)


CUSTO_POR_SEGUNDO_ATIVO = 1.0
CUSTO_DA_ESPERA_POR_SEGUNDO = 20.0 * CUSTO_POR_SEGUNDO_ATIVO


def _sortear_cold_start(
    gerador: random.Random,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> float:
    minimo, maximo = FAIXAS_DE_COLD_START[cenario]
    return gerador.uniform(minimo, maximo)


def _mesclar_janelas_de_atividade(janelas: list[tuple[float, float]]) -> float:
    """Calcula o tempo total ativo mesclando janelas sobrepostas."""
    if not janelas:
        return 0.0
    janelas_ordenadas = sorted(janelas)
    tempo_total = 0.0
    inicio_atual = janelas_ordenadas[0][0]
    fim_atual = janelas_ordenadas[0][1]
    for inicio, fim in janelas_ordenadas[1:]:
        if inicio <= fim_atual:
            fim_atual = max(fim_atual, fim)
        else:
            tempo_total += fim_atual - inicio_atual
            inicio_atual = inicio
            fim_atual = fim
    tempo_total += fim_atual - inicio_atual
    return tempo_total


def _calcular_metricas_derivadas(eventos: list[EventoDeRequisicao]) -> dict:
    """Calcula percentis, transicoes e sequencias a partir dos eventos."""
    latencias_de_cold_start = [
        evento.latencia_cold_start_segundos
        for evento in eventos
        if evento.houve_cold_start
    ]
    if latencias_de_cold_start:
        array_latencias = np.array(latencias_de_cold_start)
        percentil_50 = float(np.percentile(array_latencias, 50))
        percentil_90 = float(np.percentile(array_latencias, 90))
        percentil_95 = float(np.percentile(array_latencias, 95))
        percentil_99 = float(np.percentile(array_latencias, 99))
    else:
        percentil_50 = 0.0
        percentil_90 = 0.0
        percentil_95 = 0.0
        percentil_99 = 0.0

    transicoes_frio_quente = 0
    for indice in range(1, len(eventos)):
        anterior_frio = eventos[indice - 1].houve_cold_start
        atual_quente = not eventos[indice].houve_cold_start
        if anterior_frio and atual_quente:
            transicoes_frio_quente += 1

    instantes_de_cold_start = [
        evento.instante_segundos
        for evento in eventos
        if evento.houve_cold_start
    ]
    if len(instantes_de_cold_start) >= 2:
        intervalos = [
            instantes_de_cold_start[i] - instantes_de_cold_start[i - 1]
            for i in range(1, len(instantes_de_cold_start))
        ]
        tempo_medio_entre_cold_starts = sum(intervalos) / len(intervalos)
    else:
        tempo_medio_entre_cold_starts = 0.0

    tempo_ate_primeiro_cold_start = 0.0
    for evento in eventos:
        if evento.houve_cold_start:
            tempo_ate_primeiro_cold_start = evento.instante_segundos
            break

    sequencia_atual = 0
    maior_sequencia = 0
    for evento in eventos:
        if not evento.houve_cold_start:
            sequencia_atual += 1
            maior_sequencia = max(maior_sequencia, sequencia_atual)
        else:
            sequencia_atual = 0

    return {
        "latencia_p50_segundos": percentil_50,
        "latencia_p90_segundos": percentil_90,
        "latencia_p95_segundos": percentil_95,
        "latencia_p99_segundos": percentil_99,
        "numero_de_transicoes_frio_quente": transicoes_frio_quente,
        "tempo_medio_entre_cold_starts_segundos": tempo_medio_entre_cold_starts,
        "tempo_ate_primeiro_cold_start_segundos": tempo_ate_primeiro_cold_start,
        "maior_sequencia_sem_cold_start": maior_sequencia,
    }


def _construir_resultado(
    eventos: list[EventoDeRequisicao],
    tempo_total_ativo_segundos: float,
    acuracia_do_preditor: float | None = None,
) -> ResultadoDaRodada:
    numero_de_cold_starts = sum(1 for evento in eventos if evento.houve_cold_start)
    tempo_total_de_espera = sum(evento.latencia_cold_start_segundos for evento in eventos)
    latencias = [evento.latencia_cold_start_segundos for evento in eventos if evento.houve_cold_start]
    custo_do_banco_ligado = tempo_total_ativo_segundos * CUSTO_POR_SEGUNDO_ATIVO
    custo_da_espera = tempo_total_de_espera * CUSTO_DA_ESPERA_POR_SEGUNDO
    custo_total = custo_do_banco_ligado + custo_da_espera
    numero_de_requisicoes = len(eventos)

    metricas = _calcular_metricas_derivadas(eventos)

    custo_normalizado = (custo_total / numero_de_requisicoes) if numero_de_requisicoes > 0 else 0.0

    return ResultadoDaRodada(
        eventos=eventos,
        custo_do_banco_ligado=custo_do_banco_ligado,
        custo_da_espera_por_cold_start=custo_da_espera,
        custo_total=custo_total,
        numero_de_cold_starts=numero_de_cold_starts,
        numero_de_requisicoes=numero_de_requisicoes,
        tempo_total_ativo_segundos=tempo_total_ativo_segundos,
        tempo_total_de_espera_segundos=tempo_total_de_espera,
        acuracia_do_preditor=acuracia_do_preditor,
        latencia_maxima_segundos=max(latencias) if latencias else 0.0,
        latencia_media_segundos=(tempo_total_de_espera / numero_de_requisicoes) if numero_de_requisicoes > 0 else 0.0,
        latencia_p50_segundos=metricas["latencia_p50_segundos"],
        latencia_p90_segundos=metricas["latencia_p90_segundos"],
        latencia_p95_segundos=metricas["latencia_p95_segundos"],
        latencia_p99_segundos=metricas["latencia_p99_segundos"],
        numero_de_transicoes_frio_quente=metricas["numero_de_transicoes_frio_quente"],
        tempo_medio_entre_cold_starts_segundos=metricas["tempo_medio_entre_cold_starts_segundos"],
        tempo_ate_primeiro_cold_start_segundos=metricas["tempo_ate_primeiro_cold_start_segundos"],
        maior_sequencia_sem_cold_start=metricas["maior_sequencia_sem_cold_start"],
        custo_normalizado_por_requisicao=custo_normalizado,
    )


def executar_sempre_ligado(
    chegadas: list[float],
    horas_simuladas: int,
) -> ResultadoDaRodada:
    """E1: banco nunca desliga. Zero cold starts, custo maximo."""
    eventos = [
        EventoDeRequisicao(
            instante_segundos=instante,
            houve_cold_start=False,
            banco_estava_ativo=True,
        )
        for instante in chegadas
    ]
    tempo_total = horas_simuladas * 3600.0
    return _construir_resultado(eventos, tempo_total)


def executar_scale_to_zero(
    chegadas: list[float],
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> ResultadoDaRodada:
    """E2: banco desliga apos timeout de inatividade, religa sob demanda."""
    eventos = []
    janelas = []
    ativo_ate = -1.0
    for instante in chegadas:
        if instante <= ativo_ate:
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                banco_estava_ativo=True,
            )
        else:
            latencia = _sortear_cold_start(gerador, cenario)
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                houve_cold_start=True,
                banco_estava_ativo=False,
                latencia_cold_start_segundos=latencia,
            )
        eventos.append(evento)
        novo_fim = instante + tempo_limite_de_suspensao
        janelas.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    return _construir_resultado(eventos, tempo_total_ativo)


def executar_pre_aquecimento_fixo(
    chegadas: list[float],
    horas_simuladas: int,
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    janelas_fixas: tuple[tuple[float, float], ...] = ((8.9167, 18.0),),
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> ResultadoDaRodada:
    """E3: banco ligado em horarios fixos predefinidos, reativo fora deles."""
    total_segundos = horas_simuladas * 3600
    intervalos_fixos: list[tuple[float, float]] = []
    dia = 0
    while dia * 86400 < total_segundos:
        for hora_inicio, hora_fim in janelas_fixas:
            inicio = dia * 86400 + hora_inicio * 3600
            fim = dia * 86400 + hora_fim * 3600
            inicio = max(0.0, inicio)
            fim = min(total_segundos, fim)
            if inicio < fim:
                intervalos_fixos.append((inicio, fim))
        dia += 1
    # O corte antecipado abaixo exige ordem crescente por inicio; janelas_fixas
    # pode chegar fora de ordem do chamador, entao garantimos a ordenacao aqui.
    intervalos_fixos.sort()

    def esta_coberto_por_janela_fixa(instante: float) -> bool:
        for inicio, fim in intervalos_fixos:
            if inicio <= instante <= fim:
                return True
            if inicio > instante:
                break
        return False

    eventos = []
    ativo_ate = -1e18
    intervalos_reativos: list[tuple[float, float]] = []
    for instante in chegadas:
        if instante <= ativo_ate or esta_coberto_por_janela_fixa(instante):
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                banco_estava_ativo=True,
            )
        else:
            latencia = _sortear_cold_start(gerador, cenario)
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                houve_cold_start=True,
                banco_estava_ativo=False,
                latencia_cold_start_segundos=latencia,
            )
        eventos.append(evento)
        novo_fim = instante + tempo_limite_de_suspensao
        intervalos_reativos.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
    todos_os_intervalos = intervalos_fixos + intervalos_reativos
    tempo_total_ativo = _mesclar_janelas_de_atividade(todos_os_intervalos)
    return _construir_resultado(eventos, tempo_total_ativo)


def executar_pre_aquecimento_adaptativo(
    chegadas: list[float],
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    funcao_de_previsao: Callable[[list[float], float], float | None],
    antecedencia_do_pre_aquecimento: float = 0.8,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> ResultadoDaRodada:
    """E4a: preditor estima proxima chegada e pre-aquece o banco antes.

    ativo_ate so avanca com chegadas reais; uma pre-aquecimento previsto que
    comeca depois de um gap nunca "pula" o gap fazendo ativo_ate saltar para a
    frente (isso faria uma chegada real que cai justamente nesse gap ser
    classificada erradamente como banco_estava_ativo). A janela de
    pre-aquecimento e checada separadamente em janelas_de_pre_aquecimento, e o
    tempo ativo total e calculado mesclando todas as janelas ao final.
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    janelas_de_pre_aquecimento: list[tuple[float, float]] = []
    historico_de_chegadas: list[float] = []
    previsoes_corretas = 0
    previsoes_totais = 0
    for indice, instante in enumerate(chegadas):
        coberto_por_pre_aquecimento = any(
            inicio <= instante <= fim for inicio, fim in janelas_de_pre_aquecimento
        )
        if instante <= ativo_ate or coberto_por_pre_aquecimento:
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                banco_estava_ativo=True,
            )
        else:
            latencia = _sortear_cold_start(gerador, cenario)
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                houve_cold_start=True,
                banco_estava_ativo=False,
                latencia_cold_start_segundos=latencia,
            )
        eventos.append(evento)
        novo_fim = instante + tempo_limite_de_suspensao
        janelas.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
        historico_de_chegadas.append(instante)
        proxima_chegada_prevista = funcao_de_previsao(historico_de_chegadas, instante)
        if proxima_chegada_prevista is not None:
            previsoes_totais += 1
            if indice + 1 < len(chegadas):
                proxima_real = chegadas[indice + 1]
                erro_relativo = abs(proxima_chegada_prevista - proxima_real) / max(1.0, proxima_real - instante)
                if erro_relativo < 0.3:
                    previsoes_corretas += 1
            inicio_do_pre_aquecimento = proxima_chegada_prevista - antecedencia_do_pre_aquecimento
            if inicio_do_pre_aquecimento > ativo_ate:
                fim_do_pre_aquecimento = inicio_do_pre_aquecimento + tempo_limite_de_suspensao
                janelas.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
                janelas_de_pre_aquecimento.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    acuracia = (previsoes_corretas / previsoes_totais) if previsoes_totais > 0 else None
    return _construir_resultado(eventos, tempo_total_ativo, acuracia)


def executar_desligamento_ativo(
    chegadas: list[float],
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    funcao_de_previsao: Callable[[list[float], float], float | None],
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> ResultadoDaRodada:
    """E4b: preditor estima gap longo e desliga o banco antes do timeout."""
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    historico_de_chegadas: list[float] = []
    previsoes_corretas = 0
    previsoes_totais = 0
    for indice, instante in enumerate(chegadas):
        if instante <= ativo_ate:
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                banco_estava_ativo=True,
            )
        else:
            latencia = _sortear_cold_start(gerador, cenario)
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                houve_cold_start=True,
                banco_estava_ativo=False,
                latencia_cold_start_segundos=latencia,
            )
        eventos.append(evento)
        novo_fim = instante + tempo_limite_de_suspensao
        janelas.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
        historico_de_chegadas.append(instante)
        proxima_chegada_prevista = funcao_de_previsao(historico_de_chegadas, instante)
        if proxima_chegada_prevista is not None:
            previsoes_totais += 1
            if indice + 1 < len(chegadas):
                proxima_real = chegadas[indice + 1]
                erro_relativo = abs(proxima_chegada_prevista - proxima_real) / max(1.0, proxima_real - instante)
                if erro_relativo < 0.3:
                    previsoes_corretas += 1
            intervalo_previsto = proxima_chegada_prevista - instante
            if intervalo_previsto > tempo_limite_de_suspensao * 2:
                desligamento_antecipado = instante + 1.0
                if desligamento_antecipado < ativo_ate:
                    janelas[-1] = (instante, desligamento_antecipado)
                    ativo_ate = desligamento_antecipado
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    acuracia = (previsoes_corretas / previsoes_totais) if previsoes_totais > 0 else None
    return _construir_resultado(eventos, tempo_total_ativo, acuracia)


def executar_bidirecional(
    chegadas: list[float],
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    funcao_de_previsao: Callable[[list[float], float], float | None],
    antecedencia_do_pre_aquecimento: float = 0.8,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> ResultadoDaRodada:
    """E4c: combina pre-aquecimento adaptativo (E4a) com desligamento ativo (E4b).

    Assim como em E4a, ativo_ate so avanca com chegadas reais (ou encolhe com o
    desligamento antecipado, que e seguro por so tornar a classificacao mais
    conservadora). Uma pre-aquecimento previsto nunca faz ativo_ate saltar
    sobre um gap; a cobertura dele e checada separadamente em
    janelas_de_pre_aquecimento.
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    janelas_de_pre_aquecimento: list[tuple[float, float]] = []
    historico_de_chegadas: list[float] = []
    previsoes_corretas = 0
    previsoes_totais = 0
    for indice, instante in enumerate(chegadas):
        coberto_por_pre_aquecimento = any(
            inicio <= instante <= fim for inicio, fim in janelas_de_pre_aquecimento
        )
        if instante <= ativo_ate or coberto_por_pre_aquecimento:
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                banco_estava_ativo=True,
            )
        else:
            latencia = _sortear_cold_start(gerador, cenario)
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                houve_cold_start=True,
                banco_estava_ativo=False,
                latencia_cold_start_segundos=latencia,
            )
        eventos.append(evento)
        novo_fim = instante + tempo_limite_de_suspensao
        janelas.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
        historico_de_chegadas.append(instante)
        proxima_chegada_prevista = funcao_de_previsao(historico_de_chegadas, instante)
        if proxima_chegada_prevista is not None:
            previsoes_totais += 1
            if indice + 1 < len(chegadas):
                proxima_real = chegadas[indice + 1]
                erro_relativo = abs(proxima_chegada_prevista - proxima_real) / max(1.0, proxima_real - instante)
                if erro_relativo < 0.3:
                    previsoes_corretas += 1
            intervalo_previsto = proxima_chegada_prevista - instante
            if intervalo_previsto > tempo_limite_de_suspensao * 2:
                desligamento_antecipado = instante + 1.0
                if desligamento_antecipado < ativo_ate:
                    janelas[-1] = (instante, desligamento_antecipado)
                    ativo_ate = desligamento_antecipado
            inicio_do_pre_aquecimento = proxima_chegada_prevista - antecedencia_do_pre_aquecimento
            if inicio_do_pre_aquecimento > ativo_ate:
                fim_do_pre_aquecimento = inicio_do_pre_aquecimento + tempo_limite_de_suspensao
                janelas.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
                janelas_de_pre_aquecimento.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    acuracia = (previsoes_corretas / previsoes_totais) if previsoes_totais > 0 else None
    return _construir_resultado(eventos, tempo_total_ativo, acuracia)


def executar_sinal_explicito(
    chegadas: list[float],
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    antecedencia_do_pre_aquecimento: float = 0.8,
    desvio_do_ruido_segundos: float = 0.0,
    probabilidade_de_falha_do_sinal: float = 0.0,
    gerador_de_ruido: random.Random | None = None,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
) -> ResultadoDaRodada:
    """E5: usa informacao externa conhecida de antemao (oraculo com ruido opcional).

    Mesma correcao aplicada a E4a/E4c: o pre-aquecimento baseado no sinal (com
    ruido/falha) nunca faz ativo_ate saltar sobre um gap, o que classificaria
    errado uma chegada real que cai justamente nesse intervalo. Hoje
    desvio_do_ruido_segundos e probabilidade_de_falha_do_sinal sao sempre 0 na
    grade real (o sinal e sempre exato), mas a correcao evita o bug se algum
    dia esses parametros forem variados.
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    janelas_de_pre_aquecimento: list[tuple[float, float]] = []
    gerador_ruido = gerador_de_ruido or gerador
    for indice, instante in enumerate(chegadas):
        coberto_por_pre_aquecimento = any(
            inicio <= instante <= fim for inicio, fim in janelas_de_pre_aquecimento
        )
        if instante <= ativo_ate or coberto_por_pre_aquecimento:
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                banco_estava_ativo=True,
            )
        else:
            latencia = _sortear_cold_start(gerador, cenario)
            evento = EventoDeRequisicao(
                instante_segundos=instante,
                houve_cold_start=True,
                banco_estava_ativo=False,
                latencia_cold_start_segundos=latencia,
            )
        eventos.append(evento)
        novo_fim = instante + tempo_limite_de_suspensao
        janelas.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
        if indice + 1 < len(chegadas):
            proxima_chegada_real = chegadas[indice + 1]
            sinal_disponivel = gerador_ruido.random() >= probabilidade_de_falha_do_sinal
            if not sinal_disponivel:
                continue
            if desvio_do_ruido_segundos > 0:
                ruido = gerador_ruido.gauss(0.0, desvio_do_ruido_segundos)
            else:
                ruido = 0.0
            chegada_prevista = proxima_chegada_real + ruido
            inicio_do_pre_aquecimento = chegada_prevista - antecedencia_do_pre_aquecimento
            if inicio_do_pre_aquecimento > ativo_ate:
                fim_do_pre_aquecimento = inicio_do_pre_aquecimento + tempo_limite_de_suspensao
                janelas.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
                janelas_de_pre_aquecimento.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
            elif chegada_prevista + tempo_limite_de_suspensao > ativo_ate:
                extensao = chegada_prevista + tempo_limite_de_suspensao
                janelas.append((ativo_ate, extensao))
                ativo_ate = extensao
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    return _construir_resultado(eventos, tempo_total_ativo)
