"""Testes para o modulo de analise estatistica."""

from motor.analise_estatistica import (
    aplicar_friedman,
    aplicar_nemenyi,
    delta_de_cliff,
    triagem_de_morris,
    calcular_intervalo_de_confianca_bootstrap,
)


def _dados_exemplo():
    return {
        "E1": [100, 110, 105, 102, 108, 103, 107, 101, 109, 106],
        "E2": [50, 55, 48, 52, 51, 53, 49, 54, 50, 52],
        "E3": [70, 72, 68, 75, 71, 73, 69, 74, 70, 72],
        "E4a": [60, 62, 58, 63, 61, 59, 64, 60, 62, 61],
    }


def teste_friedman_detecta_diferenca():
    dados = _dados_exemplo()
    resultado = aplicar_friedman(dados)
    assert resultado["significativo"] is True
    assert resultado["valor_p"] < 0.05
    assert resultado["estatistica"] > 0


def teste_friedman_sem_diferenca():
    dados = {
        "A": [10, 11, 10, 11, 10],
        "B": [10, 11, 10, 11, 10],
        "C": [10, 11, 10, 11, 10],
    }
    resultado = aplicar_friedman(dados)
    assert resultado["significativo"] is False


def teste_nemenyi_ranks_corretos():
    dados = _dados_exemplo()
    resultado = aplicar_nemenyi(dados)
    ranks = resultado["ranks_medios"]
    assert ranks["E2"] < ranks["E4a"] < ranks["E3"] < ranks["E1"]
    assert resultado["diferenca_critica"] > 0
    assert len(resultado["pares"]) == 6


def teste_cliff_delta_grande():
    grupo_alto = [100, 110, 105, 102, 108]
    grupo_baixo = [50, 55, 48, 52, 51]
    resultado = delta_de_cliff(grupo_alto, grupo_baixo)
    assert resultado["delta"] == 1.0
    assert resultado["magnitude"] == "grande"


def teste_cliff_delta_insignificante():
    grupo_a = [10, 11, 10, 11, 10]
    grupo_b = [10, 11, 10, 11, 10]
    resultado = delta_de_cliff(grupo_a, grupo_b)
    assert abs(resultado["delta"]) < 0.147
    assert resultado["magnitude"] == "insignificante"


def teste_cliff_delta_grupos_vazios():
    resultado = delta_de_cliff([], [1, 2, 3])
    assert resultado["delta"] == 0.0


def teste_morris_identifica_parametros_influentes():
    def funcao_simples(parametros):
        return parametros["x"] * 10.0 + parametros["y"] * 0.1

    limites = {
        "x": (0.0, 1.0),
        "y": (0.0, 1.0),
    }
    resultado = triagem_de_morris(funcao_simples, limites, numero_de_trajetorias=30)
    assert resultado["x"]["mu_estrela"] > resultado["y"]["mu_estrela"]


def teste_bootstrap_intervalo_contem_media():
    valores = [10, 12, 11, 13, 10, 11, 12, 14, 10, 11]
    resultado = calcular_intervalo_de_confianca_bootstrap(valores)
    assert resultado["limite_inferior"] <= resultado["media"]
    assert resultado["limite_superior"] >= resultado["media"]
    assert resultado["nivel_de_confianca"] == 0.95


def teste_bootstrap_intervalo_estreito_com_dados_constantes():
    valores = [5.0] * 20
    resultado = calcular_intervalo_de_confianca_bootstrap(valores)
    assert abs(resultado["limite_inferior"] - 5.0) < 0.001
    assert abs(resultado["limite_superior"] - 5.0) < 0.001
