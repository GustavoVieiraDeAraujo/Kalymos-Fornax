"""Carrega e valida a configuracao do experimento a partir de YAML."""

import yaml
from pathlib import Path
from dataclasses import field, dataclass


@dataclass
class ConfiguracaoDaGrade:
    sementes: list[int] = field(default_factory=lambda: list(range(1, 31)))
    horas_simuladas: int = 168
    tempos_limite_de_suspensao: list[float] = field(default_factory=lambda: [10.0, 30.0, 60.0, 120.0, 300.0, 600.0])
    margens_de_conservadorismo: list[float] = field(default_factory=lambda: [0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0])
    cenarios_de_cold_start: list[str] = field(default_factory=lambda: ["leve", "moderado", "severo"])
    modelos_preditivos: list[str] = field(default_factory=lambda: ["random_forest", "media_movel", "regressao_linear"])
    # Penalidade de custo por segundo de espera causado por cold start.
    # Analise de sensibilidade do modelo de custo (pre-projeto, Estagio A):
    # rodar com valores distintos (10.0, 20.0, 40.0) permite quantificar como
    # a escolha dessa constante afeta a comparacao relativa entre estrategias.
    # 20.0 e o valor de referencia (reflete GPU ociosa durante cold start).
    penalidade_de_cold_start: float = 20.0


@dataclass
class ConfiguracaoDoNeon:
    host: str = "127.0.0.1"
    porta: int = 55432
    banco: str = "postgres"
    usuario: str = "cloud_admin"
    caminho: str = ""


@dataclass
class ConfiguracaoDoBancoDeResultados:
    host: str = "localhost"
    porta: int = 5432
    banco: str = "coldstart"
    usuario: str = "coldstart"


@dataclass
class ConfiguracaoGeral:
    grade: ConfiguracaoDaGrade = field(default_factory=ConfiguracaoDaGrade)
    neon: ConfiguracaoDoNeon = field(default_factory=ConfiguracaoDoNeon)
    banco_de_resultados: ConfiguracaoDoBancoDeResultados = field(default_factory=ConfiguracaoDoBancoDeResultados)
    caminho_do_trace_alibaba: str = ""
    nivel_de_log: str = "INFO"
    numero_de_processos: int = 0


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
        if "cenarios_de_cold_start" in dados_grade:
            grade.cenarios_de_cold_start = dados_grade["cenarios_de_cold_start"]
        if "modelos_preditivos" in dados_grade:
            grade.modelos_preditivos = dados_grade["modelos_preditivos"]
        if "penalidade_de_cold_start" in dados_grade:
            grade.penalidade_de_cold_start = float(dados_grade["penalidade_de_cold_start"])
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
    banco_de_resultados = ConfiguracaoDoBancoDeResultados()
    if "banco_de_resultados" in dados:
        dados_banco = dados["banco_de_resultados"]
        if "host" in dados_banco:
            banco_de_resultados.host = dados_banco["host"]
        if "porta" in dados_banco:
            banco_de_resultados.porta = dados_banco["porta"]
        if "banco" in dados_banco:
            banco_de_resultados.banco = dados_banco["banco"]
        if "usuario" in dados_banco:
            banco_de_resultados.usuario = dados_banco["usuario"]
    return ConfiguracaoGeral(
        grade=grade,
        neon=neon,
        banco_de_resultados=banco_de_resultados,
        nivel_de_log=dados.get("nivel_de_log", "INFO"),
        caminho_do_trace_alibaba=dados.get("caminho_do_trace_alibaba", ""),
        numero_de_processos=dados.get("numero_de_processos", 0),
    )
