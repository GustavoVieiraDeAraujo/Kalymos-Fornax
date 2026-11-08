"""Testes para a persistencia em PostgreSQL."""

import os
from datetime import datetime

import pytest

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    ResultadoDaRodada,
    ConfiguracaoDaRodada,
)
from motor.banco_de_dados import BancoDeResultados

HOST_DE_TESTE = os.environ.get("TCC_PG_HOST_TESTE", "localhost")
PORTA_DE_TESTE = int(os.environ.get("TCC_PG_PORTA_TESTE", "5555"))
BANCO_DE_TESTE = os.environ.get("TCC_PG_BANCO_TESTE", "coldstart_teste")
USUARIO_DE_TESTE = os.environ.get("TCC_PG_USUARIO_TESTE", "coldstart")


def _criar_banco_temporario():
    banco = BancoDeResultados(HOST_DE_TESTE, PORTA_DE_TESTE, BANCO_DE_TESTE, USUARIO_DE_TESTE)
    with banco.conexao.cursor() as cursor:
        cursor.execute("TRUNCATE rodadas, resultados, heartbeats RESTART IDENTITY CASCADE")
    banco.conexao.commit()
    return banco


def _configuracao_padrao():
    return ConfiguracaoDaRodada(
        semente=42,
        estrategia=Estrategia.E2,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    )


def teste_registrar_e_buscar_rodada():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    assert rodada_id > 0
    pendentes = banco.buscar_rodadas_pendentes()
    assert len(pendentes) == 1
    assert pendentes[0]["semente"] == 42
    banco.fechar()


def teste_marcar_como_executando():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(rodada_id)
    pendentes = banco.buscar_rodadas_pendentes()
    assert len(pendentes) == 0
    banco.fechar()


def teste_salvar_resultado():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(rodada_id)
    resultado = ResultadoDaRodada(
        numero_de_cold_starts=10,
        numero_de_requisicoes=100,
        custo_total=500.0,
        tempo_total_ativo_segundos=3600.0,
    )
    banco.salvar_resultado(rodada_id, resultado, "[]")
    todos = banco.buscar_todos_os_resultados()
    assert len(todos) == 1
    assert todos[0]["numero_de_cold_starts"] == 10
    banco.fechar()


def teste_contar_por_estado():
    banco = _criar_banco_temporario()
    banco.registrar_rodada(_configuracao_padrao())
    banco.registrar_rodada(_configuracao_padrao())
    contagem = banco.contar_por_estado()
    assert contagem.get("pendente") == 2
    banco.fechar()


def teste_verificar_rodada_ja_existe():
    banco = _criar_banco_temporario()
    configuracao = _configuracao_padrao()
    rodada_id = banco.registrar_rodada(configuracao)
    banco.marcar_como_executando(rodada_id)
    resultado = ResultadoDaRodada(numero_de_requisicoes=1)
    banco.salvar_resultado(rodada_id, resultado, "[]")
    assert banco.verificar_rodada_ja_existe(configuracao) is True
    banco.fechar()


def teste_verificar_rodada_ja_existe_detecta_pendente():
    banco = _criar_banco_temporario()
    configuracao = _configuracao_padrao()
    banco.registrar_rodada(configuracao)
    assert banco.verificar_rodada_ja_existe(configuracao) is True
    banco.fechar()


def teste_verificar_rodada_ja_existe_detecta_em_execucao():
    banco = _criar_banco_temporario()
    configuracao = _configuracao_padrao()
    rodada_id = banco.registrar_rodada(configuracao)
    banco.marcar_como_executando(rodada_id)
    assert banco.verificar_rodada_ja_existe(configuracao) is True
    banco.fechar()


def teste_verificar_rodada_ja_existe_detecta_falha():
    banco = _criar_banco_temporario()
    configuracao = _configuracao_padrao()
    rodada_id = banco.registrar_rodada(configuracao)
    banco.marcar_como_falha(rodada_id, "erro de teste")
    assert banco.verificar_rodada_ja_existe(configuracao) is True
    banco.fechar()


def teste_verificar_rodada_ja_existe_retorna_falso_quando_nao_existe():
    banco = _criar_banco_temporario()
    configuracao = _configuracao_padrao()
    assert banco.verificar_rodada_ja_existe(configuracao) is False
    banco.fechar()


def teste_marcar_como_falha():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(rodada_id)
    banco.marcar_como_falha(rodada_id, "erro de teste")
    falhas = banco.buscar_rodadas_com_falha()
    assert len(falhas) == 1
    banco.fechar()


def teste_recuperar_rodadas_presas_volta_para_pendente():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(rodada_id)
    assert banco.buscar_rodadas_pendentes() == []

    quantidade_recuperada = banco.recuperar_rodadas_presas(idade_minima_minutos=0)

    assert quantidade_recuperada == 1
    pendentes = banco.buscar_rodadas_pendentes()
    assert len(pendentes) == 1
    assert pendentes[0]["id"] == rodada_id
    banco.fechar()


def teste_recuperar_rodadas_presas_ignora_rodada_recente():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(rodada_id)

    quantidade_recuperada = banco.recuperar_rodadas_presas(idade_minima_minutos=30)

    assert quantidade_recuperada == 0
    assert banco.buscar_rodadas_pendentes() == []
    banco.fechar()


def teste_recuperar_rodadas_presas_nao_mexe_em_concluida_nem_falha():
    banco = _criar_banco_temporario()
    configuracao = _configuracao_padrao()

    rodada_concluida = banco.registrar_rodada(configuracao)
    banco.marcar_como_executando(rodada_concluida)
    banco.salvar_resultado(rodada_concluida, ResultadoDaRodada(numero_de_requisicoes=1), "[]")

    rodada_com_falha = banco.registrar_rodada(configuracao)
    banco.marcar_como_executando(rodada_com_falha)
    banco.marcar_como_falha(rodada_com_falha, "erro de teste")

    quantidade_recuperada = banco.recuperar_rodadas_presas()

    assert quantidade_recuperada == 0
    assert banco.contar_por_estado() == {"concluida": 1, "falha": 1}
    banco.fechar()


def teste_registrar_heartbeat():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.registrar_heartbeat(rodada_id, 50.0, "metade concluida")
    banco.registrar_heartbeat(rodada_id, 100.0, "finalizada")
    banco.fechar()


def teste_registrar_rodadas_em_lote():
    banco = _criar_banco_temporario()
    configuracoes = [_configuracao_padrao(), _configuracao_padrao()]
    quantidade = banco.registrar_rodadas_em_lote(configuracoes)
    assert quantidade == 2
    assert banco.contar_por_estado() == {"pendente": 2}
    banco.fechar()


def teste_registrar_rodadas_em_lote_com_lista_vazia():
    banco = _criar_banco_temporario()
    assert banco.registrar_rodadas_em_lote([]) == 0
    banco.fechar()


def teste_salvar_resultados_em_lote():
    banco = _criar_banco_temporario()
    id_a = banco.registrar_rodada(_configuracao_padrao())
    id_b = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(id_a)
    banco.marcar_como_executando(id_b)
    inicio = datetime.now().isoformat()
    triplas = [
        (id_a, ResultadoDaRodada(numero_de_requisicoes=1, custo_total=1.0), "[]", inicio),
        (id_b, ResultadoDaRodada(numero_de_requisicoes=2, custo_total=2.0), "[]", inicio),
    ]
    banco.salvar_resultados_em_lote(triplas)
    todos = banco.buscar_todos_os_resultados()
    assert len(todos) == 2
    assert banco.contar_por_estado() == {"concluida": 2}
    # inicio_da_execucao tem que ficar preenchido pelo caminho em lote
    # (achado real da auditoria de 08/11: ficava sempre NULL em producao
    # porque so o caminho sequencial, via marcar_como_executando, gravava
    # isso -- ver docstring de salvar_resultados_em_lote).
    with banco.conexao.cursor() as cursor:
        cursor.execute("SELECT inicio_da_execucao FROM rodadas WHERE id = %s", (id_a,))
        assert cursor.fetchone()["inicio_da_execucao"] == inicio
    banco.conexao.commit()
    banco.fechar()


def teste_salvar_resultados_em_lote_com_lista_vazia():
    banco = _criar_banco_temporario()
    banco.salvar_resultados_em_lote([])
    assert banco.buscar_todos_os_resultados() == []
    banco.fechar()


def teste_marcar_varias_como_falha():
    banco = _criar_banco_temporario()
    id_a = banco.registrar_rodada(_configuracao_padrao())
    id_b = banco.registrar_rodada(_configuracao_padrao())
    banco.marcar_como_executando(id_a)
    banco.marcar_como_executando(id_b)
    banco.marcar_varias_como_falha([(id_a, "erro a"), (id_b, "erro b")])
    falhas = banco.buscar_rodadas_com_falha()
    assert len(falhas) == 2
    banco.fechar()


def teste_marcar_varias_como_falha_com_lista_vazia():
    banco = _criar_banco_temporario()
    banco.marcar_varias_como_falha([])
    assert banco.buscar_rodadas_com_falha() == []
    banco.fechar()


@pytest.mark.parametrize(
    "chamada",
    [
        lambda banco: banco.registrar_rodada(_configuracao_padrao()),
        lambda banco: banco.registrar_rodadas_em_lote([_configuracao_padrao()]),
        lambda banco: banco.marcar_como_executando(1),
        lambda banco: banco.registrar_heartbeat(1, 50.0),
        lambda banco: banco.salvar_resultado(1, ResultadoDaRodada(), "[]"),
        lambda banco: banco.salvar_resultados_em_lote([(1, ResultadoDaRodada(), "[]", datetime.now().isoformat())]),
        lambda banco: banco.marcar_como_falha(1),
        lambda banco: banco.marcar_varias_como_falha([(1, "erro")]),
        lambda banco: banco.recuperar_rodadas_presas(),
    ],
)
def teste_rollback_ao_falhar_com_conexao_fechada(chamada):
    """As escritas tem que propagar o erro (e chamar rollback) em vez de
    deixar a conexao num estado inconsistente quando algo da errado no meio
    da transacao. Fechar a conexao antes e uma forma simples e deterministica
    de forcar esse caminho de erro em qualquer uma das escritas."""
    banco = _criar_banco_temporario()
    banco.conexao.close()
    with pytest.raises(Exception):
        chamada(banco)
