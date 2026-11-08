"""Testes para o preditor baseado em RandomForest."""

import random

from motor.preditor import PreditorDeProximaChegada, criar_funcao_de_previsao
from motor.perfis_de_carga import (
    gerar_chegadas_constante,
    gerar_chegadas_esporadico,
    gerar_chegadas_pico_comercial,
)


def teste_preditor_nao_preve_com_pouco_historico():
    preditor = PreditorDeProximaChegada()
    chegadas = [1.0, 2.0, 3.0]
    resultado = preditor.prever(chegadas, 3.0)
    assert resultado is None


def teste_preditor_treina_com_historico_suficiente():
    preditor = PreditorDeProximaChegada(tamanho_minimo_do_historico=10)
    chegadas = gerar_chegadas_constante(24, random.Random(42))
    preditor.treinar(chegadas[:50])
    assert preditor.modelo_treinado is True


def teste_preditor_gera_previsao_apos_treino():
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    preditor = PreditorDeProximaChegada()
    preditor.treinar(chegadas[:100])
    resultado = preditor.prever(chegadas[:100], chegadas[99])
    assert resultado is not None
    assert resultado > chegadas[99]


def teste_deteccao_de_aleatoriedade_nao_dispara_em_perfil_comercial():
    chegadas = gerar_chegadas_pico_comercial(168, random.Random(42))
    preditor = PreditorDeProximaChegada()
    preditor.treinar(chegadas)
    assert preditor.carga_e_aleatoria == False


def teste_deteccao_de_aleatoriedade_nao_dispara_em_perfil_constante():
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    preditor = PreditorDeProximaChegada()
    preditor.treinar(chegadas)
    assert preditor.carga_e_aleatoria == False


def teste_funcao_de_previsao_retorna_none_no_inicio():
    funcao, preditor = criar_funcao_de_previsao()
    resultado = funcao([1.0, 2.0, 3.0], 3.0)
    assert resultado is None


def teste_funcao_de_previsao_retorna_valor_com_historico():
    funcao, preditor = criar_funcao_de_previsao()
    chegadas = gerar_chegadas_constante(48, random.Random(42))
    for indice in range(len(chegadas)):
        resultado = funcao(chegadas[:indice + 1], chegadas[indice])
    assert resultado is not None


def teste_previsao_e_reprodutivel():
    chegadas = gerar_chegadas_constante(48, random.Random(42))
    funcao_a, _ = criar_funcao_de_previsao()
    funcao_b, _ = criar_funcao_de_previsao()
    resultado_a = None
    resultado_b = None
    for indice in range(len(chegadas)):
        resultado_a = funcao_a(chegadas[:indice + 1], chegadas[indice])
        resultado_b = funcao_b(chegadas[:indice + 1], chegadas[indice])
    assert resultado_a == resultado_b


def teste_janela_de_treino_padrao_e_50():
    """Pre-projeto: janela deslizante W=50 intervalos pro RandomForest.
    Auditoria de 08/11 encontrou 300 como default real -- regressao direta
    contra esse achado."""
    preditor = PreditorDeProximaChegada()
    assert preditor.tamanho_maximo_do_historico_de_treino == 50


def teste_funcao_de_previsao_retreina_a_cada_chamada():
    """Pre-projeto: retreinado de forma incremental apos cada requisicao.
    Auditoria de 08/11 encontrou retreino so a cada 20 chamadas -- este
    teste instrumenta treinar() e falha se ela nao for chamada em TODA
    chamada de funcao_de_previsao (nao so uma a cada 20)."""
    funcao, preditor = criar_funcao_de_previsao()
    chamadas_de_treino = []
    treinar_original = preditor.treinar

    def treinar_instrumentado(chegadas):
        chamadas_de_treino.append(len(chegadas))
        return treinar_original(chegadas)

    preditor.treinar = treinar_instrumentado
    chegadas = gerar_chegadas_constante(24, random.Random(42))
    for indice in range(len(chegadas)):
        funcao(chegadas[:indice + 1], chegadas[indice])
    assert len(chamadas_de_treino) == len(chegadas)
