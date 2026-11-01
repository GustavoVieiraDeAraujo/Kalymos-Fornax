"""Testes para os geradores de perfis de carga."""

import random

from motor.perfis_de_carga import (
    gerar_chegadas_constante,
    gerar_chegadas_esporadico,
    gerar_chegadas_pico_comercial,
)


def teste_pico_comercial_gera_chegadas():
    chegadas = gerar_chegadas_pico_comercial(168, random.Random(42))
    assert len(chegadas) > 0
    assert all(chegadas[i] < chegadas[i + 1] for i in range(len(chegadas) - 1))


def teste_pico_comercial_respeita_limite_de_tempo():
    horas = 24
    chegadas = gerar_chegadas_pico_comercial(horas, random.Random(1))
    assert all(0 <= instante < horas * 3600 for instante in chegadas)


def teste_constante_gera_chegadas():
    chegadas = gerar_chegadas_constante(168, random.Random(42))
    assert len(chegadas) > 0
    assert all(chegadas[i] < chegadas[i + 1] for i in range(len(chegadas) - 1))


def teste_constante_taxa_personalizada():
    chegadas_lenta = gerar_chegadas_constante(24, random.Random(42), taxa_por_hora=1.0)
    chegadas_rapida = gerar_chegadas_constante(24, random.Random(42), taxa_por_hora=10.0)
    assert len(chegadas_rapida) > len(chegadas_lenta)


def teste_esporadico_gera_chegadas():
    chegadas = gerar_chegadas_esporadico(168, random.Random(42))
    assert len(chegadas) > 0
    assert all(chegadas[i] <= chegadas[i + 1] for i in range(len(chegadas) - 1))


def teste_esporadico_tem_rajadas():
    chegadas = gerar_chegadas_esporadico(168, random.Random(42))
    intervalos = [chegadas[i] - chegadas[i - 1] for i in range(1, len(chegadas))]
    intervalos_curtos = sum(1 for intervalo in intervalos if intervalo < 60)
    intervalos_longos = sum(1 for intervalo in intervalos if intervalo > 3600)
    assert intervalos_curtos > 0
    assert intervalos_longos > 0


def teste_reprodutibilidade_com_mesma_semente():
    chegadas_a = gerar_chegadas_pico_comercial(168, random.Random(42))
    chegadas_b = gerar_chegadas_pico_comercial(168, random.Random(42))
    assert chegadas_a == chegadas_b


def _escrever_linha_do_trace(escritor, usuario, start_time):
    # Schema real do pai_job_table.csv (cluster-trace-gpu-v2020), SEM
    # cabecalho: job_name, inst_id, user, status, start_time, end_time.
    # carregar_trace_alibaba_pai le por posicao (indice 2 = user, indice 4 =
    # start_time), entao o fixture do teste tem que ter essas 6 colunas na
    # mesma ordem pra exercitar o parser de verdade.
    escritor.writerow(["job_fake", "inst_fake", usuario, "Running", start_time, ""])


def teste_carregar_trace_alibaba_pai():
    import csv
    import tempfile
    from pathlib import Path
    from motor.perfis_de_carga import carregar_trace_alibaba_pai
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, newline="") as arq:
        escritor = csv.writer(arq)
        _escrever_linha_do_trace(escritor, "u1", "100.0")
        _escrever_linha_do_trace(escritor, "u1", "200.0")
        _escrever_linha_do_trace(escritor, "u2", "150.0")
        _escrever_linha_do_trace(escritor, "u1", "300.0")
        caminho = Path(arq.name)
    chegadas = carregar_trace_alibaba_pai(caminho, "u1")
    assert len(chegadas) == 3
    assert chegadas[0] == 0.0
    assert chegadas[1] == 100.0
    assert chegadas[2] == 200.0
    caminho.unlink()


def teste_carregar_trace_usuario_inexistente():
    import csv
    import tempfile
    from pathlib import Path
    from motor.perfis_de_carga import carregar_trace_alibaba_pai
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, newline="") as arq:
        escritor = csv.writer(arq)
        _escrever_linha_do_trace(escritor, "u1", "100.0")
        caminho = Path(arq.name)
    chegadas = carregar_trace_alibaba_pai(caminho, "inexistente")
    assert len(chegadas) == 0
    caminho.unlink()


def teste_sementes_diferentes_geram_chegadas_diferentes():
    chegadas_a = gerar_chegadas_pico_comercial(168, random.Random(1))
    chegadas_b = gerar_chegadas_pico_comercial(168, random.Random(2))
    assert chegadas_a != chegadas_b
