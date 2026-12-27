"""Testes para o preditor baseado em RandomForest."""

import random

from motor.preditor import PreditorClassificadorBinario, PreditorDeProximaChegada, criar_funcao_de_previsao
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


def teste_vetor_de_features_inclui_hora_do_dia_e_contagem_na_ultima_hora():
    """Pre-projeto (secao 7): feature set completo = lags + hora do dia +
    contagem de eventos na ultima hora. Achado da auditoria de 08/11/2026:
    essas duas ultimas nunca tinham sido implementadas -- este teste prende
    o vetor no tamanho e na ordem certos (regressao direta contra isso)."""
    preditor = PreditorDeProximaChegada(tamanho_da_janela_de_features=5)
    chegadas_contexto = [0.0, 10.0, 20.0, 30.0, 40.0, 50.0]
    intervalos = preditor._calcular_intervalos(chegadas_contexto)
    vetor = preditor._extrair_features(chegadas_contexto, intervalos, len(intervalos) - 1)
    # 5 lags + media + desvio + minimo + maximo + hora_do_dia + contagem = 11
    assert len(vetor) == 11
    assert vetor[-2:] != [0.0, 0.0]


def teste_hora_do_dia_calculada_a_partir_do_instante_absoluto():
    preditor = PreditorDeProximaChegada(tamanho_da_janela_de_features=2)
    # instante 5*3600 + 1800 = 5h30 do "dia" (em segundos desde epoch 0 local)
    chegadas_contexto = [0.0, 3600.0, 5.0 * 3600.0 + 1800.0]
    intervalos = preditor._calcular_intervalos(chegadas_contexto)
    vetor = preditor._extrair_features(chegadas_contexto, intervalos, len(intervalos) - 1)
    hora_do_dia = vetor[-2]
    assert abs(hora_do_dia - 5.5) < 1e-6


def teste_contagem_na_ultima_hora_conta_so_eventos_dentro_da_janela():
    preditor = PreditorDeProximaChegada(tamanho_da_janela_de_features=2)
    # chegadas em t=0, t=100 (dentro da ultima hora de t=100: 0 e 100),
    # t=5000 (bem depois de 1h de t=100: so t=5000 esta na janela de t=5000)
    chegadas_contexto = [0.0, 100.0, 5000.0]
    intervalos = preditor._calcular_intervalos(chegadas_contexto)
    vetor = preditor._extrair_features(chegadas_contexto, intervalos, len(intervalos) - 1)
    contagem = vetor[-1]
    assert contagem == 1.0  # so o proprio t=5000 cai na janela (0 e 100 ficaram mais de 1h atras)


def teste_obter_importancia_das_features_retorna_none_antes_de_treinar():
    preditor = PreditorDeProximaChegada()
    assert preditor.obter_importancia_das_features() is None


def teste_obter_importancia_das_features_apos_treinar():
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    preditor = PreditorDeProximaChegada(tamanho_minimo_do_historico=10)
    preditor.treinar(chegadas[:100])
    importancias = preditor.obter_importancia_das_features()
    assert importancias is not None
    assert "hora_do_dia" in importancias
    assert "contagem_na_ultima_hora" in importancias
    assert len(importancias) == 11
    assert abs(sum(importancias.values()) - 1.0) < 1e-6
    assert all(v >= 0.0 for v in importancias.values())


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


def teste_classificador_binario_nao_preve_com_pouco_historico():
    preditor = PreditorClassificadorBinario(horizonte_segundos=60.0)
    resultado = preditor.prever([1.0, 2.0, 3.0], 3.0)
    assert resultado is None


def teste_classificador_binario_treina_com_historico_suficiente():
    preditor = PreditorClassificadorBinario(horizonte_segundos=60.0, tamanho_minimo_do_historico=10)
    chegadas = gerar_chegadas_constante(24, random.Random(42))
    preditor.treinar(chegadas[:50])
    assert preditor.modelo_treinado is True


def teste_classificador_binario_preve_classe_1_para_workload_rapido():
    """Com horizonte grande e chegadas frequentes, classe 1 (gap < S) deve dominar."""
    # pico_comercial: ~65-70 reqs/dia → intervalo médio ~1200s. Com horizonte=3600s a maioria dos
    # gaps e < 3600s → classe 1 deve ser a mais prevista.
    chegadas = gerar_chegadas_pico_comercial(168, random.Random(1))
    preditor = PreditorClassificadorBinario(horizonte_segundos=3600.0)
    preditor.treinar(chegadas)
    assert preditor.modelo_treinado is True
    resultado = preditor.prever(chegadas, chegadas[-1])
    assert resultado is not None
    # classe 1 → resultado < chegadas[-1] + 3600
    assert resultado < chegadas[-1] + 3600.0


def teste_classificador_binario_preve_classe_0_para_workload_lento():
    """Com horizonte muito pequeno e chegadas esporadicas, classe 0 deve dominar."""
    chegadas = gerar_chegadas_esporadico(168, random.Random(1))
    preditor = PreditorClassificadorBinario(horizonte_segundos=1.0)
    preditor.treinar(chegadas)
    # Se so uma classe presente no treino, modelo nao e treinado (retorna None)
    # ou se treinado, classe 0 deve dominar
    resultado = preditor.prever(chegadas, chegadas[-1])
    if resultado is not None and preditor.modelo_treinado:
        # classe 0 → resultado = instante + horizonte + 61
        assert resultado >= chegadas[-1] + 1.0 + 61.0 - 1e-9


def teste_classificador_binario_retorna_meio_horizonte_para_classe_1():
    """Classe 1 retorna instante + horizonte * 0.5."""
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    preditor = PreditorClassificadorBinario(horizonte_segundos=600.0)
    preditor.treinar(chegadas)
    if not preditor.modelo_treinado:
        return
    resultado = preditor.prever(chegadas, 1000.0)
    if resultado is not None:
        # Deve ser 1000 + 300 OU 1000 + 661 dependendo da classe
        assert resultado in (1000.0 + 300.0, 1000.0 + 600.0 + 61.0)


def teste_classificador_binario_obter_importancia_antes_treinar():
    preditor = PreditorClassificadorBinario(horizonte_segundos=60.0)
    assert preditor.obter_importancia_das_features() is None


def teste_classificador_binario_obter_importancia_apos_treinar():
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    preditor = PreditorClassificadorBinario(horizonte_segundos=60.0, tamanho_minimo_do_historico=10)
    preditor.treinar(chegadas[:100])
    if not preditor.modelo_treinado:
        return
    importancias = preditor.obter_importancia_das_features()
    assert importancias is not None
    assert "hora_do_dia" in importancias
    assert "contagem_na_ultima_hora" in importancias
    assert len(importancias) == 11
    assert abs(sum(importancias.values()) - 1.0) < 1e-6


def teste_criar_funcao_de_previsao_classificador_binario():
    funcao, preditor = criar_funcao_de_previsao("classificador_binario", horizonte_segundos=60.0)
    assert isinstance(preditor, PreditorClassificadorBinario)
    resultado = funcao([1.0, 2.0, 3.0], 3.0)
    assert resultado is None


def teste_classificador_binario_resultado_e_exatamente_duas_opcoes():
    """O resultado de prever() so pode ser instante+S*0.5 ou instante+S+61."""
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    preditor = PreditorClassificadorBinario(horizonte_segundos=120.0)
    preditor.treinar(chegadas)
    if not preditor.modelo_treinado:
        return
    instante = chegadas[-1]
    resultado = preditor.prever(chegadas, instante)
    if resultado is not None:
        opcao_classe_1 = instante + 60.0
        opcao_classe_0 = instante + 120.0 + 61.0
        assert abs(resultado - opcao_classe_1) < 1e-9 or abs(resultado - opcao_classe_0) < 1e-9


def teste_classificador_binario_nao_treina_com_classe_unica():
    """Quando todos os gaps sao > S (ou < S), nao treina para evitar modelo trivial."""
    # S=1: gaps constante ~1200s → todos 0 → uma unica classe → nao treina
    chegadas = gerar_chegadas_constante(24, random.Random(42))
    preditor = PreditorClassificadorBinario(horizonte_segundos=1.0)
    preditor.treinar(chegadas)
    assert preditor.modelo_treinado is False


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
