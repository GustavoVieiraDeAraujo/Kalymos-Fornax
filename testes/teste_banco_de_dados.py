"""Testes para a persistencia em SQLite."""

import tempfile
from pathlib import Path

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    ResultadoDaRodada,
    ConfiguracaoDaRodada,
)
from motor.banco_de_dados import BancoDeResultados


def _criar_banco_temporario():
    arquivo = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    return BancoDeResultados(Path(arquivo.name))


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
    banco.salvar_resultado(rodada_id, resultado)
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
    banco.salvar_resultado(rodada_id, resultado)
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


def teste_registrar_heartbeat():
    banco = _criar_banco_temporario()
    rodada_id = banco.registrar_rodada(_configuracao_padrao())
    banco.registrar_heartbeat(rodada_id, 50.0, "metade concluida")
    banco.registrar_heartbeat(rodada_id, 100.0, "finalizada")
    banco.fechar()
