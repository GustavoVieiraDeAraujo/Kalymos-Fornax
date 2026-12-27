"""Testes para as sete estrategias de gerenciamento de cold start."""

import random

from motor.estrategias import (
    executar_bidirecional,
    executar_sempre_ligado,
    executar_scale_to_zero,
    executar_sinal_explicito,
    executar_desligamento_ativo,
    executar_pre_aquecimento_fixo,
    executar_pre_aquecimento_adaptativo,
    executar_hist,
    REQUISICOES_DE_BURN_IN,
)
from motor.preditor import criar_funcao_de_previsao
from motor.perfis_de_carga import gerar_chegadas_pico_comercial


def _gerar_chegadas():
    return gerar_chegadas_pico_comercial(168, random.Random(42))


def teste_e1_sempre_ligado_zero_cold_starts():
    chegadas = _gerar_chegadas()
    resultado = executar_sempre_ligado(chegadas, 168)
    assert resultado.numero_de_cold_starts == 0
    assert resultado.numero_de_requisicoes == len(chegadas)
    assert resultado.tempo_total_ativo_segundos == 168 * 3600


def teste_e1_custo_maximo():
    chegadas = _gerar_chegadas()
    resultado_e1 = executar_sempre_ligado(chegadas, 168)
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    assert resultado_e1.custo_total > resultado_e2.custo_total


def teste_e2_scale_to_zero_tem_cold_starts():
    chegadas = _gerar_chegadas()
    resultado = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    assert resultado.numero_de_cold_starts > 0
    assert resultado.custo_total > 0


def teste_e2_timeout_maior_menos_cold_starts():
    chegadas = _gerar_chegadas()
    resultado_curto = executar_scale_to_zero(chegadas, 10.0, random.Random(42))
    resultado_longo = executar_scale_to_zero(chegadas, 300.0, random.Random(42))
    assert resultado_longo.numero_de_cold_starts <= resultado_curto.numero_de_cold_starts


def teste_e3_pre_aquecimento_fixo_reduz_cold_starts_em_horario():
    chegadas = _gerar_chegadas()
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    resultado_e3 = executar_pre_aquecimento_fixo(chegadas, 168, 60.0, random.Random(42))
    assert resultado_e3.numero_de_cold_starts < resultado_e2.numero_de_cold_starts


def teste_e3_custo_maior_que_e2():
    chegadas = _gerar_chegadas()
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    resultado_e3 = executar_pre_aquecimento_fixo(chegadas, 168, 60.0, random.Random(42))
    assert resultado_e3.custo_total > resultado_e2.custo_total


def teste_e3_resultado_independe_da_ordem_das_janelas_fixas():
    chegadas = _gerar_chegadas()
    janelas_em_ordem = ((8.0, 12.0), (14.0, 18.0))
    janelas_fora_de_ordem = ((14.0, 18.0), (8.0, 12.0))
    resultado_ordenado = executar_pre_aquecimento_fixo(
        chegadas, 168, 60.0, random.Random(42), janelas_fixas=janelas_em_ordem,
    )
    resultado_fora_de_ordem = executar_pre_aquecimento_fixo(
        chegadas, 168, 60.0, random.Random(42), janelas_fixas=janelas_fora_de_ordem,
    )
    assert resultado_ordenado.numero_de_cold_starts == resultado_fora_de_ordem.numero_de_cold_starts
    assert resultado_ordenado.custo_total == resultado_fora_de_ordem.custo_total


def teste_e4a_reduz_cold_starts_em_relacao_a_e2():
    chegadas = _gerar_chegadas()
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    resultado_e4a = executar_pre_aquecimento_adaptativo(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
    )
    assert resultado_e4a.numero_de_cold_starts < resultado_e2.numero_de_cold_starts


def _previsor_que_subestima_chegada_em_200(historico, instante):
    """Preditor de teste: so da uma previsao (super-otimista) apos a chegada
    em t=200, prevendo a proxima em t=300 quando a chegada real seguinte e
    em t=280 (dentro do intervalo que deveria ficar desligado)."""
    if instante == 200.0:
        return 300.0
    return None


def teste_e4a_nao_classifica_chegada_real_dentro_do_gap_como_ativa():
    """Regressao: antes da correcao original, o pre-aquecimento previsto para
    t=299.2 fazia ativo_ate saltar na hora (sem passar pelo gap [260, 299.2]),
    e a chegada real em t=280 (que cai nesse gap) era erradamente classificada
    como banco_estava_ativo=True. O cold start verdadeiro em t=280 tem que ser
    contado.

    A previsao do estimulo (t=300) e MAIOR que a ultima chegada real da rodada
    (t=280) -- ou seja, essa previsao nunca seria confirmada por nenhuma
    chegada real dentro desta rodada. Por isso a janela de pre-aquecimento
    correspondente nao e mais agendada (correcao do bug de janela fantasma
    alem do fim da rodada), e o tempo ativo bate com a soma pura das janelas
    reais (0-110, 200-260, 280-340 mescladas = 230.0s), sem nenhuma janela de
    pre-aquecimento somada por cima."""
    chegadas = [0.0, 50.0, 200.0, 280.0]
    resultado = executar_pre_aquecimento_adaptativo(
        chegadas, 60.0, random.Random(42), _previsor_que_subestima_chegada_em_200,
        antecedencia_do_pre_aquecimento=0.8,
    )
    assert resultado.numero_de_cold_starts == 3
    assert resultado.eventos[3].houve_cold_start is True
    assert abs(resultado.tempo_total_ativo_segundos - 230.0) < 0.01


def teste_e4c_nao_classifica_chegada_real_dentro_do_gap_como_ativa():
    chegadas = [0.0, 50.0, 200.0, 280.0]
    resultado = executar_bidirecional(
        chegadas, 60.0, random.Random(42), _previsor_que_subestima_chegada_em_200,
        antecedencia_do_pre_aquecimento=0.8,
    )
    assert resultado.numero_de_cold_starts == 3
    assert resultado.eventos[3].houve_cold_start is True


def _previsor_que_sempre_superestima_em_500(historico, instante_atual):
    return instante_atual + 500.0


def teste_e4a_preditor_que_superestima_nao_acumula_janelas_sem_limite():
    """Regressao: um preditor que SEMPRE erra pra cima (preve +500s quando o
    gap real e so +30s) reagendava uma nova janela de pre-aquecimento de ~S
    segundos a CADA chegada seguinte, porque so ativo_ate era checado (nunca
    refletia a previsao em si) e nenhuma janela antiga era descartada. Isso
    acumulava tempo_total_ativo muito maior que a propria duracao da rodada
    (chegando a ultrapassar o ultimo instante simulado). Com a correcao
    (so agenda se o alvo previsto ainda nao estiver coberto, e nunca para um
    alvo alem da ultima chegada real), o pior caso aqui degrada
    graciosamente para o mesmo tempo ativo de E2 (o preditor nao ajuda, mas
    tambem nao piora)."""
    chegadas = [i * 30.0 for i in range(50)]
    resultado_e4a = executar_pre_aquecimento_adaptativo(
        chegadas, 120.0, random.Random(42), _previsor_que_sempre_superestima_em_500,
    )
    resultado_e2 = executar_scale_to_zero(chegadas, 120.0, random.Random(42))
    assert resultado_e4a.tempo_total_ativo_segundos == resultado_e2.tempo_total_ativo_segundos
    assert resultado_e4a.tempo_total_ativo_segundos <= chegadas[-1] + 120.0


def teste_percentis_de_latencia_sao_sobre_todas_as_requisicoes():
    """A hipotese central do pre-projeto fala em 'latencia P95 de todas as
    consultas', nao so das que tiveram cold start. Com so 1 cold start em 20
    requisicoes (95% quentes, latencia 0.0), o p95 tem que ficar bem abaixo
    da latencia do cold start -- do contrario a filtragem antiga (so cold
    starts) estaria mascarando exatamente o caso de uma estrategia boa (poucos
    cold starts)."""
    chegadas = [i * 1000.0 for i in range(20)]
    resultado = executar_scale_to_zero(chegadas, 1e9, random.Random(42))
    assert resultado.numero_de_cold_starts == 1
    assert resultado.latencia_p95_segundos < resultado.latencia_maxima_segundos
    assert resultado.latencia_p50_segundos == 0.0


def teste_e4a_preditor_perfeito_tem_tempo_ativo_apenas_ligeiramente_maior():
    """Com um preditor perfeito (sempre acerta a proxima chegada exata), o
    pre-aquecimento deve custar so a antecedencia extra por evento coberto,
    nao dobrar o tempo ativo -- confirma que a correcao do teste anterior nao
    suprime o pre-aquecimento legitimo quando a previsao e boa.

    A trace precisa ter mais de REQUISICOES_DE_BURN_IN (30) chegadas para que
    o preditor passe o periodo de aquecimento e comece a tomar decisoes. Antes
    usava 5 chegadas, o que fazia E4a se comportar identicamente a E2 (burn-in
    nunca terminava), tornando a assertiva falsa."""
    chegadas = [float(i * 500) for i in range(40)]  # 40 chegadas, gap=500s, timeout=120s

    def preditor_perfeito(historico, instante_atual):
        indice = historico.index(instante_atual)
        if indice + 1 < len(chegadas):
            return chegadas[indice + 1]
        return None

    resultado = executar_pre_aquecimento_adaptativo(
        chegadas, 120.0, random.Random(42), preditor_perfeito, antecedencia_do_pre_aquecimento=0.8,
    )
    resultado_e2 = executar_scale_to_zero(chegadas, 120.0, random.Random(42))
    assert resultado.numero_de_cold_starts < resultado_e2.numero_de_cold_starts
    assert resultado.tempo_total_ativo_segundos < resultado_e2.tempo_total_ativo_segundos + 10.0
    assert resultado.tempo_total_ativo_segundos >= resultado_e2.tempo_total_ativo_segundos


def teste_e4b_reduz_custo_em_relacao_a_e2():
    chegadas = _gerar_chegadas()
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    resultado_e4b = executar_desligamento_ativo(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
    )
    assert resultado_e4b.custo_total < resultado_e2.custo_total


def teste_e4b_tempo_ativo_menor_que_e2():
    chegadas = _gerar_chegadas()
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    resultado_e4b = executar_desligamento_ativo(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
    )
    assert resultado_e4b.tempo_total_ativo_segundos < resultado_e2.tempo_total_ativo_segundos


def teste_e4c_bidirecional_reduz_cold_starts_e_custo():
    chegadas = _gerar_chegadas()
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    resultado_e4c = executar_bidirecional(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
    )
    assert resultado_e4c.numero_de_cold_starts < resultado_e2.numero_de_cold_starts
    assert resultado_e4c.custo_total < resultado_e2.custo_total


def teste_e4c_valores_positivos():
    chegadas = _gerar_chegadas()
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    resultado = executar_bidirecional(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
    )
    assert resultado.custo_total > 0
    assert resultado.tempo_total_ativo_segundos > 0


def teste_e5_sinal_perfeito_minimo_cold_starts():
    chegadas = _gerar_chegadas()
    resultado = executar_sinal_explicito(chegadas, 60.0, random.Random(42))
    assert resultado.numero_de_cold_starts <= 1


def teste_e5_com_ruido_mais_cold_starts():
    chegadas = _gerar_chegadas()
    resultado_perfeito = executar_sinal_explicito(chegadas, 60.0, random.Random(42))
    resultado_ruidoso = executar_sinal_explicito(
        chegadas, 60.0, random.Random(42),
        desvio_do_ruido_segundos=5.0,
        gerador_de_ruido=random.Random(99),
    )
    assert resultado_ruidoso.numero_de_cold_starts >= resultado_perfeito.numero_de_cold_starts


def teste_todas_estrategias_contam_requisicoes_corretamente():
    chegadas = _gerar_chegadas()
    total = len(chegadas)
    resultado_e1 = executar_sempre_ligado(chegadas, 168)
    resultado_e2 = executar_scale_to_zero(chegadas, 60.0, random.Random(42))
    assert resultado_e1.numero_de_requisicoes == total
    assert resultado_e2.numero_de_requisicoes == total


def teste_cold_starts_nunca_excedem_requisicoes():
    chegadas = _gerar_chegadas()
    resultado = executar_scale_to_zero(chegadas, 10.0, random.Random(42))
    assert resultado.numero_de_cold_starts <= resultado.numero_de_requisicoes


def _chegadas_periodicas(quantidade: int, intervalo: float = 100.0) -> list[float]:
    """Gaps bem acima de qualquer S testado abaixo (30s), pra que o preditor
    (media movel, treina com so 3 chegadas) tente desligar antecipadamente
    na primeira oportunidade possivel se o burn-in nao estiver em vigor."""
    return [i * intervalo for i in range(quantidade)]


def teste_e4b_burn_in_e_identico_a_e2_enquanto_dentro_da_janela():
    """Com exatamente REQUISICOES_DE_BURN_IN chegadas, indice nunca chega a
    REQUISICOES_DE_BURN_IN (0-indexed) -- nenhuma decisao de desligamento
    deveria disparar, e o resultado tem que ser idêntico ao de E2 puro."""
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado_e4b = executar_desligamento_ativo(
        chegadas, 30.0, random.Random(1), funcao_de_previsao,
    )
    resultado_e2 = executar_scale_to_zero(chegadas, 30.0, random.Random(1))
    assert resultado_e4b.tempo_total_ativo_segundos == resultado_e2.tempo_total_ativo_segundos
    assert resultado_e4b.numero_de_cold_starts == resultado_e2.numero_de_cold_starts


def teste_e4c_burn_in_e_identico_a_e2_enquanto_dentro_da_janela():
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado_e4c = executar_bidirecional(
        chegadas, 30.0, random.Random(1), funcao_de_previsao,
    )
    resultado_e2 = executar_scale_to_zero(chegadas, 30.0, random.Random(1))
    assert resultado_e4c.tempo_total_ativo_segundos == resultado_e2.tempo_total_ativo_segundos
    assert resultado_e4c.numero_de_cold_starts == resultado_e2.numero_de_cold_starts


def teste_e4b_apos_burn_in_passa_a_tomar_decisoes_de_desligamento():
    """Controle negativo do teste anterior: com chegadas suficientes pra
    passar do burn-in, E4b TEM que diferir de E2 (desligar antecipadamente
    pelo menos uma vez) -- senao os dois testes de burn-in acima poderiam
    estar passando so porque a estrategia nunca desliga em lugar nenhum."""
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN + 10, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado_e4b = executar_desligamento_ativo(
        chegadas, 30.0, random.Random(1), funcao_de_previsao,
    )
    resultado_e2 = executar_scale_to_zero(chegadas, 30.0, random.Random(1))
    assert resultado_e4b.tempo_total_ativo_segundos < resultado_e2.tempo_total_ativo_segundos


def teste_hist_sem_cold_start_em_chegadas_regulares_apos_aquecer():
    """Gaps constantes e pequenos (10s): depois que o histograma tem
    amostras suficientes, o percentil 99 dos gaps observados cobre
    folgadamente o proximo gap real (tambem ~10s), entao nao deveria haver
    cold start nenhum apos a fase inicial de poucas amostras."""
    chegadas = [i * 10.0 for i in range(100)]
    resultado = executar_hist(chegadas, random.Random(1))
    # So as primeiras GAPS_MINIMOS_PARA_HISTOGRAMA_HIST (5) chegadas podem
    # eventualmente cair no fallback generoso (que tambem nao deveria gerar
    # cold start aqui, mas o teste e tolerante a isso); depois disso, zero.
    assert resultado.numero_de_cold_starts <= 1
    assert resultado.numero_de_requisicoes == 100


def teste_hist_detecta_gap_grande_como_cold_start():
    """Historico de gaps pequenos (10s) seguido por um gap muito maior
    (1000s, bem acima do percentil 99 aprendido) tem que gerar cold start
    na chegada que rompe o padrao."""
    chegadas = [i * 10.0 for i in range(20)] + [20 * 10.0 + 1000.0]
    resultado = executar_hist(chegadas, random.Random(1))
    assert resultado.numero_de_cold_starts >= 1


# --- Testes das novas metricas: recall, desligamentos antecipados, penalidade ---

def teste_recall_e_none_para_estrategias_sem_desligamento_ativo():
    chegadas = _gerar_chegadas()
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    assert executar_sempre_ligado(chegadas, 168).recall_de_desligamento is None
    assert executar_scale_to_zero(chegadas, 60.0, random.Random(1)).recall_de_desligamento is None
    assert executar_pre_aquecimento_fixo(chegadas, 168, 60.0, random.Random(1)).recall_de_desligamento is None
    assert executar_pre_aquecimento_adaptativo(chegadas, 60.0, random.Random(1), funcao_de_previsao).recall_de_desligamento is None
    assert executar_hist(chegadas, random.Random(1)).recall_de_desligamento is None
    assert executar_sinal_explicito(chegadas, 60.0, random.Random(1)).recall_de_desligamento is None


def teste_recall_e4b_esta_entre_0_e_1_apos_burn_in():
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN + 20, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado = executar_desligamento_ativo(chegadas, 30.0, random.Random(1), funcao_de_previsao)
    assert resultado.recall_de_desligamento is not None
    assert 0.0 <= resultado.recall_de_desligamento <= 1.0


def teste_recall_e4c_esta_entre_0_e_1_apos_burn_in():
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN + 20, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado = executar_bidirecional(chegadas, 30.0, random.Random(1), funcao_de_previsao)
    assert resultado.recall_de_desligamento is not None
    assert 0.0 <= resultado.recall_de_desligamento <= 1.0


def teste_numero_de_desligamentos_e_zero_para_estrategias_sem_desligamento_ativo():
    chegadas = _gerar_chegadas()
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    assert executar_sempre_ligado(chegadas, 168).numero_de_desligamentos_antecipados == 0
    assert executar_scale_to_zero(chegadas, 60.0, random.Random(1)).numero_de_desligamentos_antecipados == 0
    assert executar_pre_aquecimento_fixo(chegadas, 168, 60.0, random.Random(1)).numero_de_desligamentos_antecipados == 0
    assert executar_hist(chegadas, random.Random(1)).numero_de_desligamentos_antecipados == 0
    assert executar_sinal_explicito(chegadas, 60.0, random.Random(1)).numero_de_desligamentos_antecipados == 0


def teste_e4b_conta_desligamentos_antecipados_apos_burn_in():
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN + 20, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado = executar_desligamento_ativo(chegadas, 30.0, random.Random(1), funcao_de_previsao)
    assert resultado.numero_de_desligamentos_antecipados > 0


def teste_e4c_conta_desligamentos_antecipados_apos_burn_in():
    chegadas = _chegadas_periodicas(REQUISICOES_DE_BURN_IN + 20, intervalo=100.0)
    funcao_de_previsao, _ = criar_funcao_de_previsao("media_movel")
    resultado = executar_bidirecional(chegadas, 30.0, random.Random(1), funcao_de_previsao)
    assert resultado.numero_de_desligamentos_antecipados > 0


def teste_penalidade_maior_aumenta_custo_proporcional_e4b():
    """Dobrar a penalidade de cold start deve dobrar (aproximadamente) o
    custo incremental dos cold starts em relacao ao tempo ativo."""
    chegadas = _gerar_chegadas()
    funcao_de_previsao, _ = criar_funcao_de_previsao()
    res_10 = executar_desligamento_ativo(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
        custo_da_espera_por_segundo=10.0,
    )
    res_20 = executar_desligamento_ativo(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
        custo_da_espera_por_segundo=20.0,
    )
    res_40 = executar_desligamento_ativo(
        chegadas, 60.0, random.Random(42), funcao_de_previsao,
        custo_da_espera_por_segundo=40.0,
    )
    # Com mais penalidade, a estrategia tende a ser mais conservadora (menos
    # desligamentos arriscados), mas o custo total tende a ser maior quando
    # ocorrem cold starts; aqui apenas verificamos que a ordenacao e coerente.
    assert res_10.custo_total <= res_20.custo_total
    assert res_20.custo_total <= res_40.custo_total
