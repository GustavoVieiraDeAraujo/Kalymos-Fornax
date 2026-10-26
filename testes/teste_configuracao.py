"""Testes para o carregamento de configuracao YAML."""

import tempfile
from pathlib import Path

from motor.configuracao import (
    ConfiguracaoGeral,
    ConfiguracaoDaGrade,
    ConfiguracaoDoNeon,
    carregar_configuracao,
)


def teste_configuracao_padrao_sem_arquivo():
    caminho = Path("/tmp/arquivo_inexistente_xyz.yaml")
    config = carregar_configuracao(caminho)
    assert isinstance(config, ConfiguracaoGeral)
    assert config.nivel_de_log == "INFO"
    assert len(config.grade.sementes) == 30


def teste_configuracao_com_arquivo_vazio():
    with tempfile.NamedTemporaryFile(suffix=".yaml", mode="w", delete=False) as arq:
        arq.write("")
        caminho = Path(arq.name)
    config = carregar_configuracao(caminho)
    assert isinstance(config, ConfiguracaoGeral)
    caminho.unlink()


def teste_configuracao_completa():
    conteudo = """
grade:
  sementes: [1, 2, 3]
  horas_simuladas: 48
  tempos_limite_de_suspensao: [30.0]
  margens_de_conservadorismo: [1.5]
neon:
  host: "10.0.0.1"
  porta: 5432
  banco: "teste"
  usuario: "admin"
  caminho: "/usr/local/neon"
banco_de_resultados:
  host: "10.0.0.2"
  porta: 5433
  banco: "meus_resultados"
  usuario: "meu_usuario"
nivel_de_log: "DEBUG"
caminho_do_trace_alibaba: "/dados/trace.csv"
"""
    with tempfile.NamedTemporaryFile(suffix=".yaml", mode="w", delete=False) as arq:
        arq.write(conteudo)
        caminho = Path(arq.name)
    config = carregar_configuracao(caminho)
    assert config.grade.sementes == [1, 2, 3]
    assert config.grade.horas_simuladas == 48
    assert config.grade.tempos_limite_de_suspensao == [30.0]
    assert config.grade.margens_de_conservadorismo == [1.5]
    assert config.neon.host == "10.0.0.1"
    assert config.neon.porta == 5432
    assert config.neon.banco == "teste"
    assert config.neon.usuario == "admin"
    assert config.neon.caminho == "/usr/local/neon"
    assert config.nivel_de_log == "DEBUG"
    assert config.caminho_do_trace_alibaba == "/dados/trace.csv"
    assert config.banco_de_resultados.host == "10.0.0.2"
    assert config.banco_de_resultados.porta == 5433
    assert config.banco_de_resultados.banco == "meus_resultados"
    assert config.banco_de_resultados.usuario == "meu_usuario"
    caminho.unlink()


def teste_configuracao_parcial_somente_grade():
    conteudo = """
grade:
  sementes: [42]
"""
    with tempfile.NamedTemporaryFile(suffix=".yaml", mode="w", delete=False) as arq:
        arq.write(conteudo)
        caminho = Path(arq.name)
    config = carregar_configuracao(caminho)
    assert config.grade.sementes == [42]
    assert config.grade.horas_simuladas == 168
    assert config.neon.host == "127.0.0.1"
    caminho.unlink()


def teste_configuracao_parcial_somente_neon():
    conteudo = """
neon:
  host: "192.168.1.1"
"""
    with tempfile.NamedTemporaryFile(suffix=".yaml", mode="w", delete=False) as arq:
        arq.write(conteudo)
        caminho = Path(arq.name)
    config = carregar_configuracao(caminho)
    assert config.neon.host == "192.168.1.1"
    assert config.neon.porta == 55432
    assert len(config.grade.sementes) == 30
    caminho.unlink()


def teste_dataclass_grade_valores_padrao():
    grade = ConfiguracaoDaGrade()
    assert len(grade.sementes) == 30
    assert grade.horas_simuladas == 168
    assert len(grade.tempos_limite_de_suspensao) == 6
    assert len(grade.margens_de_conservadorismo) == 7
    assert len(grade.cenarios_de_cold_start) == 3
    assert len(grade.modelos_preditivos) == 3


def teste_dataclass_neon_valores_padrao():
    neon = ConfiguracaoDoNeon()
    assert neon.host == "127.0.0.1"
    assert neon.porta == 55432
    assert neon.banco == "postgres"
    assert neon.usuario == "cloud_admin"


def teste_dataclass_geral_valores_padrao():
    geral = ConfiguracaoGeral()
    assert geral.banco_de_resultados.host == "localhost"
    assert geral.banco_de_resultados.banco == "coldstart"
    assert geral.caminho_do_trace_alibaba == ""
    assert geral.nivel_de_log == "INFO"


def teste_configuracao_parcial_somente_banco_de_resultados():
    conteudo = """
banco_de_resultados:
  host: "db.interno"
"""
    with tempfile.NamedTemporaryFile(suffix=".yaml", mode="w", delete=False) as arq:
        arq.write(conteudo)
        caminho = Path(arq.name)
    config = carregar_configuracao(caminho)
    assert config.banco_de_resultados.host == "db.interno"
    assert config.banco_de_resultados.porta == 5432
    caminho.unlink()
