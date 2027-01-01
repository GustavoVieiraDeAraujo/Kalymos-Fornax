"""Ponto de entrada para executar a grade experimental completa."""

import argparse
import logging
from pathlib import Path

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    CenarioDeColdStart,
    ModeloPreditivo,
)
from motor.executor import ExecutorDeExperimentos
from motor.configuracao import carregar_configuracao


def main() -> None:
    parser = argparse.ArgumentParser(description="Executa a grade experimental do TCC.")
    parser.add_argument("--config", default="configuracao.yaml", help="Caminho para o arquivo de configuracao YAML")
    args = parser.parse_args()
    configuracao = carregar_configuracao(Path(args.config))
    logging.basicConfig(
        level=getattr(logging, configuracao.nivel_de_log),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger = logging.getLogger("executar")
    caminho_do_trace = Path(configuracao.caminho_do_trace_alibaba) if configuracao.caminho_do_trace_alibaba else None
    executor = ExecutorDeExperimentos(
        host_do_banco=configuracao.banco_de_resultados.host,
        porta_do_banco=configuracao.banco_de_resultados.porta,
        nome_do_banco=configuracao.banco_de_resultados.banco,
        usuario_do_banco=configuracao.banco_de_resultados.usuario,
        caminho_do_trace=caminho_do_trace,
    )

    def exibir_progresso(atual: int, total: int, rodada_id: int) -> None:
        percentual = 100.0 * atual / total if total > 0 else 0
        logger.info("Progresso: %d/%d (%.1f%%) - rodada %d", atual, total, percentual, rodada_id)

    executor.callback_de_progresso = exibir_progresso

    cenarios = [CenarioDeColdStart(valor) for valor in configuracao.grade.cenarios_de_cold_start]
    modelos = [ModeloPreditivo(valor) for valor in configuracao.grade.modelos_preditivos]

    logger.info("Gerando grade experimental...")
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=configuracao.grade.sementes,
        horas_simuladas=configuracao.grade.horas_simuladas,
        tempos_limite=configuracao.grade.tempos_limite_de_suspensao,
        margens=configuracao.grade.margens_de_conservadorismo,
        cenarios_de_cold_start=cenarios,
        modelos_preditivos=modelos,
    )
    logger.info("Total de configuracoes geradas: %d", len(configuracoes))

    if caminho_do_trace is not None:
        configuracoes_multiusuario = executor.gerar_grade_multiusuario_trace_real(
            sementes=configuracao.grade.sementes,
            horas_simuladas=configuracao.grade.horas_simuladas,
        )
        logger.info(
            "Configuracoes multi-usuario (trace real, generalizacao do Estagio A): %d",
            len(configuracoes_multiusuario),
        )
        configuracoes = configuracoes + configuracoes_multiusuario

    registradas = executor.registrar_grade(configuracoes)
    logger.info("Rodadas novas registradas: %d", registradas)
    contagem = executor.banco.contar_por_estado()
    logger.info("Estado atual: %s", contagem)

    numero_de_processos = configuracao.numero_de_processos or None
    penalidade = configuracao.grade.penalidade_de_cold_start
    logger.info(
        "Iniciando execucao com %s processos (penalidade_de_cold_start=%.1f)...",
        numero_de_processos or "auto",
        penalidade,
    )
    resumo = executor.executar_todas_as_pendentes(
        numero_de_processos=numero_de_processos,
        penalidade_de_cold_start=penalidade,
    )
    logger.info(
        "Execucao finalizada: %d concluidas, %d falhas, de %d total",
        resumo["concluidas"],
        resumo["falhas"],
        resumo["total"],
    )
    executor.fechar()


if __name__ == "__main__":
    main()
