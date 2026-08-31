"""Orquestrador que executa rodadas de simulacao e persiste resultados."""

import json
import random
import logging
from pathlib import Path
from itertools import product

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    ResultadoDaRodada,
    ConfiguracaoDaRodada,
)
from motor.preditor import criar_funcao_de_previsao
from motor.banco_de_dados import BancoDeResultados
from motor.perfis_de_carga import (
    gerar_chegadas_constante,
    gerar_chegadas_esporadico,
    gerar_chegadas_pico_comercial,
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
)

logger = logging.getLogger(__name__)


class ExecutorDeExperimentos:
    """Gera e executa todas as combinacoes da grade experimental."""

    def __init__(
        self,
        caminho_do_banco: Path = Path("resultados.db"),
        caminho_do_trace: Path | None = None,
    ):
        self.caminho_do_trace = caminho_do_trace
        self.banco = BancoDeResultados(caminho_do_banco)
        self.callback_de_progresso = None

    def gerar_grade_de_simulacao(
        self,
        sementes: list[int] | None = None,
        horas_simuladas: int = 168,
        estrategias: list[Estrategia] | None = None,
        perfis: list[PerfilDeCarga] | None = None,
        tempos_limite: list[float] | None = None,
        margens: list[float] | None = None,
    ) -> list[ConfiguracaoDaRodada]:
        """Gera todas as combinacoes da grade experimental."""
        if sementes is None:
            sementes = list(range(1, 11))
        if estrategias is None:
            estrategias = list(Estrategia)
        if perfis is None:
            perfis = [
                PerfilDeCarga.COMERCIAL,
                PerfilDeCarga.CONSTANTE,
                PerfilDeCarga.ESPORADICO,
            ]
        if tempos_limite is None:
            tempos_limite = [10.0, 60.0, 300.0]
        if margens is None:
            margens = [0.5, 1.0, 2.0]
        configuracoes = []
        for semente, estrategia, perfil, tempo_limite, margem in product(
            sementes, estrategias, perfis, tempos_limite, margens,
        ):
            configuracao = ConfiguracaoDaRodada(
                semente=semente,
                estrategia=estrategia,
                perfil_de_carga=perfil,
                horas_simuladas=horas_simuladas,
                margem_de_conservadorismo=margem,
                tempo_limite_de_suspensao_segundos=tempo_limite,
            )
            configuracoes.append(configuracao)
        return configuracoes

    def registrar_grade(self, configuracoes: list[ConfiguracaoDaRodada]) -> int:
        """Registra todas as configuracoes no banco, pulando as ja concluidas."""
        registradas = 0
        for configuracao in configuracoes:
            if not self.banco.verificar_rodada_ja_existe(configuracao):
                self.banco.registrar_rodada(configuracao)
                registradas += 1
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
        if configuracao.perfil_de_carga == PerfilDeCarga.COMERCIAL:
            return gerar_chegadas_pico_comercial(
                configuracao.horas_simuladas,
                gerador,
            )
        if configuracao.perfil_de_carga == PerfilDeCarga.CONSTANTE:
            return gerar_chegadas_constante(
                configuracao.horas_simuladas,
                gerador,
            )
        if configuracao.perfil_de_carga == PerfilDeCarga.ESPORADICO:
            return gerar_chegadas_esporadico(
                configuracao.horas_simuladas,
                gerador,
            )
        if configuracao.perfil_de_carga == PerfilDeCarga.TRACE_REAL:
            if self.caminho_do_trace is None:
                raise ValueError("Caminho do trace nao configurado")
            return carregar_trace_alibaba_pai(
                self.caminho_do_trace,
                configuracao.identificador_do_trace or "",
            )
        raise ValueError(f"Perfil desconhecido: {configuracao.perfil_de_carga}")

    def _executar_estrategia(
        self,
        configuracao: ConfiguracaoDaRodada,
        chegadas: list[float],
        gerador: random.Random,
    ) -> ResultadoDaRodada:
        tempo_limite = configuracao.tempo_limite_de_suspensao_segundos
        if configuracao.estrategia == Estrategia.E1:
            return executar_sempre_ligado(chegadas, configuracao.horas_simuladas)
        if configuracao.estrategia == Estrategia.E2:
            return executar_scale_to_zero(chegadas, tempo_limite, gerador)
        if configuracao.estrategia == Estrategia.E3:
            return executar_pre_aquecimento_fixo(
                chegadas,
                configuracao.horas_simuladas,
                tempo_limite,
                gerador,
            )
        funcao_de_previsao, _ = criar_funcao_de_previsao()
        antecedencia = configuracao.margem_de_conservadorismo * 0.8
        if configuracao.estrategia == Estrategia.E4A:
            return executar_pre_aquecimento_adaptativo(
                chegadas,
                tempo_limite,
                gerador,
                funcao_de_previsao,
                antecedencia,
            )
        if configuracao.estrategia == Estrategia.E4B:
            return executar_desligamento_ativo(
                chegadas,
                tempo_limite,
                gerador,
                funcao_de_previsao,
            )
        if configuracao.estrategia == Estrategia.E4C:
            return executar_bidirecional(
                chegadas,
                tempo_limite,
                gerador,
                funcao_de_previsao,
                antecedencia,
            )
        if configuracao.estrategia == Estrategia.E5:
            return executar_sinal_explicito(
                chegadas,
                tempo_limite,
                gerador,
                antecedencia,
            )
        raise ValueError(f"Estrategia desconhecida: {configuracao.estrategia}")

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
        )
        self.banco.marcar_como_executando(rodada_id)
        gerador = random.Random(configuracao.semente)
        try:
            chegadas = self._gerar_chegadas(configuracao, gerador)
            resultado = self._executar_estrategia(configuracao, chegadas, gerador)
            self._validar_resultado(configuracao, resultado)
            self.banco.salvar_resultado(rodada_id, resultado)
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
        """Verifica invariantes basicos do resultado."""
        if configuracao.estrategia == Estrategia.E1:
            assert resultado.numero_de_cold_starts == 0, (
                "E1 (sempre ligado) nao pode ter cold starts"
            )
        assert resultado.numero_de_cold_starts >= 0
        assert resultado.custo_total >= 0
        assert resultado.numero_de_requisicoes >= 0
        assert resultado.numero_de_cold_starts <= resultado.numero_de_requisicoes

    def executar_todas_as_pendentes(self) -> dict[str, int]:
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
