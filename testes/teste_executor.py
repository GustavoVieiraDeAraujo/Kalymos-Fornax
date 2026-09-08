"""Testes para o executor de experimentos."""

import tempfile
from pathlib import Path

from motor.modelos import Estrategia, PerfilDeCarga
from motor.executor import ExecutorDeExperimentos


def _criar_executor():
    arquivo = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    return ExecutorDeExperimentos(caminho_do_banco=Path(arquivo.name))


def teste_gerar_grade_padrao():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao()
    esperado = 10 * 7 * 3 * 3 * 3
    assert len(configuracoes) == esperado
    executor.fechar()


def teste_gerar_grade_personalizada():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1, 2],
        estrategias=[Estrategia.E1, Estrategia.E2],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
    )
    assert len(configuracoes) == 2 * 2 * 1 * 1 * 1
    executor.fechar()


def teste_registrar_grade_pula_duplicatas():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
    )
    primeira = executor.registrar_grade(configuracoes)
    segunda = executor.registrar_grade(configuracoes)
    assert primeira == 1
    assert segunda == 1
    executor.fechar()


def teste_executar_rodada_e1():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_cold_starts == 0
    executor.fechar()


def teste_executar_rodada_e2():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_cold_starts > 0
    assert resultado.custo_total > 0
    executor.fechar()


def teste_executar_todas_as_pendentes():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1],
        estrategias=[Estrategia.E1, Estrategia.E2],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    resumo = executor.executar_todas_as_pendentes()
    assert resumo["concluidas"] == 2
    assert resumo["falhas"] == 0
    executor.fechar()
