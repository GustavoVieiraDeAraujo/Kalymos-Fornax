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
# Penalidade de referencia (20 unidades/s) usada como padrao quando a
# penalidade nao vem da configuracao da rodada. O executor sempre passa o
# valor da configuracao; essa constante so e usada nos testes unitarios e
# quando as funcoes sao chamadas diretamente fora do executor.
PENALIDADE_DE_COLD_START_PADRAO = 20.0
CUSTO_DA_ESPERA_POR_SEGUNDO = PENALIDADE_DE_COLD_START_PADRAO * CUSTO_POR_SEGUNDO_ATIVO

# Primeiras N requisicoes de cada rodada: o RandomForest ainda esta imaturo
# (poucos dados de treino), entao E4b/E4c agem como E2 nesse periodo --
# alimentam o preditor mas nao tomam nenhuma decisao de desligamento/
# pre-aquecimento com base nele, conforme o pre-projeto (secao 7,
# "Periodo de burn-in e estrategia de retreino").
REQUISICOES_DE_BURN_IN = 30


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
    """Calcula percentis, transicoes e sequencias a partir dos eventos.

    Os percentis (p50/p90/p95/p99) sao sobre a latencia de TODAS as
    requisicoes, nao so as que tiveram cold start -- e a "latencia P95 de
    todas as consultas" da hipotese central do pre-projeto. latencia_cold_start_segundos
    ja e 0.0 por padrao pra requisicoes quentes (EventoDeRequisicao), entao
    isso ja representa corretamente "latencia adicional por cold start"
    por requisicao sem precisar inventar uma latencia base de query quente:
    quando a maioria das requisicoes e quente, os percentis baixos ficam
    proximos de 0, como deveria ser. Antes, filtrar so os eventos com cold
    start inflava artificialmente os percentis (e mascarava exatamente os
    casos em que uma estrategia reduz bem a frequencia de cold starts, que
    sao os casos que mais interessam pra validar a hipotese)."""
    latencias_de_todas_as_requisicoes = [evento.latencia_cold_start_segundos for evento in eventos]
    if latencias_de_todas_as_requisicoes:
        array_latencias = np.array(latencias_de_todas_as_requisicoes)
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
    acuracia_da_decisao_preditiva: float | None = None,
    recall_de_desligamento: float | None = None,
    numero_de_desligamentos_antecipados: int = 0,
    custo_da_espera_por_segundo: float = CUSTO_DA_ESPERA_POR_SEGUNDO,
) -> ResultadoDaRodada:
    numero_de_cold_starts = sum(1 for evento in eventos if evento.houve_cold_start)
    tempo_total_de_espera = sum(evento.latencia_cold_start_segundos for evento in eventos)
    latencias = [evento.latencia_cold_start_segundos for evento in eventos if evento.houve_cold_start]
    custo_do_banco_ligado = tempo_total_ativo_segundos * CUSTO_POR_SEGUNDO_ATIVO
    custo_da_espera = tempo_total_de_espera * custo_da_espera_por_segundo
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
        acuracia_da_decisao_preditiva=acuracia_da_decisao_preditiva,
        recall_de_desligamento=recall_de_desligamento,
        numero_de_desligamentos_antecipados=numero_de_desligamentos_antecipados,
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


TAMANHO_DA_JANELA_HIST = 50
PERCENTIL_HIST = 99.0
GAPS_MINIMOS_PARA_HISTOGRAMA_HIST = 5


def executar_hist(
    chegadas: list[float],
    gerador: random.Random,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
    percentil: float = PERCENTIL_HIST,
    tamanho_da_janela: int = TAMANHO_DA_JANELA_HIST,
) -> ResultadoDaRodada:
    """HIST (Shahrad et al., USENIX ATC 2020): mantem o banco ligado por uma
    duracao derivada do HISTOGRAMA dos gaps recentes entre requisicoes, em vez
    de um timeout fixo escolhido pelo pesquisador (E2) ou um horario fixo
    (E3). Depois de cada chegada, a janela de manter-ligado e o percentil
    `percentil` (99 por padrao, como no paper original) dos ultimos
    `tamanho_da_janela` gaps observados -- se o workload tem gaps regulares,
    isso aprende um timeout crescente e evita desligar cedo demais; se os
    gaps variam muito, o percentil alto naturalmente mantem uma janela
    generosa.

    Nao tem parametro `tempo_limite_de_suspensao`: a propria ideia do HIST e
    que esse limite emerge dos dados, nao e escolhido de fora -- por isso
    esta estrategia nao varia por S no grid (so por perfil/cenario/semente).

    Enquanto o histograma ainda nao tem `GAPS_MINIMOS_PARA_HISTOGRAMA_HIST`
    amostras (inicio da rodada), usa uma janela de manter-ligado generosa
    (maior gap ja visto, ou um valor alto se ainda nao viu gap nenhum) em vez
    de arriscar cold starts com dados insuficientes -- mesmo espirito do
    burn-in usado em E4b/E4c.
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    gaps: list[float] = []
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
        if indice > 0:
            gaps.append(instante - chegadas[indice - 1])
        amostra = gaps[-tamanho_da_janela:]
        if len(amostra) < GAPS_MINIMOS_PARA_HISTOGRAMA_HIST:
            duracao_de_manter_ligado = max(amostra, default=tempo_limite_de_suspensao_padrao_hist())
        else:
            duracao_de_manter_ligado = float(np.percentile(amostra, percentil))
        novo_fim = instante + duracao_de_manter_ligado
        janelas.append((instante, novo_fim))
        ativo_ate = max(ativo_ate, novo_fim)
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    return _construir_resultado(eventos, tempo_total_ativo)


def tempo_limite_de_suspensao_padrao_hist() -> float:
    """Fallback antes do histograma ter qualquer gap observado -- generoso
    (1h) de proposito, pra nao arriscar um cold start com zero informacao."""
    return 3600.0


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

    So agenda uma NOVA janela de pre-aquecimento se o alvo previsto
    (proxima_chegada_prevista) ainda NAO estiver coberto por ativo_ate ou por
    alguma janela de pre-aquecimento ja agendada. Sem essa checagem, um
    preditor que super-estima o proximo gap (ex: preve +500s quando o real e
    +30s) reagendaria uma nova janela de ~S segundos a CADA chegada seguinte
    (porque ativo_ate so reflete a chegada real, nunca a previsao), e essas
    janelas se acumulariam sem limite, gerando tempo_total_ativo muito maior
    que a propria duracao simulada da rodada. Checar cobertura do ALVO (em vez
    de um "high-water mark" monotonico da ultima janela agendada) garante que
    uma previsao nova e mais precisa nunca fica bloqueada por um compromisso
    antigo e errado que ainda nao expirou. A classificacao de chegadas reais
    como quentes continua feita exclusivamente por janelas_de_pre_aquecimento
    (via coberto_por_pre_aquecimento), entao essa mudanca nao reintroduz o bug
    de ativo_ate pulando um gap real.
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    janelas_de_pre_aquecimento: list[tuple[float, float]] = []
    historico_de_chegadas: list[float] = []
    previsoes_corretas = 0
    previsoes_totais = 0
    for indice, instante in enumerate(chegadas):
        janelas_de_pre_aquecimento = [
            (s, e) for s, e in janelas_de_pre_aquecimento if e >= instante
        ]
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
        if proxima_chegada_prevista is not None and indice >= REQUISICOES_DE_BURN_IN:
            previsoes_totais += 1
            if indice + 1 < len(chegadas):
                proxima_real = chegadas[indice + 1]
                erro_relativo = abs(proxima_chegada_prevista - proxima_real) / max(1.0, proxima_real - instante)
                if erro_relativo < 0.3:
                    previsoes_corretas += 1
            # So vale a pena pre-aquecer para uma chegada que ainda pode
            # acontecer dentro desta rodada; uma previsao alem da ultima
            # chegada real (chegadas[-1]) nunca sera confirmada por nada e so
            # infla tempo_total_ativo com uma janela fantasma no fim da rodada.
            alvo_ja_coberto = proxima_chegada_prevista <= ativo_ate or any(
                inicio <= proxima_chegada_prevista <= fim for inicio, fim in janelas_de_pre_aquecimento
            )
            inicio_do_pre_aquecimento = proxima_chegada_prevista - antecedencia_do_pre_aquecimento
            if proxima_chegada_prevista <= chegadas[-1] and not alvo_ja_coberto:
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
    margem_de_conservadorismo: float = 0.0,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
    custo_da_espera_por_segundo: float = CUSTO_DA_ESPERA_POR_SEGUNDO,
) -> ResultadoDaRodada:
    """E4b: preditor estima gap longo e desliga o banco antes do timeout.

    O limiar de decisao e `S + tau` (tempo_limite_de_suspensao +
    margem_de_conservadorismo), conforme o pre-projeto: desliga so quando o
    gap previsto supera o timeout passivo por uma margem de seguranca.
    acuracia_da_decisao_preditiva (precisao) = decisoes_corretas / decisoes_totais:
    dos casos em que o sistema decidiu desligar, qual fracao tinha gap_real >= S.
    recall_de_desligamento = decisoes_corretas / oportunidades_reais:
    das vezes que gap_real >= S aconteceu, qual fracao o sistema identificou
    e agiu. Metrica secundaria do pre-projeto (secao 2).
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    historico_de_chegadas: list[float] = []
    decisoes_de_desligamento_corretas = 0
    decisoes_de_desligamento_totais = 0
    oportunidades_reais_de_desligamento = 0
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
        if proxima_chegada_prevista is not None and indice >= REQUISICOES_DE_BURN_IN:
            if indice + 1 < len(chegadas):
                gap_real = chegadas[indice + 1] - instante
                if gap_real >= tempo_limite_de_suspensao:
                    oportunidades_reais_de_desligamento += 1
                intervalo_previsto = proxima_chegada_prevista - instante
                if intervalo_previsto > tempo_limite_de_suspensao + margem_de_conservadorismo:
                    decisoes_de_desligamento_totais += 1
                    if gap_real >= tempo_limite_de_suspensao:
                        decisoes_de_desligamento_corretas += 1
                    desligamento_antecipado = instante + 1.0
                    if desligamento_antecipado < ativo_ate:
                        janelas[-1] = (instante, desligamento_antecipado)
                        ativo_ate = desligamento_antecipado
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    precisao = (
        decisoes_de_desligamento_corretas / decisoes_de_desligamento_totais
        if decisoes_de_desligamento_totais > 0 else None
    )
    recall = (
        decisoes_de_desligamento_corretas / oportunidades_reais_de_desligamento
        if oportunidades_reais_de_desligamento > 0 else None
    )
    return _construir_resultado(
        eventos,
        tempo_total_ativo,
        acuracia_da_decisao_preditiva=precisao,
        recall_de_desligamento=recall,
        numero_de_desligamentos_antecipados=decisoes_de_desligamento_totais,
        custo_da_espera_por_segundo=custo_da_espera_por_segundo,
    )


def executar_bidirecional(
    chegadas: list[float],
    tempo_limite_de_suspensao: float,
    gerador: random.Random,
    funcao_de_previsao: Callable[[list[float], float], float | None],
    antecedencia_do_pre_aquecimento: float = 0.8,
    margem_de_conservadorismo: float = 0.0,
    cenario: CenarioDeColdStart = CenarioDeColdStart.MODERADO,
    custo_da_espera_por_segundo: float = CUSTO_DA_ESPERA_POR_SEGUNDO,
) -> ResultadoDaRodada:
    """E4c: combina pre-aquecimento adaptativo (E4a) com desligamento ativo (E4b).

    Assim como em E4a, ativo_ate so avanca com chegadas reais (ou encolhe com o
    desligamento antecipado, que e seguro por so tornar a classificacao mais
    conservadora). Uma pre-aquecimento previsto nunca faz ativo_ate saltar
    sobre um gap; a cobertura dele e checada separadamente em
    janelas_de_pre_aquecimento (so agenda nova janela se o alvo previsto ainda
    nao estiver coberto; ver docstring de executar_pre_aquecimento_adaptativo
    para o cenario de acumulo sem limite que isso evita).

    acuracia_da_decisao_preditiva (precisao) e recall_de_desligamento sao
    calculados da mesma forma que em executar_desligamento_ativo (ver docstring
    de la): precisao = corretas/totais, recall = corretas/oportunidades_reais.
    """
    eventos = []
    ativo_ate = -1e18
    janelas: list[tuple[float, float]] = []
    janelas_de_pre_aquecimento: list[tuple[float, float]] = []
    historico_de_chegadas: list[float] = []
    decisoes_de_desligamento_corretas = 0
    decisoes_de_desligamento_totais = 0
    oportunidades_reais_de_desligamento = 0
    for indice, instante in enumerate(chegadas):
        janelas_de_pre_aquecimento = [
            (s, e) for s, e in janelas_de_pre_aquecimento if e >= instante
        ]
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
        # Burn-in: alimenta o preditor (chamada acima) mas nao age sobre a
        # previsao -- nem desligamento nem pre-aquecimento -- ate acumular
        # REQUISICOES_DE_BURN_IN chegadas reais. Nesse periodo E4c se
        # comporta como E2 puro, conforme o pre-projeto (nao como E4a: as
        # duas metades do bidirecional ficam suspensas juntas).
        if proxima_chegada_prevista is not None and indice >= REQUISICOES_DE_BURN_IN:
            if indice + 1 < len(chegadas):
                gap_real = chegadas[indice + 1] - instante
                if gap_real >= tempo_limite_de_suspensao:
                    oportunidades_reais_de_desligamento += 1
                intervalo_previsto = proxima_chegada_prevista - instante
                if intervalo_previsto > tempo_limite_de_suspensao + margem_de_conservadorismo:
                    decisoes_de_desligamento_totais += 1
                    if gap_real >= tempo_limite_de_suspensao:
                        decisoes_de_desligamento_corretas += 1
                    desligamento_antecipado = instante + 1.0
                    if desligamento_antecipado < ativo_ate:
                        janelas[-1] = (instante, desligamento_antecipado)
                        ativo_ate = desligamento_antecipado
            # Mesmo raciocinio de executar_pre_aquecimento_adaptativo: nao
            # agenda pre-aquecimento para uma previsao alem da ultima chegada
            # real da rodada, nem se o alvo ja estiver coberto.
            alvo_ja_coberto = proxima_chegada_prevista <= ativo_ate or any(
                inicio <= proxima_chegada_prevista <= fim for inicio, fim in janelas_de_pre_aquecimento
            )
            inicio_do_pre_aquecimento = proxima_chegada_prevista - antecedencia_do_pre_aquecimento
            if proxima_chegada_prevista <= chegadas[-1] and not alvo_ja_coberto:
                fim_do_pre_aquecimento = inicio_do_pre_aquecimento + tempo_limite_de_suspensao
                janelas.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
                janelas_de_pre_aquecimento.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    precisao = (
        decisoes_de_desligamento_corretas / decisoes_de_desligamento_totais
        if decisoes_de_desligamento_totais > 0 else None
    )
    recall = (
        decisoes_de_desligamento_corretas / oportunidades_reais_de_desligamento
        if oportunidades_reais_de_desligamento > 0 else None
    )
    return _construir_resultado(
        eventos,
        tempo_total_ativo,
        acuracia_da_decisao_preditiva=precisao,
        recall_de_desligamento=recall,
        numero_de_desligamentos_antecipados=decisoes_de_desligamento_totais,
        custo_da_espera_por_segundo=custo_da_espera_por_segundo,
    )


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
        janelas_de_pre_aquecimento = [
            (s, e) for s, e in janelas_de_pre_aquecimento if e >= instante
        ]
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
            alvo_ja_coberto = chegada_prevista <= ativo_ate or any(
                inicio <= chegada_prevista <= fim for inicio, fim in janelas_de_pre_aquecimento
            )
            inicio_do_pre_aquecimento = chegada_prevista - antecedencia_do_pre_aquecimento
            if not alvo_ja_coberto and inicio_do_pre_aquecimento > ativo_ate:
                fim_do_pre_aquecimento = inicio_do_pre_aquecimento + tempo_limite_de_suspensao
                janelas.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
                janelas_de_pre_aquecimento.append((inicio_do_pre_aquecimento, fim_do_pre_aquecimento))
            elif chegada_prevista + tempo_limite_de_suspensao > ativo_ate:
                extensao = chegada_prevista + tempo_limite_de_suspensao
                janelas.append((ativo_ate, extensao))
                ativo_ate = extensao
    tempo_total_ativo = _mesclar_janelas_de_atividade(janelas)
    return _construir_resultado(eventos, tempo_total_ativo)
