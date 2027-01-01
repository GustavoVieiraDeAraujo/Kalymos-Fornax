"""Orquestrador que executa rodadas de simulacao e persiste resultados."""

import csv
import json
import os
import time
import random
import signal
import logging
import threading
import traceback
from datetime import datetime
from pathlib import Path
from itertools import product
from multiprocessing import Pool, cpu_count

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    ModeloPreditivo,
    CenarioDeColdStart,
    ResultadoDaRodada,
    ConfiguracaoDaRodada,
)
from motor.preditor import criar_funcao_de_previsao
from motor.banco_de_dados import BancoDeResultados
from motor.perfis_de_carga import (
    gerar_chegadas_noturno,
    gerar_chegadas_constante,
    gerar_chegadas_esporadico,
    gerar_chegadas_pico_comercial,
    gerar_chegadas_rajada_periodica,
    carregar_trace_alibaba_pai,
)
from motor.estrategias import (
    executar_bidirecional,
    executar_sempre_ligado,
    executar_scale_to_zero,
    executar_sinal_explicito,
    executar_desligamento_ativo,
    executar_pre_aquecimento_fixo,
    executar_pre_aquecimento_adaptativo,
    executar_hist,
)

logger = logging.getLogger(__name__)

TAMANHO_DO_LOTE_DE_ESCRITA = 200

# Usuario do trace real Alibaba PAI (cluster-trace-gpu-v2020, pai_job_table)
# selecionado e validado em poc-prewarming/data/README_SELECAO.md: 4689 jobs
# em 61.9 dias (~75.8/dia), mesma ordem de grandeza do padrao sintetico
# (~65-70/dia), escolhido por filtro objetivo de volume (3000-5000 jobs
# totais), nao por inspecao visual do resultado.
IDENTIFICADOR_DO_TRACE_REAL_PADRAO = "b5bf56100cf9"

# Os outros 19 usuarios na mesma faixa de volume (3000-5000 jobs totais,
# mesmo criterio objetivo documentado em poc-prewarming/data/README_SELECAO.md)
# -- ja estavam identificados como "candidatos de validacao de robustez, nao
# testados ainda" desde a selecao original. Usados para a generalizacao
# multi-usuario do Estagio A que o pre-projeto promete (secao 7: "a
# simulacao com traces reais e generalizada para multiplos usuarios
# independentes"), nunca implementada antes da auditoria de 08/11.
IDENTIFICADORES_DE_TRACE_MULTIUSUARIO = [
    "07d5000c817d", "0a91baf066f2", "0db4ac3f62ed", "1480b75a8c96",
    "262fbc8b0c98", "3d5e1fb89ab2", "41f97a75a037", "4d95fa282778",
    "6c545bed7d03", "7dd1a2bf0795", "84d246e538dc", "9cc55781f4a6",
    "aa781180ae8f", "b13fd7656207", "cee22adb1d04", "dcbd95c6bf0f",
    "e953ad4cd5b7", "f134c9ec05e3", "f5440bdf32a5",
]

# Lead time fixo do pre-aquecimento (quantos segundos antes do instante
# previsto o banco comeca a ser aquecido). Nao e varrido no grid search -- e
# so grande o bastante pra cobrir o boot do cold start no cenario "moderado"
# (0.3-0.8s), garantindo que o banco esteja pronto quando a chegada real
# acontecer. O grid search experimental e sobre S (tempo_limite_de_suspensao)
# e tau (margem_de_conservadorismo, a margem de seguranca somada a S na
# decisao de desligar em E4b/E4c).
ANTECEDENCIA_DE_PRE_AQUECIMENTO_PADRAO_SEGUNDOS = 0.8

# Cache do trace Alibaba PAI carregado uma vez no processo pai.
# Workers herdam via fork/CoW sem reler o CSV por rodada (3 min → ~0s).
_CACHE_TRACE: dict[str, list[float]] = {}


def _precarregar_trace(caminho: str) -> None:
    """Lê o CSV inteiro uma vez e indexa por identificador de usuário.

    Chamado no processo pai antes de Pool(); workers herdam o dict via
    copy-on-write, eliminando a leitura de 128 MB por rodada trace_real.
    """
    global _CACHE_TRACE
    if _CACHE_TRACE:
        return
    logger.info("Pré-carregando trace Alibaba PAI em memória (uma vez)...")
    cache: dict[str, list[float]] = {}
    with open(caminho, newline="") as f:
        for linha in csv.reader(f):
            if len(linha) >= 5 and linha[4]:
                try:
                    cache.setdefault(linha[2], []).append(float(linha[4]))
                except ValueError:
                    pass
    for v in cache.values():
        v.sort()
        if v:
            t0 = v[0]
            for i in range(len(v)):
                v[i] -= t0
    _CACHE_TRACE = cache
    logger.info("Trace carregado: %d usuários distintos.", len(_CACHE_TRACE))


def _serializar_eventos(resultado: ResultadoDaRodada) -> str:
    return json.dumps([
        {
            "instante": evento.instante_segundos,
            "cold_start": evento.houve_cold_start,
            "latencia": evento.latencia_cold_start_segundos,
        }
        for evento in resultado.eventos
    ])


def _validar_resultado_standalone(
    configuracao: ConfiguracaoDaRodada,
    resultado: ResultadoDaRodada,
) -> None:
    """Verifica invariantes basicos do resultado. Funcao standalone (nao
    metodo) para poder ser chamada tanto pelo caminho de rodada unica
    (ExecutorDeExperimentos._validar_resultado, que delega pra ca) quanto
    pelo worker de multiprocessing (_executar_rodada_isolada) -- antes só o
    primeiro validava; o caminho real de producao (executar_todas_as_pendentes,
    via Pool) salvava o que o worker devolvesse sem checar nada, o que deixou
    passar rodadas de trace_real com numero_de_requisicoes=0 (identificador_do_trace
    nao configurado) direto como "concluida" sem erro algum."""
    if configuracao.estrategia == Estrategia.E1 and resultado.numero_de_cold_starts != 0:
        raise ValueError("E1 (sempre ligado) nao pode ter cold starts")
    if resultado.numero_de_cold_starts < 0:
        raise ValueError("numero_de_cold_starts nao pode ser negativo")
    if resultado.custo_total < 0:
        raise ValueError("custo_total nao pode ser negativo")
    if resultado.numero_de_requisicoes < 0:
        raise ValueError("numero_de_requisicoes nao pode ser negativo")
    if resultado.numero_de_cold_starts > resultado.numero_de_requisicoes:
        raise ValueError("numero_de_cold_starts nao pode exceder numero_de_requisicoes")
    if resultado.numero_de_requisicoes == 0:
        raise ValueError(
            "numero_de_requisicoes nao pode ser zero (chegadas vazias -- "
            "verifique identificador_do_trace para perfil TRACE_REAL)"
        )


def _executar_rodada_isolada(argumentos: tuple) -> tuple[int, ResultadoDaRodada | None, str, str, str]:
    """Executa uma rodada em processo separado (para multiprocessing).

    A serializacao do eventos_json acontece aqui, dentro do worker, para
    paralelizar esse custo junto com a simulacao (em vez de empilhar tudo
    no processo principal depois).

    Captura o instante de inicio aqui, dentro do worker: o caminho em lote
    (executar_todas_as_pendentes) nunca chamava marcar_como_executando antes
    de processar, entao inicio_da_execucao ficava sempre NULL em producao
    (achado real na auditoria de 08/11 -- so o caminho sequencial via
    executar_rodada gravava isso). Repassar daqui pro lote de escrita evita
    um UPDATE extra por rodada.
    """
    # Workers herdam o handler SIGTERM do pai (que seta _encerrar na cópia local
    # do worker). Sem reset, pool.terminate() envia SIGTERM mas os workers não
    # terminam — apenas setam um Event inútil — e pool.join() bloqueia para sempre.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    inicio = datetime.now().isoformat()
    rodada_id, configuracao_dict, caminho_do_trace, penalidade_de_cold_start = argumentos
    try:
        configuracao = ConfiguracaoDaRodada(
            semente=configuracao_dict["semente"],
            estrategia=Estrategia(configuracao_dict["estrategia"]),
            perfil_de_carga=PerfilDeCarga(configuracao_dict["perfil_de_carga"]),
            horas_simuladas=configuracao_dict["horas_simuladas"],
            margem_de_conservadorismo=configuracao_dict["margem_de_conservadorismo"],
            tempo_limite_de_suspensao_segundos=configuracao_dict["tempo_limite_de_suspensao_segundos"],
            identificador_do_trace=configuracao_dict.get("identificador_do_trace"),
            cenario_de_cold_start=CenarioDeColdStart(configuracao_dict.get("cenario_de_cold_start", "moderado")),
            modelo_preditivo=ModeloPreditivo(configuracao_dict.get("modelo_preditivo", "random_forest")),
            penalidade_de_cold_start=penalidade_de_cold_start,
        )
        gerador = random.Random(configuracao.semente)
        chegadas = _gerar_chegadas_standalone(configuracao, gerador, caminho_do_trace)
        resultado = _executar_estrategia_standalone(configuracao, chegadas, gerador)
        _validar_resultado_standalone(configuracao, resultado)
        eventos_json = _serializar_eventos(resultado)
        return (rodada_id, resultado, eventos_json, "", inicio)
    except Exception:
        return (rodada_id, None, "", traceback.format_exc(), inicio)


def _gerar_chegadas_standalone(
    configuracao: ConfiguracaoDaRodada,
    gerador: random.Random,
    caminho_do_trace: str | None,
) -> list[float]:
    if configuracao.perfil_de_carga == PerfilDeCarga.COMERCIAL:
        return gerar_chegadas_pico_comercial(configuracao.horas_simuladas, gerador)
    if configuracao.perfil_de_carga == PerfilDeCarga.CONSTANTE:
        return gerar_chegadas_constante(configuracao.horas_simuladas, gerador)
    if configuracao.perfil_de_carga == PerfilDeCarga.ESPORADICO:
        return gerar_chegadas_esporadico(configuracao.horas_simuladas, gerador)
    if configuracao.perfil_de_carga == PerfilDeCarga.NOTURNO:
        return gerar_chegadas_noturno(configuracao.horas_simuladas, gerador)
    if configuracao.perfil_de_carga == PerfilDeCarga.RAJADA_PERIODICA:
        return gerar_chegadas_rajada_periodica(configuracao.horas_simuladas, gerador)
    if configuracao.perfil_de_carga == PerfilDeCarga.TRACE_REAL:
        uid = configuracao.identificador_do_trace or ""
        if uid in _CACHE_TRACE:
            return _CACHE_TRACE[uid]
        if caminho_do_trace is None:
            raise ValueError("Caminho do trace nao configurado")
        return carregar_trace_alibaba_pai(Path(caminho_do_trace), uid)
    raise ValueError(f"Perfil desconhecido: {configuracao.perfil_de_carga}")


def _horas_simuladas_efetivas(configuracao: ConfiguracaoDaRodada, chegadas: list[float]) -> int:
    """Para o perfil TRACE_REAL, a duracao de verdade vem dos proprios dados
    (~62 dias), nao do horas_simuladas configurado (168h/7 dias, pensado pros
    perfis sinteticos de Poisson). Sem isso, E1 (sempre ligado) calcularia
    custo so sobre 7 dias enquanto as outras estrategias do mesmo perfil
    cobrem os 62 dias completos via chegadas -- e E3 (horarios fixos) so
    teria janelas fixas geradas pros primeiros 7 dias, tratando tudo depois
    disso como se nao houvesse horario fixo algum. As duas ficariam
    incomparaveis com o resto no perfil trace_real."""
    if configuracao.perfil_de_carga == PerfilDeCarga.TRACE_REAL and chegadas:
        return int(chegadas[-1] // 3600) + 1
    return configuracao.horas_simuladas


def _anexar_importancia_das_features(resultado: ResultadoDaRodada, preditor) -> None:
    """So PreditorDeProximaChegada (RandomForest) expoe importancia nativa de
    feature -- media_movel/regressao_linear nao tem esse conceito (nao sao
    modelos de arvore). Pre-projeto secao 8, item 3."""
    obter = getattr(preditor, "obter_importancia_das_features", None)
    if obter is not None:
        resultado.importancia_das_features = obter()


def _executar_estrategia_standalone(
    configuracao: ConfiguracaoDaRodada,
    chegadas: list[float],
    gerador: random.Random,
) -> ResultadoDaRodada:
    from motor.estrategias import CUSTO_POR_SEGUNDO_ATIVO
    tempo_limite = configuracao.tempo_limite_de_suspensao_segundos
    cenario = configuracao.cenario_de_cold_start
    horas_simuladas = _horas_simuladas_efetivas(configuracao, chegadas)
    custo_da_espera = configuracao.penalidade_de_cold_start * CUSTO_POR_SEGUNDO_ATIVO
    if configuracao.estrategia == Estrategia.E1:
        return executar_sempre_ligado(chegadas, horas_simuladas)
    if configuracao.estrategia == Estrategia.E2:
        return executar_scale_to_zero(chegadas, tempo_limite, gerador, cenario)
    if configuracao.estrategia == Estrategia.E3:
        return executar_pre_aquecimento_fixo(
            chegadas, horas_simuladas, tempo_limite, gerador,
            cenario=cenario,
        )
    if configuracao.estrategia == Estrategia.HIST:
        return executar_hist(chegadas, gerador, cenario=cenario)
    funcao_de_previsao, preditor = criar_funcao_de_previsao(
        configuracao.modelo_preditivo.value,
        horizonte_segundos=tempo_limite,
    )
    # antecedencia_do_pre_aquecimento (quanto tempo antes do instante previsto
    # comecar a esquentar o banco) e um parametro de implementacao fixo, nao a
    # variavel experimental: o grid search do pre-projeto e sobre S e tau (a
    # margem de seguranca somada a S na decisao de desligar), nao sobre o lead
    # time do pre-aquecimento. Antes os dois usavam o mesmo campo
    # (margem_de_conservadorismo), o que tornava S+tau inexistente na pratica
    # (tau so afetava um lead time de pre-aquecimento irrelevante) e nao
    # permitia o grid search real sobre tau.
    antecedencia = ANTECEDENCIA_DE_PRE_AQUECIMENTO_PADRAO_SEGUNDOS
    margem = configuracao.margem_de_conservadorismo
    if configuracao.estrategia == Estrategia.E4A:
        resultado = executar_pre_aquecimento_adaptativo(
            chegadas, tempo_limite, gerador, funcao_de_previsao, antecedencia,
            cenario=cenario,
        )
        _anexar_importancia_das_features(resultado, preditor)
        return resultado
    if configuracao.estrategia == Estrategia.E4B:
        resultado = executar_desligamento_ativo(
            chegadas, tempo_limite, gerador, funcao_de_previsao,
            margem_de_conservadorismo=margem, cenario=cenario,
            custo_da_espera_por_segundo=custo_da_espera,
        )
        _anexar_importancia_das_features(resultado, preditor)
        return resultado
    if configuracao.estrategia == Estrategia.E4C:
        resultado = executar_bidirecional(
            chegadas, tempo_limite, gerador, funcao_de_previsao, antecedencia,
            margem_de_conservadorismo=margem, cenario=cenario,
            custo_da_espera_por_segundo=custo_da_espera,
        )
        _anexar_importancia_das_features(resultado, preditor)
        return resultado
    if configuracao.estrategia == Estrategia.E5:
        return executar_sinal_explicito(
            chegadas, tempo_limite, gerador, antecedencia,
            cenario=cenario,
        )
    raise ValueError(f"Estrategia desconhecida: {configuracao.estrategia}")


class ExecutorDeExperimentos:
    """Gera e executa todas as combinacoes da grade experimental."""

    def __init__(
        self,
        host_do_banco: str = "localhost",
        porta_do_banco: int = 5432,
        nome_do_banco: str = "coldstart",
        usuario_do_banco: str = "coldstart",
        caminho_do_trace: Path | None = None,
    ):
        self.caminho_do_trace = caminho_do_trace
        self.banco = BancoDeResultados(host_do_banco, porta_do_banco, nome_do_banco, usuario_do_banco)
        self.callback_de_progresso = None

    def gerar_grade_de_simulacao(
        self,
        sementes: list[int] | None = None,
        horas_simuladas: int = 168,
        estrategias: list[Estrategia] | None = None,
        perfis: list[PerfilDeCarga] | None = None,
        tempos_limite: list[float] | None = None,
        margens: list[float] | None = None,
        cenarios_de_cold_start: list[CenarioDeColdStart] | None = None,
        modelos_preditivos: list[ModeloPreditivo] | None = None,
    ) -> list[ConfiguracaoDaRodada]:
        """Gera todas as combinacoes da grade experimental."""
        if sementes is None:
            sementes = list(range(1, 31))
        if estrategias is None:
            estrategias = list(Estrategia)
        if perfis is None:
            perfis = [
                PerfilDeCarga.COMERCIAL,
                PerfilDeCarga.CONSTANTE,
                PerfilDeCarga.ESPORADICO,
                PerfilDeCarga.NOTURNO,
                PerfilDeCarga.RAJADA_PERIODICA,
            ]
            # Os sinteticos acima sao um estagio preliminar (pre-projeto,
            # secao de evidencias preliminares); o trace real Alibaba PAI e a
            # base de validacao central da hipotese e precisa estar na grade
            # sempre que houver um caminho de trace configurado -- antes
            # ficava disponivel no motor (carregar_trace_alibaba_pai) mas
            # nunca entrava aqui, entao 0 das rodadas reais rodavam contra
            # dado real.
            if self.caminho_do_trace is not None:
                perfis = perfis + [PerfilDeCarga.TRACE_REAL]
        if tempos_limite is None:
            tempos_limite = [10.0, 30.0, 60.0, 120.0, 300.0, 600.0]
        if margens is None:
            # Escala em segundos, somada a S na decisao de desligamento de
            # E4b/E4c (S + tau); so faz sentido nessa escala porque S vai de
            # 10 a 600s -- a escala antiga (0.25-3.0) era na verdade usada
            # como multiplicador do lead time de pre-aquecimento, um papel
            # diferente que agora e fixo (ANTECEDENCIA_DE_PRE_AQUECIMENTO_PADRAO_SEGUNDOS).
            margens = [0.0, 5.0, 15.0, 30.0, 60.0]
        if cenarios_de_cold_start is None:
            cenarios_de_cold_start = list(CenarioDeColdStart)
        if modelos_preditivos is None:
            modelos_preditivos = list(ModeloPreditivo)

        # Cada estrategia so cruza com as dimensoes que de fato consome (ver
        # motor/estrategias.py): E1 nao usa tempo_limite nem cenario (nunca
        # desliga, nunca tem cold start); so E4b/E4c usam margem (tau) na
        # decisao de desligar; so E4a/E4b/E4c usam modelo_preditivo (as
        # outras nao preveem nada). Cruzar uma dimensao com uma estrategia
        # que a ignora so gera rodadas identicas repetidas (ja confirmado no
        # banco: E1 tinha 18900 linhas das quais so 150 eram distintas).
        estrategias_sem_timeout_nem_cenario = {Estrategia.E1}
        # HIST deriva seu proprio tempo de manter-ligado do histograma de
        # gaps (ver motor/estrategias.py) -- nao usa S como parametro de
        # entrada, mas ainda usa cenario (a severidade do cold start importa
        # pro custo mesmo sem timeout configuravel).
        estrategias_sem_timeout = {Estrategia.HIST}
        estrategias_com_margem = {Estrategia.E4B, Estrategia.E4C}
        estrategias_com_modelo = {Estrategia.E4A, Estrategia.E4B, Estrategia.E4C}

        configuracoes = []
        for semente, estrategia, perfil in product(sementes, estrategias, perfis):
            sem_variacao = estrategia in estrategias_sem_timeout_nem_cenario
            sem_timeout = sem_variacao or estrategia in estrategias_sem_timeout
            tempos_desta_estrategia = [tempos_limite[0]] if sem_timeout else tempos_limite
            cenarios_desta_estrategia = [cenarios_de_cold_start[0]] if sem_variacao else cenarios_de_cold_start
            margens_desta_estrategia = margens if estrategia in estrategias_com_margem else [margens[0]]
            modelos_desta_estrategia = modelos_preditivos if estrategia in estrategias_com_modelo else [modelos_preditivos[0]]
            for tempo_limite, cenario, margem, modelo in product(
                tempos_desta_estrategia, cenarios_desta_estrategia, margens_desta_estrategia, modelos_desta_estrategia,
            ):
                configuracoes.append(ConfiguracaoDaRodada(
                    semente=semente,
                    estrategia=estrategia,
                    perfil_de_carga=perfil,
                    horas_simuladas=horas_simuladas,
                    margem_de_conservadorismo=margem,
                    tempo_limite_de_suspensao_segundos=tempo_limite,
                    identificador_do_trace=(
                        IDENTIFICADOR_DO_TRACE_REAL_PADRAO if perfil == PerfilDeCarga.TRACE_REAL else None
                    ),
                    cenario_de_cold_start=cenario,
                    modelo_preditivo=modelo,
                ))
        return configuracoes

    def gerar_grade_multiusuario_trace_real(
        self,
        sementes: list[int] | None = None,
        tempo_limite: float = 120.0,
        margem: float = 15.0,
        modelo_preditivo: ModeloPreditivo = ModeloPreditivo.RANDOM_FOREST,
        horas_simuladas: int = 168,
    ) -> list[ConfiguracaoDaRodada]:
        """Generalizacao multi-usuario do trace real (Estagio A), conforme o
        pre-projeto (secao 7). Escopo deliberadamente reduzido: so as 5
        estrategias centrais da hipotese (E2 baseline, E4a, E4b, E4c, E5),
        num unico ponto representativo de (S, tau, modelo) em vez do grid
        completo -- repetir todo o grid principal (S x tau x modelo) para
        cada um dos 19 usuarios novos multiplicaria o experimento por ~20x,
        inviavel no tempo disponivel. S=120/tau=15 e o ponto onde E4c mostrou
        o sinal mais forte no usuario original (ver auditoria de 08/11); essa
        checagem valida se esse comportamento se generaliza para outros
        usuarios reais, nao remapeia o espaco de parametros inteiro.
        """
        if sementes is None:
            sementes = list(range(1, 31))
        estrategias_centrais = [Estrategia.E2, Estrategia.E4A, Estrategia.E4B, Estrategia.E4C, Estrategia.E5]
        configuracoes = []
        for semente, estrategia, identificador in product(
            sementes, estrategias_centrais, IDENTIFICADORES_DE_TRACE_MULTIUSUARIO,
        ):
            configuracoes.append(ConfiguracaoDaRodada(
                semente=semente,
                estrategia=estrategia,
                perfil_de_carga=PerfilDeCarga.TRACE_REAL,
                horas_simuladas=horas_simuladas,
                margem_de_conservadorismo=margem if estrategia in (Estrategia.E4B, Estrategia.E4C) else 0.0,
                tempo_limite_de_suspensao_segundos=tempo_limite,
                identificador_do_trace=identificador,
                cenario_de_cold_start=CenarioDeColdStart.MODERADO,
                modelo_preditivo=modelo_preditivo,
            ))
        return configuracoes

    def registrar_grade(self, configuracoes: list[ConfiguracaoDaRodada]) -> int:
        """Registra todas as configuracoes no banco, pulando as ja existentes, em lote."""
        chaves_existentes = self.banco.buscar_chaves_existentes()
        novas = [
            configuracao
            for configuracao in configuracoes
            if (
                configuracao.semente,
                configuracao.estrategia.value,
                configuracao.perfil_de_carga.value,
                configuracao.tempo_limite_de_suspensao_segundos,
                configuracao.margem_de_conservadorismo,
                configuracao.cenario_de_cold_start.value,
                configuracao.modelo_preditivo.value,
                configuracao.identificador_do_trace,
            )
            not in chaves_existentes
        ]
        registradas = self.banco.registrar_rodadas_em_lote(novas)
        logger.info(
            "Registradas %d rodadas novas (de %d configuracoes totais)",
            registradas,
            len(configuracoes),
        )
        return registradas

    def _gerar_chegadas(
        self,
        configuracao: ConfiguracaoDaRodada,
        gerador: random.Random,
    ) -> list[float]:
        caminho = str(self.caminho_do_trace) if self.caminho_do_trace else None
        return _gerar_chegadas_standalone(configuracao, gerador, caminho)

    def _executar_estrategia(
        self,
        configuracao: ConfiguracaoDaRodada,
        chegadas: list[float],
        gerador: random.Random,
    ) -> ResultadoDaRodada:
        return _executar_estrategia_standalone(configuracao, chegadas, gerador)

    def executar_rodada(self, rodada_id: int, configuracao_dict: dict) -> ResultadoDaRodada:
        """Executa uma unica rodada e persiste o resultado."""
        configuracao = ConfiguracaoDaRodada(
            semente=configuracao_dict["semente"],
            estrategia=Estrategia(configuracao_dict["estrategia"]),
            perfil_de_carga=PerfilDeCarga(configuracao_dict["perfil_de_carga"]),
            horas_simuladas=configuracao_dict["horas_simuladas"],
            margem_de_conservadorismo=configuracao_dict["margem_de_conservadorismo"],
            tempo_limite_de_suspensao_segundos=configuracao_dict["tempo_limite_de_suspensao_segundos"],
            identificador_do_trace=configuracao_dict.get("identificador_do_trace"),
            cenario_de_cold_start=CenarioDeColdStart(configuracao_dict.get("cenario_de_cold_start", "moderado")),
            modelo_preditivo=ModeloPreditivo(configuracao_dict.get("modelo_preditivo", "random_forest")),
        )
        self.banco.marcar_como_executando(rodada_id)
        gerador = random.Random(configuracao.semente)
        try:
            chegadas = self._gerar_chegadas(configuracao, gerador)
            resultado = self._executar_estrategia(configuracao, chegadas, gerador)
            self._validar_resultado(configuracao, resultado)
            eventos_json = _serializar_eventos(resultado)
            self.banco.salvar_resultado(rodada_id, resultado, eventos_json)
            logger.info(
                "Rodada %d concluida: %s/%s, %d cold starts de %d requisicoes",
                rodada_id,
                configuracao.estrategia.value,
                configuracao.perfil_de_carga.value,
                resultado.numero_de_cold_starts,
                resultado.numero_de_requisicoes,
            )
            return resultado
        except Exception as erro:
            self.banco.marcar_como_falha(rodada_id, str(erro))
            logger.error("Rodada %d falhou: %s", rodada_id, erro)
            raise

    def _validar_resultado(
        self,
        configuracao: ConfiguracaoDaRodada,
        resultado: ResultadoDaRodada,
    ) -> None:
        """Verifica invariantes basicos do resultado (delega para a funcao
        standalone, que tambem e chamada pelo worker de multiprocessing --
        ver _validar_resultado_standalone).

        Usa excecoes explicitas (nao assert) para que a validacao nunca seja
        pulada, mesmo se o processo for iniciado com PYTHONOPTIMIZE/-O.
        """
        _validar_resultado_standalone(configuracao, resultado)

    def executar_todas_as_pendentes(
        self,
        numero_de_processos: int | None = None,
        idade_minima_para_recuperar_minutos: float = 30.0,
        penalidade_de_cold_start: float = 20.0,
    ) -> dict[str, int]:
        """Executa todas as rodadas pendentes e com falha, usando multiprocessing.

        idade_minima_para_recuperar_minutos e repassado para recuperar_rodadas_presas:
        usar 0 aqui reativaria o bug de uma execucao roubar rodadas de outra
        execucao concorrente ainda ativa (ver docstring de recuperar_rodadas_presas).
        """
        self.banco.recuperar_rodadas_presas(idade_minima_minutos=idade_minima_para_recuperar_minutos)
        rodadas_pendentes = self.banco.buscar_rodadas_pendentes()
        rodadas_com_falha = self.banco.buscar_rodadas_com_falha()
        todas_as_rodadas = rodadas_pendentes + rodadas_com_falha
        total = len(todas_as_rodadas)
        if total == 0:
            return {"total": 0, "concluidas": 0, "falhas": 0}

        if numero_de_processos is None:
            numero_de_processos = max(1, cpu_count() - 1)

        caminho_trace = str(self.caminho_do_trace) if self.caminho_do_trace else None

        # Pré-carrega o CSV de trace uma vez no processo pai; workers herdam via CoW.
        tem_trace_real = any(r["perfil_de_carga"] == "trace_real" for r in todas_as_rodadas)
        if caminho_trace and tem_trace_real:
            _precarregar_trace(caminho_trace)

        argumentos = [
            (rodada["id"], dict(rodada), caminho_trace, penalidade_de_cold_start)
            for rodada in todas_as_rodadas
        ]

        concluidas = 0
        falhas = 0
        lote_de_sucesso: list[tuple[int, ResultadoDaRodada, str, str]] = []
        lote_de_falha: list[tuple[int, str]] = []

        parametros = self.banco.parametros_de_conexao
        self.banco.fechar()

        banco_de_escrita = BancoDeResultados(**parametros)

        def descarregar_lotes() -> None:
            nonlocal concluidas, falhas
            if lote_de_sucesso:
                try:
                    banco_de_escrita.salvar_resultados_em_lote(lote_de_sucesso)
                    concluidas += len(lote_de_sucesso)
                except Exception as erro_salvamento:
                    banco_de_escrita.marcar_varias_como_falha(
                        [(rid, str(erro_salvamento)) for rid, _, _, _ in lote_de_sucesso],
                    )
                    falhas += len(lote_de_sucesso)
                lote_de_sucesso.clear()
            if lote_de_falha:
                banco_de_escrita.marcar_varias_como_falha(lote_de_falha)
                falhas += len(lote_de_falha)
                lote_de_falha.clear()

        # SIGTERM/SIGINT: sinaliza parada graciosa para descarregar o buffer antes de sair.
        _encerrar = threading.Event()
        _handler_anterior_term = signal.getsignal(signal.SIGTERM)
        _handler_anterior_int  = signal.getsignal(signal.SIGINT)

        def _handler_encerramento(*_):
            _encerrar.set()

        signal.signal(signal.SIGTERM, _handler_encerramento)
        signal.signal(signal.SIGINT,  _handler_encerramento)

        # Timeout (segundos) sem nenhum resultado antes de considerar o pool travado.
        # Workers de trace_real levam ~2-3min cada; 10min é conservador o suficiente
        # para cobrir qualquer trace sem matar runs legítimas longas.
        TIMEOUT_WORKER_TRAVADO = 10 * 60

        pool = Pool(processes=numero_de_processos)
        try:
            _ts_ultimo_resultado = [time.monotonic()]

            # Watchdog: desbloqueia o imap_unordered quando _encerrar for setado
            # (SIGTERM/SIGINT) OU quando nenhum resultado chegar por
            # TIMEOUT_WORKER_TRAVADO segundos.
            # Usa SIGKILL após 3s para garantir que os workers morram mesmo que
            # tenham herdado um handler SIGTERM do pai (SIG_DFL já foi resetado
            # nos workers, mas SIGKILL é incontornável).
            def _watchdog():
                while not _encerrar.wait(timeout=30):
                    sem_progresso = time.monotonic() - _ts_ultimo_resultado[0]
                    if sem_progresso > TIMEOUT_WORKER_TRAVADO:
                        logger.warning(
                            "Sem resultado por %.0fs — worker travado, encerrando pool.",
                            sem_progresso,
                        )
                        _encerrar.set()
                        break
                # Pede terminação graciosa e aguarda 3s; qualquer sobrevivente leva SIGKILL.
                pool.terminate()
                time.sleep(3)
                for w in pool._pool:
                    if w.is_alive():
                        try:
                            os.kill(w.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass

            threading.Thread(target=_watchdog, daemon=True).start()

            try:
                for indice, (rodada_id, resultado, eventos_json, erro, inicio) in enumerate(
                    pool.imap_unordered(_executar_rodada_isolada, argumentos),
                ):
                    _ts_ultimo_resultado[0] = time.monotonic()
                    if resultado is not None:
                        lote_de_sucesso.append((rodada_id, resultado, eventos_json, inicio))
                    else:
                        lote_de_falha.append((rodada_id, erro))
                    if len(lote_de_sucesso) + len(lote_de_falha) >= TAMANHO_DO_LOTE_DE_ESCRITA:
                        descarregar_lotes()
                    if self.callback_de_progresso:
                        self.callback_de_progresso(indice + 1, total, rodada_id)
                    if _encerrar.is_set():
                        logger.info("Encerramento solicitado — descarregando buffer antes de sair.")
                        pool.terminate()
                        break
            except Exception as exc:
                # pool.terminate() (pelo watchdog ou pelo handler acima) causa
                # exceção no imap_unordered; só relança se não foi encerramento esperado.
                if not _encerrar.is_set():
                    raise
                logger.debug("Exceção esperada após pool.terminate(): %s", exc)
        finally:
            # Não usar pool.join() aqui: pode bloquear nas threads internas do pool
            # se os workers ainda estiverem vivos. pool.terminate() + SIGKILL no
            # watchdog já garantem que os workers morreram.
            descarregar_lotes()
            signal.signal(signal.SIGTERM, _handler_anterior_term)
            signal.signal(signal.SIGINT,  _handler_anterior_int)
        banco_de_escrita.fechar()

        self.banco = BancoDeResultados(**parametros)
        return {
            "total": total,
            "concluidas": concluidas,
            "falhas": falhas,
        }

    def executar_todas_sequencialmente(self) -> dict[str, int]:
        """Executa sequencialmente todas as rodadas pendentes e com falha."""
        rodadas_pendentes = self.banco.buscar_rodadas_pendentes()
        rodadas_com_falha = self.banco.buscar_rodadas_com_falha()
        todas_as_rodadas = rodadas_pendentes + rodadas_com_falha
        total = len(todas_as_rodadas)
        concluidas = 0
        falhas = 0
        for indice, rodada in enumerate(todas_as_rodadas):
            try:
                self.executar_rodada(rodada["id"], rodada)
                concluidas += 1
            except Exception:
                falhas += 1
            if self.callback_de_progresso:
                self.callback_de_progresso(indice + 1, total, rodada["id"])
        return {
            "total": total,
            "concluidas": concluidas,
            "falhas": falhas,
        }

    def fechar(self) -> None:
        self.banco.fechar()
