"""Testes para os modelos de dados."""

from motor.modelos import (
    Estrategia,
    PerfilDeCarga,
    EstadoDaRodada,
    ResultadoDaRodada,
    EventoDeRequisicao,
    ConfiguracaoDaRodada,
)


def teste_estrategia_possui_sete_valores():
    assert len(Estrategia) == 7


def teste_perfil_de_carga_possui_quatro_valores():
    assert len(PerfilDeCarga) == 4


def teste_estado_da_rodada_possui_quatro_valores():
    assert len(EstadoDaRodada) == 4


def teste_configuracao_da_rodada_valores_padrao():
    configuracao = ConfiguracaoDaRodada(
        semente=1,
        estrategia=Estrategia.E1,
        perfil_de_carga=PerfilDeCarga.COMERCIAL,
        tempo_limite_de_suspensao_segundos=60.0,
        margem_de_conservadorismo=1.0,
    )
    assert configuracao.horas_simuladas == 168
    assert configuracao.identificador_do_trace is None


def teste_resultado_percentual_de_cold_starts_sem_requisicoes():
    resultado = ResultadoDaRodada()
    assert resultado.percentual_de_cold_starts == 0.0


def teste_resultado_percentual_de_cold_starts_com_dados():
    resultado = ResultadoDaRodada(
        numero_de_cold_starts=25,
        numero_de_requisicoes=100,
    )
    assert resultado.percentual_de_cold_starts == 25.0


def teste_evento_de_requisicao_valores_padrao():
    evento = EventoDeRequisicao(instante_segundos=10.0)
    assert evento.houve_cold_start is False
    assert evento.banco_estava_ativo is True
    assert evento.latencia_cold_start_segundos == 0.0
