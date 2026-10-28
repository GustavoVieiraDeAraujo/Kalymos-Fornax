"""Testes para o controle do Neon com mocks de conexao."""

from unittest.mock import patch, MagicMock

import psycopg2

from motor.controle_neon import ControleDoNeon


def _criar_controle():
    return ControleDoNeon(
        host="127.0.0.1",
        porta=55432,
        usuario="test",
        banco="test_db",
        caminho_do_neon="/tmp/neon",
    )


def teste_inicializacao():
    controle = _criar_controle()
    assert controle.host == "127.0.0.1"
    assert controle.porta == 55432
    assert "test_db" in controle.string_de_conexao


@patch("motor.controle_neon.psycopg2.connect")
def teste_verificar_ativo_quando_conecta(mock_connect):
    mock_connect.return_value = MagicMock()
    controle = _criar_controle()
    assert controle.verificar_se_esta_ativo() is True
    mock_connect.assert_called_once()


@patch("motor.controle_neon.psycopg2.connect")
def teste_verificar_inativo_quando_falha(mock_connect):
    mock_connect.side_effect = psycopg2.OperationalError("conexao recusada")
    controle = _criar_controle()
    assert controle.verificar_se_esta_ativo() is False


@patch("motor.controle_neon.psycopg2.connect")
def teste_medir_cold_start_com_banco_ativo(mock_connect):
    mock_connect.return_value = MagicMock()
    controle = _criar_controle()
    duracao = controle.medir_tempo_de_cold_start()
    assert duracao == 0.0


@patch("motor.controle_neon.psycopg2.connect")
def teste_medir_cold_start_com_banco_suspenso(mock_connect):
    chamadas = [0]

    def efeito_lateral(*args, **kwargs):
        chamadas[0] += 1
        if chamadas[0] == 1:
            raise psycopg2.OperationalError("banco suspenso")
        # spec=connection garante que o teste quebra se o codigo chamar um
        # metodo que so existe em cursor (como .execute) direto na conexao.
        mock_conn = MagicMock(spec=psycopg2.extensions.connection)
        mock_conn.cursor.return_value.__enter__.return_value = MagicMock(spec=psycopg2.extensions.cursor)
        return mock_conn

    mock_connect.side_effect = efeito_lateral
    controle = _criar_controle()
    duracao = controle.medir_tempo_de_cold_start()
    assert duracao > 0


@patch("motor.controle_neon.psycopg2.connect")
def teste_medir_cold_start_falha_total(mock_connect):
    mock_connect.side_effect = psycopg2.OperationalError("falha total")
    controle = _criar_controle()
    duracao = controle.medir_tempo_de_cold_start()
    assert duracao == -1.0


@patch("motor.controle_neon.psycopg2.connect")
def teste_executar_consulta_sucesso(mock_connect):
    mock_cursor = MagicMock()
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_connect.return_value = mock_conn
    controle = _criar_controle()
    duracao = controle.executar_consulta("SELECT 1")
    assert duracao >= 0
    mock_cursor.execute.assert_called_once_with("SELECT 1")


@patch("motor.controle_neon.psycopg2.connect")
def teste_executar_consulta_falha(mock_connect):
    mock_connect.side_effect = psycopg2.OperationalError("erro")
    controle = _criar_controle()
    duracao = controle.executar_consulta()
    assert duracao == -1.0


@patch("motor.controle_neon.psycopg2.connect")
@patch("motor.controle_neon.time")
def teste_aguardar_suspensao_imediata(mock_time, mock_connect):
    mock_connect.side_effect = psycopg2.OperationalError("suspenso")
    mock_time.time.side_effect = [0.0, 0.5, 1.0, 1.5, 2.0]
    mock_time.sleep = MagicMock()
    controle = _criar_controle()
    resultado = controle.aguardar_suspensao(60.0)
    assert resultado is True


@patch("motor.controle_neon.psycopg2.connect")
@patch("motor.controle_neon.time")
def teste_aguardar_suspensao_timeout(mock_time, mock_connect):
    mock_connect.return_value = MagicMock()
    tempos = [0.0] + [float(i) for i in range(1, 100)]
    mock_time.time.side_effect = tempos
    mock_time.sleep = MagicMock()
    controle = _criar_controle()
    resultado = controle.aguardar_suspensao(5.0)
    assert resultado is False


@patch("motor.controle_neon.psycopg2.connect")
@patch("motor.controle_neon.time")
def teste_aguardar_ativacao_sucesso(mock_time, mock_connect):
    mock_connect.return_value = MagicMock()
    mock_time.time.side_effect = [0.0, 0.5]
    mock_time.sleep = MagicMock()
    controle = _criar_controle()
    resultado = controle.aguardar_ativacao(30.0)
    assert resultado is True


@patch("motor.controle_neon.psycopg2.connect")
@patch("motor.controle_neon.time")
def teste_aguardar_ativacao_timeout(mock_time, mock_connect):
    mock_connect.side_effect = psycopg2.OperationalError("inativo")
    tempos = [0.0] + [float(i) for i in range(1, 100)]
    mock_time.time.side_effect = tempos
    mock_time.sleep = MagicMock()
    controle = _criar_controle()
    resultado = controle.aguardar_ativacao(5.0)
    assert resultado is False


@patch("motor.controle_neon.psycopg2.connect")
@patch("motor.controle_neon.time")
def teste_calibrar_cold_start_com_medicoes(mock_time, mock_connect):
    ciclo_conexao = [0]

    def efeito_conexao(*args, **kwargs):
        ciclo_conexao[0] += 1
        ciclo = ciclo_conexao[0]
        if ciclo % 3 == 1:
            raise psycopg2.OperationalError("suspenso para aguardar")
        if ciclo % 3 == 2:
            raise psycopg2.OperationalError("suspenso para medir")
        return MagicMock()

    mock_connect.side_effect = efeito_conexao
    contagem_time = [0]

    def efeito_time():
        contagem_time[0] += 1
        return float(contagem_time[0])

    mock_time.time.side_effect = efeito_time
    mock_time.perf_counter.side_effect = [0.0, 0.5] * 10
    mock_time.sleep = MagicMock()
    controle = _criar_controle()
    resultado = controle.calibrar_cold_start(numero_de_medicoes=2)
    assert "erro" in resultado or "quantidade" in resultado


@patch("motor.controle_neon.psycopg2.connect")
@patch("motor.controle_neon.time")
def teste_calibrar_sem_medicoes_validas(mock_time, mock_connect):
    mock_connect.side_effect = psycopg2.OperationalError("falha total")
    contagem_time = [0]

    def efeito_time():
        contagem_time[0] += 1
        return float(contagem_time[0])

    mock_time.time.side_effect = efeito_time
    mock_time.perf_counter.side_effect = [0.0, 0.5] * 5
    mock_time.sleep = MagicMock()
    controle = _criar_controle()
    resultado = controle.calibrar_cold_start(numero_de_medicoes=2)
    assert "erro" in resultado
