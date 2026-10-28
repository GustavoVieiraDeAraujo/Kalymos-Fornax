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
    """Regressao: antes da correcao, o pre-aquecimento previsto para t=299.2
    fazia ativo_ate saltar na hora (sem passar pelo gap [260, 299.2]), e a
    chegada real em t=280 (que cai nesse gap) era erradamente classificada
    como banco_estava_ativo=True. O cold start verdadeiro em t=280 tem que
    ser contado, e o tempo ativo tem que bater com a mesclagem correta das
    janelas (249.2s), nao com a soma incremental antiga (230.0s)."""
    chegadas = [0.0, 50.0, 200.0, 280.0]
    resultado = executar_pre_aquecimento_adaptativo(
        chegadas, 60.0, random.Random(42), _previsor_que_subestima_chegada_em_200,
        antecedencia_do_pre_aquecimento=0.8,
    )
    assert resultado.numero_de_cold_starts == 3
    assert resultado.eventos[3].houve_cold_start is True
    assert abs(resultado.tempo_total_ativo_segundos - 249.2) < 0.01


def teste_e4c_nao_classifica_chegada_real_dentro_do_gap_como_ativa():
    chegadas = [0.0, 50.0, 200.0, 280.0]
    resultado = executar_bidirecional(
        chegadas, 60.0, random.Random(42), _previsor_que_subestima_chegada_em_200,
        antecedencia_do_pre_aquecimento=0.8,
    )
    assert resultado.numero_de_cold_starts == 3
    assert resultado.eventos[3].houve_cold_start is True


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
