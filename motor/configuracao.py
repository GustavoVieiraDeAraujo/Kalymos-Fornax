"""Carrega e valida a configuracao do experimento a partir de YAML."""

import yaml
from pathlib import Path
from dataclasses import field, dataclass


@dataclass
class ConfiguracaoDaGrade:
    sementes: list[int] = field(default_factory=lambda: list(range(1, 11)))
    horas_simuladas: int = 168
    tempos_limite_de_suspensao: list[float] = field(default_factory=lambda: [10.0, 60.0, 300.0])
    margens_de_conservadorismo: list[float] = field(default_factory=lambda: [0.5, 1.0, 2.0])


@dataclass
class ConfiguracaoDoNeon:
    host: str = "127.0.0.1"
    porta: int = 55432
    banco: str = "postgres"
    usuario: str = "cloud_admin"
    caminho: str = ""


@dataclass
class ConfiguracaoGeral:
    grade: ConfiguracaoDaGrade = field(default_factory=ConfiguracaoDaGrade)
    neon: ConfiguracaoDoNeon = field(default_factory=ConfiguracaoDoNeon)
    caminho_do_banco_de_resultados: str = "resultados.db"
    caminho_do_trace_alibaba: str = ""
    nivel_de_log: str = "INFO"


def carregar_configuracao(caminho: Path) -> ConfiguracaoGeral:
    """Le o arquivo YAML e retorna a configuracao validada."""
    if not caminho.exists():
        return ConfiguracaoGeral()
    with open(caminho) as arquivo:
        dados = yaml.safe_load(arquivo) or {}
    grade = ConfiguracaoDaGrade()
    if "grade" in dados:
        dados_grade = dados["grade"]
        if "sementes" in dados_grade:
            grade.sementes = dados_grade["sementes"]
        if "horas_simuladas" in dados_grade:
            grade.horas_simuladas = dados_grade["horas_simuladas"]
        if "tempos_limite_de_suspensao" in dados_grade:
            grade.tempos_limite_de_suspensao = dados_grade["tempos_limite_de_suspensao"]
        if "margens_de_conservadorismo" in dados_grade:
            grade.margens_de_conservadorismo = dados_grade["margens_de_conservadorismo"]
    neon = ConfiguracaoDoNeon()
    if "neon" in dados:
        dados_neon = dados["neon"]
        if "host" in dados_neon:
            neon.host = dados_neon["host"]
        if "porta" in dados_neon:
            neon.porta = dados_neon["porta"]
        if "banco" in dados_neon:
            neon.banco = dados_neon["banco"]
        if "usuario" in dados_neon:
            neon.usuario = dados_neon["usuario"]
        if "caminho" in dados_neon:
            neon.caminho = dados_neon["caminho"]
    return ConfiguracaoGeral(
        grade=grade,
        neon=neon,
        nivel_de_log=dados.get("nivel_de_log", "INFO"),
        caminho_do_trace_alibaba=dados.get("caminho_do_trace_alibaba", ""),
        caminho_do_banco_de_resultados=dados.get("caminho_do_banco_de_resultados", "resultados.db"),
    )
