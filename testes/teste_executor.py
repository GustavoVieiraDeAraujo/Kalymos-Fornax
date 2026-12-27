"""Testes para o executor de experimentos."""

import os
import json
from datetime import datetime, timedelta

import pytest

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    CenarioDeColdStart,
    ModeloPreditivo,
    ConfiguracaoDaRodada,
    ResultadoDaRodada,
)
from motor.executor import ExecutorDeExperimentos

HOST_DE_TESTE = os.environ.get("TCC_PG_HOST_TESTE", "localhost")
PORTA_DE_TESTE = int(os.environ.get("TCC_PG_PORTA_TESTE", "5555"))
BANCO_DE_TESTE = os.environ.get("TCC_PG_BANCO_TESTE", "coldstart_teste")
USUARIO_DE_TESTE = os.environ.get("TCC_PG_USUARIO_TESTE", "coldstart")


def _criar_executor():
    executor = ExecutorDeExperimentos(HOST_DE_TESTE, PORTA_DE_TESTE, BANCO_DE_TESTE, USUARIO_DE_TESTE)
    with executor.banco.conexao.cursor() as cursor:
        cursor.execute("TRUNCATE rodadas, resultados, heartbeats RESTART IDENTITY CASCADE")
    executor.banco.conexao.commit()
    return executor


def teste_gerar_grade_padrao():
    """Cada estrategia so cruza com as dimensoes que de fato usa (ver
    motor/estrategias.py e o comentario em gerar_grade_de_simulacao): E1 nao
    varia tempo_limite/cenario; HIST varia cenario mas nao tempo_limite (o
    timeout emerge do histograma, nao e parametro de entrada); so E4b/E4c
    variam margem (tau); so E4a/E4b/E4c variam modelo_preditivo. Sem
    caminho_do_trace configurado (como aqui), o perfil TRACE_REAL nao entra
    na grade."""
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao()
    sementes, perfis = 30, 5
    tempos_limite, cenarios, margens, modelos = 6, 3, 5, 3

    esperado_e1 = sementes * perfis
    esperado_hist = sementes * perfis * cenarios
    esperado_e2_e3_e5 = sementes * perfis * tempos_limite * cenarios
    esperado_e4a = sementes * perfis * tempos_limite * cenarios * modelos
    esperado_e4b_e4c = sementes * perfis * tempos_limite * cenarios * margens * modelos
    esperado = (
        esperado_e1 + esperado_hist + 3 * esperado_e2_e3_e5
        + esperado_e4a + 2 * esperado_e4b_e4c
    )
    assert len(configuracoes) == esperado

    por_estrategia = {}
    for c in configuracoes:
        por_estrategia[c.estrategia] = por_estrategia.get(c.estrategia, 0) + 1
    assert por_estrategia[Estrategia.E1] == esperado_e1
    assert por_estrategia[Estrategia.HIST] == esperado_hist
    assert por_estrategia[Estrategia.E2] == esperado_e2_e3_e5
    assert por_estrategia[Estrategia.E3] == esperado_e2_e3_e5
    assert por_estrategia[Estrategia.E5] == esperado_e2_e3_e5
    assert por_estrategia[Estrategia.E4A] == esperado_e4a
    assert por_estrategia[Estrategia.E4B] == esperado_e4b_e4c
    assert por_estrategia[Estrategia.E4C] == esperado_e4b_e4c

    # E1 nunca deveria variar tempo_limite/cenario: so 1 valor de cada em
    # todas as suas configuracoes (confirma que o grid nao desperdica
    # rodadas identicas pra essa estrategia).
    configs_e1 = [c for c in configuracoes if c.estrategia == Estrategia.E1]
    assert len({c.tempo_limite_de_suspensao_segundos for c in configs_e1}) == 1
    assert len({c.cenario_de_cold_start for c in configs_e1}) == 1

    # HIST varia cenario mas nao tempo_limite.
    configs_hist = [c for c in configuracoes if c.estrategia == Estrategia.HIST]
    assert len({c.tempo_limite_de_suspensao_segundos for c in configs_hist}) == 1
    assert len({c.cenario_de_cold_start for c in configs_hist}) == cenarios

    # So E4b/E4c deveriam variar margem_de_conservadorismo de verdade.
    configs_e2 = [c for c in configuracoes if c.estrategia == Estrategia.E2]
    assert len({c.margem_de_conservadorismo for c in configs_e2}) == 1
    configs_e4c = [c for c in configuracoes if c.estrategia == Estrategia.E4C]
    assert len({c.margem_de_conservadorismo for c in configs_e4c}) == margens
    executor.fechar()


def teste_gerar_grade_com_trace_real_preenche_identificador():
    """Regressao: o gerador da grade incluia PerfilDeCarga.TRACE_REAL mas
    nunca setava identificador_do_trace nas configuracoes geradas (ficava
    None por padrao). Isso fazia _gerar_chegadas_standalone chamar
    carregar_trace_alibaba_pai com identificador_do_trace="" (via
    `configuracao.identificador_do_trace or ""`), que nunca bate com nenhum
    usuario real do CSV -- toda rodada trace_real "completava" silenciosamente
    com 0 requisicoes, sem erro algum (so descoberto rodando o pipeline real
    e vendo numero_de_requisicoes=0 no banco de producao)."""
    executor = _criar_executor()
    executor.caminho_do_trace = "/caminho/qualquer.csv"
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1],
        estrategias=[Estrategia.E2],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
    )
    configs_trace_real = [c for c in configuracoes if c.perfil_de_carga == PerfilDeCarga.TRACE_REAL]
    assert len(configs_trace_real) > 0
    assert all(c.identificador_do_trace for c in configs_trace_real)

    configs_sinteticos = [c for c in configuracoes if c.perfil_de_carga != PerfilDeCarga.TRACE_REAL]
    assert all(c.identificador_do_trace is None for c in configs_sinteticos)
    executor.fechar()


def teste_gerar_grade_sem_caminho_do_trace_nao_inclui_trace_real():
    executor = _criar_executor()
    assert executor.caminho_do_trace is None
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1], estrategias=[Estrategia.E2], tempos_limite=[60.0], margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO], modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
    )
    assert not any(c.perfil_de_carga == PerfilDeCarga.TRACE_REAL for c in configuracoes)
    executor.fechar()


def teste_validar_resultado_rejeita_zero_requisicoes():
    from motor.executor import _validar_resultado_standalone
    from motor.modelos import ResultadoDaRodada

    configuracao = ConfiguracaoDaRodada(
        semente=1, estrategia=Estrategia.E2, perfil_de_carga=PerfilDeCarga.TRACE_REAL,
        horas_simuladas=168, margem_de_conservadorismo=0.0, tempo_limite_de_suspensao_segundos=60.0,
    )
    resultado_vazio = ResultadoDaRodada(
        eventos=[], custo_do_banco_ligado=0.0, custo_da_espera_por_cold_start=0.0,
        custo_total=0.0, numero_de_cold_starts=0, numero_de_requisicoes=0,
        tempo_total_ativo_segundos=0.0, tempo_total_de_espera_segundos=0.0,
    )
    with pytest.raises(ValueError, match="zero"):
        _validar_resultado_standalone(configuracao, resultado_vazio)


def teste_executar_rodada_isolada_com_trace_real_mal_configurado_falha_em_vez_de_salvar_vazio():
    """Regressao do mesmo bug, mas no caminho real de producao
    (_executar_rodada_isolada, usado por executar_todas_as_pendentes via
    Pool): antes, nada validava o resultado devolvido pelo worker antes de
    salvar como sucesso -- so o metodo de rodada unica (_validar_resultado)
    chamava a validacao. Com identificador_do_trace vazio, a rodada tem que
    falhar explicitamente, nao "completar" com 0 requisicoes."""
    from motor.executor import _executar_rodada_isolada

    configuracao_dict = {
        "semente": 1,
        "estrategia": Estrategia.E2.value,
        "perfil_de_carga": PerfilDeCarga.TRACE_REAL.value,
        "horas_simuladas": 168,
        "margem_de_conservadorismo": 0.0,
        "tempo_limite_de_suspensao_segundos": 60.0,
        "identificador_do_trace": None,
    }
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False) as arq:
        # CSV real (sem cabecalho, 6 colunas) com dados de OUTRO usuario --
        # com identificador_do_trace=None, nenhuma linha bate (indice 2),
        # entao as chegadas ficam vazias e a validacao tem que pegar isso.
        arq.write("job,inst,outro_usuario,Running,100.0,\n")
        caminho = arq.name
    rodada_id, resultado, eventos_json, erro, _inicio = _executar_rodada_isolada((1, configuracao_dict, caminho, 20.0))
    os.unlink(caminho)
    assert resultado is None
    assert "zero" in erro.lower() or "numero_de_requisicoes" in erro


def teste_gerar_grade_personalizada():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1, 2],
        estrategias=[Estrategia.E1, Estrategia.E2],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
    )
    assert len(configuracoes) == 2 * 2 * 1 * 1 * 1 * 1
    executor.fechar()


def teste_registrar_grade_pula_duplicatas():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
    )
    primeira = executor.registrar_grade(configuracoes)
    segunda = executor.registrar_grade(configuracoes)
    assert primeira == 1
    assert segunda == 0
    assert executor.banco.contar_por_estado() == {"pendente": 1}
    executor.fechar()


def teste_horas_simuladas_efetivas_usa_duracao_real_do_trace():
    """E1 e E3 usam horas_simuladas pra saber a duracao total (E1 pra
    calcular custo, E3 pra gerar as janelas fixas de cada dia). Pro perfil
    TRACE_REAL isso tem que vir da duracao de verdade das chegadas (~62 dias
    no trace Alibaba PAI usado), nao do horas_simuladas configurado (168h,
    pensado pros perfis sinteticos) -- do contrario E1/E3 ficariam
    calculando so sobre os primeiros 7 dias de um trace de 62, incomparaveis
    com as outras estrategias no mesmo perfil."""
    from motor.executor import _horas_simuladas_efetivas

    config_trace = ConfiguracaoDaRodada(
        semente=1, estrategia=Estrategia.E1, perfil_de_carga=PerfilDeCarga.TRACE_REAL,
        horas_simuladas=168, margem_de_conservadorismo=0.0, tempo_limite_de_suspensao_segundos=60.0,
        identificador_do_trace="x",
    )
    chegadas_de_62_dias = [0.0, 86400.0 * 61.9]
    assert _horas_simuladas_efetivas(config_trace, chegadas_de_62_dias) == int(86400.0 * 61.9 // 3600) + 1

    config_sintetico = ConfiguracaoDaRodada(
        semente=1, estrategia=Estrategia.E1, perfil_de_carga=PerfilDeCarga.COMERCIAL,
        horas_simuladas=168, margem_de_conservadorismo=0.0, tempo_limite_de_suspensao_segundos=60.0,
    )
    assert _horas_simuladas_efetivas(config_sintetico, chegadas_de_62_dias) == 168


def teste_executar_rodada_e1():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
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
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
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
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    resumo = executor.executar_todas_as_pendentes()
    assert resumo["concluidas"] == 2
    assert resumo["falhas"] == 0
    resultados = executor.banco.buscar_todos_os_resultados()
    assert len(resultados) == 2
    for linha in resultados:
        eventos = json.loads(linha["eventos_json"])
        assert len(eventos) == linha["numero_de_requisicoes"]
    executor.fechar()


def teste_executar_todas_as_pendentes_marca_falha_quando_rodada_isolada_estoura_excecao():
    """O worker (_executar_rodada_isolada) roda em outro processo e so se
    comunica por retorno de valor; se ele levantar uma excecao (aqui, um
    perfil_de_carga invalido inserido direto no banco, simulando dados
    corrompidos), o lote de falha tem que ser descarregado corretamente."""
    executor = _criar_executor()
    with executor.banco.conexao.cursor() as cursor:
        cursor.execute(
            """INSERT INTO rodadas (semente, estrategia, perfil_de_carga,
               horas_simuladas, margem_de_conservadorismo,
               tempo_limite_de_suspensao_segundos)
               VALUES (1, 'scale_to_zero', 'perfil_que_nao_existe', 24, 1.0, 60.0)""",
        )
    executor.banco.conexao.commit()
    resumo = executor.executar_todas_as_pendentes()
    assert resumo["total"] == 1
    assert resumo["concluidas"] == 0
    assert resumo["falhas"] == 1
    falhas = executor.banco.buscar_rodadas_com_falha()
    assert len(falhas) == 1
    executor.fechar()


def teste_executar_todas_as_pendentes_descarrega_lote_no_meio_do_loop(monkeypatch):
    """TAMANHO_DO_LOTE_DE_ESCRITA e 200 na configuracao real; aqui reduzimos
    para 2 para exercitar o descarregamento de lote no meio do loop (nao so
    o descarregamento final apos o Pool terminar) sem rodar centenas de
    simulacoes reais no teste."""
    import motor.executor as modulo_executor
    monkeypatch.setattr(modulo_executor, "TAMANHO_DO_LOTE_DE_ESCRITA", 2)

    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1, 2, 3],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    resumo = executor.executar_todas_as_pendentes()
    assert resumo["total"] == 3
    assert resumo["concluidas"] == 3
    assert resumo["falhas"] == 0
    executor.fechar()


def teste_executar_rodada_e3():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E3],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    assert resultado.custo_total > 0
    executor.fechar()


def teste_executar_rodada_e4a():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E4A],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_executar_rodada_e4b():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E4B],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    assert resultado.custo_total > 0
    executor.fechar()


def teste_executar_rodada_e4c():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E4C],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    assert resultado.custo_total > 0
    executor.fechar()


def teste_executar_rodada_e5():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E5],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_cold_starts <= 5
    executor.fechar()


def teste_executar_com_perfil_constante():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.CONSTANTE],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_executar_com_perfil_esporadico():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.ESPORADICO],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_callback_de_progresso():
    executor = _criar_executor()
    chamadas = []
    executor.callback_de_progresso = lambda atual, total, rid: chamadas.append((atual, total, rid))
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    executor.executar_todas_as_pendentes()
    assert len(chamadas) == 1
    assert chamadas[0][0] == 1
    assert chamadas[0][1] == 1
    executor.fechar()


def teste_executar_rodadas_com_falha_retenta():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    executor.banco.marcar_como_executando(pendentes[0]["id"])
    executor.banco.marcar_como_falha(pendentes[0]["id"], "erro simulado")
    resumo = executor.executar_todas_as_pendentes()
    assert resumo["concluidas"] == 1
    executor.fechar()


def teste_executar_todas_as_pendentes_recupera_rodada_presa_em_execucao():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    executor.banco.marcar_como_executando(pendentes[0]["id"])
    instante_antigo = (datetime.now() - timedelta(hours=2)).isoformat()
    with executor.banco.conexao.cursor() as cursor:
        cursor.execute(
            "UPDATE rodadas SET inicio_da_execucao = %s WHERE id = %s",
            (instante_antigo, pendentes[0]["id"]),
        )
    executor.banco.conexao.commit()

    resumo = executor.executar_todas_as_pendentes()

    assert resumo["concluidas"] == 1
    executor.fechar()


def teste_executar_todas_as_pendentes_nao_rouba_rodada_em_execucao_recente():
    """idade_minima_para_recuperar_minutos protege execucoes concorrentes:
    uma rodada marcada como executando ha pouco tempo (por outra execucao
    ainda ativa) nao pode ser roubada por uma nova chamada."""
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    executor.banco.marcar_como_executando(pendentes[0]["id"])

    resumo = executor.executar_todas_as_pendentes()

    assert resumo["total"] == 0
    assert executor.banco.contar_por_estado() == {"executando": 1}
    executor.fechar()


def teste_executar_com_perfil_noturno():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.NOTURNO],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_executar_com_perfil_rajada_periodica():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.RAJADA_PERIODICA],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_executar_com_cenario_severo():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.SEVERO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.latencia_p95_segundos >= 2.0
    executor.fechar()


def teste_executar_com_modelo_media_movel():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E4A],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.MEDIA_MOVEL],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_executar_com_modelo_regressao_linear():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E4C],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.REGRESSAO_LINEAR],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.numero_de_requisicoes > 0
    executor.fechar()


def teste_metricas_derivadas_presentes():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[42],
        estrategias=[Estrategia.E2],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    resultado = executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    assert resultado.latencia_p50_segundos >= 0
    assert resultado.latencia_p90_segundos >= resultado.latencia_p50_segundos
    assert resultado.latencia_p95_segundos >= resultado.latencia_p90_segundos
    assert resultado.latencia_p99_segundos >= resultado.latencia_p95_segundos
    assert resultado.numero_de_transicoes_frio_quente >= 0
    assert resultado.maior_sequencia_sem_cold_start >= 0
    assert resultado.custo_normalizado_por_requisicao > 0
    executor.fechar()


def teste_validar_resultado_rejeita_cold_start_em_e1():
    executor = _criar_executor()
    configuracao = ConfiguracaoDaRodada(
        semente=1,
        estrategia=Estrategia.E1,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    )
    resultado_invalido = ResultadoDaRodada(numero_de_cold_starts=1, numero_de_requisicoes=10)
    with pytest.raises(ValueError):
        executor._validar_resultado(configuracao, resultado_invalido)
    executor.fechar()


def teste_validar_resultado_rejeita_cold_starts_acima_das_requisicoes():
    executor = _criar_executor()
    configuracao = ConfiguracaoDaRodada(
        semente=1,
        estrategia=Estrategia.E2,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    )
    resultado_invalido = ResultadoDaRodada(numero_de_cold_starts=11, numero_de_requisicoes=10)
    with pytest.raises(ValueError):
        executor._validar_resultado(configuracao, resultado_invalido)
    executor.fechar()


def teste_validar_resultado_rejeita_custo_negativo():
    executor = _criar_executor()
    configuracao = ConfiguracaoDaRodada(
        semente=1,
        estrategia=Estrategia.E2,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    )
    resultado_invalido = ResultadoDaRodada(custo_total=-1.0, numero_de_requisicoes=10)
    with pytest.raises(ValueError):
        executor._validar_resultado(configuracao, resultado_invalido)
    executor.fechar()


def teste_validar_resultado_rejeita_requisicoes_negativas():
    executor = _criar_executor()
    configuracao = ConfiguracaoDaRodada(
        semente=1,
        estrategia=Estrategia.E2,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    )
    resultado_invalido = ResultadoDaRodada(numero_de_requisicoes=-1)
    with pytest.raises(ValueError):
        executor._validar_resultado(configuracao, resultado_invalido)
    executor.fechar()


def teste_executar_rodada_marca_falha_quando_salvar_resultado_estoura_excecao():
    """Forca salvar_resultado a falhar (violando o UNIQUE de resultados.rodada_id
    com um resultado pre-inserido) para exercitar o caminho de falha de
    executar_rodada, que tem que marcar a rodada como falha e repropagar."""
    executor = _criar_executor()
    rodada_id = executor.banco.registrar_rodada(ConfiguracaoDaRodada(
        semente=1,
        estrategia=Estrategia.E2,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    ))
    with executor.banco.conexao.cursor() as cursor:
        cursor.execute(
            """INSERT INTO resultados (rodada_id, custo_total, custo_do_banco_ligado,
               custo_da_espera_por_cold_start, numero_de_cold_starts, numero_de_requisicoes,
               tempo_total_ativo_segundos, tempo_total_de_espera_segundos,
               latencia_media_segundos, latencia_maxima_segundos, percentual_de_cold_starts)
               VALUES (%s, 1.0, 1.0, 0.0, 0, 1, 1.0, 0.0, 0.0, 0.0, 0.0)""",
            (rodada_id,),
        )
    executor.banco.conexao.commit()
    pendentes = executor.banco.buscar_rodadas_pendentes()
    with pytest.raises(Exception):
        executor.executar_rodada(pendentes[0]["id"], pendentes[0])
    falhas = executor.banco.buscar_rodadas_com_falha()
    assert len(falhas) == 1
    executor.fechar()


def teste_executar_todas_as_pendentes_marca_lote_inteiro_como_falha_quando_escrita_estoura():
    """Se salvar_resultados_em_lote falhar (aqui, violando o UNIQUE de
    resultados.rodada_id com um resultado pre-existente para uma das
    rodadas do lote), o lote inteiro tem que ser marcado como falha em vez
    de travar ou perder silenciosamente os resultados ja computados."""
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    pendentes = executor.banco.buscar_rodadas_pendentes()
    with executor.banco.conexao.cursor() as cursor:
        cursor.execute(
            """INSERT INTO resultados (rodada_id, custo_total, custo_do_banco_ligado,
               custo_da_espera_por_cold_start, numero_de_cold_starts, numero_de_requisicoes,
               tempo_total_ativo_segundos, tempo_total_de_espera_segundos,
               latencia_media_segundos, latencia_maxima_segundos, percentual_de_cold_starts)
               VALUES (%s, 1.0, 1.0, 0.0, 0, 1, 1.0, 0.0, 0.0, 0.0, 0.0)""",
            (pendentes[0]["id"],),
        )
    executor.banco.conexao.commit()
    resumo = executor.executar_todas_as_pendentes()
    assert resumo["concluidas"] == 0
    assert resumo["falhas"] == 1
    executor.fechar()


def teste_executar_todas_sequencialmente():
    executor = _criar_executor()
    configuracoes = executor.gerar_grade_de_simulacao(
        sementes=[1, 2],
        estrategias=[Estrategia.E1],
        perfis=[PerfilDeCarga.COMERCIAL],
        tempos_limite=[60.0],
        margens=[1.0],
        cenarios_de_cold_start=[CenarioDeColdStart.MODERADO],
        modelos_preditivos=[ModeloPreditivo.RANDOM_FOREST],
        horas_simuladas=24,
    )
    executor.registrar_grade(configuracoes)
    resumo = executor.executar_todas_sequencialmente()
    assert resumo["total"] == 2
    assert resumo["concluidas"] == 2
    assert resumo["falhas"] == 0
    executor.fechar()


def teste_executar_todas_sequencialmente_conta_falhas():
    executor = _criar_executor()
    with executor.banco.conexao.cursor() as cursor:
        cursor.execute(
            """INSERT INTO rodadas (semente, estrategia, perfil_de_carga,
               horas_simuladas, margem_de_conservadorismo,
               tempo_limite_de_suspensao_segundos)
               VALUES (1, 'scale_to_zero', 'perfil_que_nao_existe', 24, 1.0, 60.0)""",
        )
    executor.banco.conexao.commit()
    resumo = executor.executar_todas_sequencialmente()
    assert resumo["total"] == 1
    assert resumo["concluidas"] == 0
    assert resumo["falhas"] == 1
    executor.fechar()


def teste_executar_rodada_isolada_retorna_resultado_em_caso_de_sucesso():
    from motor.executor import _executar_rodada_isolada

    configuracao_dict = {
        "semente": 1,
        "estrategia": "sempre_ligado",
        "perfil_de_carga": "pico_comercial",
        "horas_simuladas": 24,
        "margem_de_conservadorismo": 1.0,
        "tempo_limite_de_suspensao_segundos": 60.0,
    }
    rodada_id, resultado, eventos_json, erro, _inicio = _executar_rodada_isolada((99, configuracao_dict, None, 20.0))
    assert rodada_id == 99
    assert resultado is not None
    assert resultado.numero_de_cold_starts == 0
    assert eventos_json != ""
    assert erro == ""


def teste_executar_rodada_isolada_retorna_erro_em_caso_de_falha():
    from motor.executor import _executar_rodada_isolada

    configuracao_dict = {
        "semente": 1,
        "estrategia": "scale_to_zero",
        "perfil_de_carga": "perfil_que_nao_existe",
        "horas_simuladas": 24,
        "margem_de_conservadorismo": 1.0,
        "tempo_limite_de_suspensao_segundos": 60.0,
    }
    rodada_id, resultado, eventos_json, erro, _inicio = _executar_rodada_isolada((99, configuracao_dict, None, 20.0))
    assert rodada_id == 99
    assert resultado is None
    assert eventos_json == ""
    assert "perfil_que_nao_existe" in erro
