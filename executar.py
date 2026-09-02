"""Ponto de entrada para executar a grade experimental completa."""

import logging
from pathlib import Path

from motor.modelos import Estrategia, PerfilDeCarga
from motor.executor import ExecutorDeExperimentos
from motor.configuracao import carregar_configuracao


def main() -> None:
    configuracao = carregar_configuracao(Path("configuracao.yaml"))
    logging.basicConfig(
        level=getattr(logging, configuracao.nivel_de_log),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger = logging.getLogger("executar")
    caminho_do_trace = Path(configuracao.caminho_do_trace_alibaba) if configuracao.caminho_do_trace_alibaba else None
    executor = ExecutorDeExperimentos(
        caminho_do_banco=Path(configuracao.caminho_do_banco_de_resultados),
        caminho_do_trace=caminho_do_trace,
    )

    def exibir_progresso(atual: int, total: int, rodada_id: int) -> None:
        percentual = 100.0 * atual / total if total > 0 else 0
        logger.info("Progresso: %d/%d (%.1f%%) - rodada %d", atual, total, percentual, rodada_id)

    executor.callback_de_progresso = exibir_progresso
    logger.info("Gerando grade experimental...")
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=configuracao.grade.sementes,
        horas_simuladas=configuracao.grade.horas_simuladas,
        tempos_limite=configuracao.grade.tempos_limite_de_suspensao,
        margens=configuracao.grade.margens_de_conservadorismo,
    )
    logger.info("Total de configuracoes geradas: %d", len(configuracoes))
    registradas = executor.registrar_grade(configuracoes)
    logger.info("Rodadas novas registradas: %d", registradas)
    contagem = executor.banco.contar_por_estado()
    logger.info("Estado atual: %s", contagem)
    logger.info("Iniciando execucao...")
    resumo = executor.executar_todas_as_pendentes()
    logger.info(
        "Execucao finalizada: %d concluidas, %d falhas, de %d total",
        resumo["concluidas"],
        resumo["falhas"],
        resumo["total"],
    )
    executor.fechar()


if __name__ == "__main__":
    main()
