"""Controle programatico do Neon OSS para experimentos em infraestrutura real."""

import time
import logging
import subprocess

import psycopg2

logger = logging.getLogger(__name__)


class ControleDoNeon:
    """Gerencia suspensao e retomada do Neon OSS localmente."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        porta: int = 55432,
        usuario: str = "cloud_admin",
        banco: str = "postgres",
        caminho_do_neon: str = "/home/araujo/Desenvolvimento/Projetos/Ecossistema-Kalimos/tcc/poc-prewarming/neon-oss",
    ):
        self.host = host
        self.porta = porta
        self.banco = banco
        self.usuario = usuario
        self.caminho_do_neon = caminho_do_neon
        self.string_de_conexao = f"host={host} port={porta} user={usuario} dbname={banco}"

    def verificar_se_esta_ativo(self) -> bool:
        """Tenta conectar ao banco para verificar se esta respondendo."""
        try:
            conexao = psycopg2.connect(self.string_de_conexao, connect_timeout=3)
            conexao.close()
            return True
        except psycopg2.OperationalError:
            return False

    def medir_tempo_de_cold_start(self) -> float:
        """Mede o tempo real de cold start conectando ao banco suspenso."""
        if self.verificar_se_esta_ativo():
            logger.warning("Banco ja esta ativo, nao ha cold start para medir")
            return 0.0
        inicio = time.perf_counter()
        try:
            conexao = psycopg2.connect(self.string_de_conexao, connect_timeout=30)
            with conexao.cursor() as cursor:
                cursor.execute("SELECT 1")
            conexao.close()
        except psycopg2.OperationalError as erro:
            logger.error("Falha ao conectar durante medicao de cold start: %s", erro)
            return -1.0
        duracao = time.perf_counter() - inicio
        logger.info("Cold start medido: %.3f segundos", duracao)
        return duracao

    def executar_consulta(self, consulta: str = "SELECT 1") -> float:
        """Executa uma consulta e retorna o tempo de resposta em segundos."""
        inicio = time.perf_counter()
        try:
            conexao = psycopg2.connect(self.string_de_conexao, connect_timeout=30)
            cursor = conexao.cursor()
            cursor.execute(consulta)
            cursor.fetchall()
            cursor.close()
            conexao.close()
        except psycopg2.OperationalError as erro:
            logger.error("Falha na consulta: %s", erro)
            return -1.0
        return time.perf_counter() - inicio

    def aguardar_suspensao(self, tempo_limite_segundos: float, intervalo_de_verificacao: float = 1.0) -> bool:
        """Aguarda ate que o banco esteja suspenso ou o tempo limite expire."""
        inicio = time.time()
        while time.time() - inicio < tempo_limite_segundos:
            if not self.verificar_se_esta_ativo():
                tempo_decorrido = time.time() - inicio
                logger.info("Banco suspendeu apos %.1f segundos", tempo_decorrido)
                return True
            time.sleep(intervalo_de_verificacao)
        logger.warning(
            "Banco nao suspendeu dentro do limite de %.0f segundos",
            tempo_limite_segundos,
        )
        return False

    def aguardar_ativacao(self, tempo_limite_segundos: float = 30.0) -> bool:
        """Aguarda ate que o banco esteja ativo apos uma conexao."""
        inicio = time.time()
        while time.time() - inicio < tempo_limite_segundos:
            if self.verificar_se_esta_ativo():
                return True
            time.sleep(0.1)
        return False

    def calibrar_cold_start(self, numero_de_medicoes: int = 100) -> dict:
        """Faz multiplas medicoes de cold start para calibracao estatistica."""
        medicoes = []
        for indice in range(numero_de_medicoes):
            logger.info("Calibracao %d/%d", indice + 1, numero_de_medicoes)
            self.aguardar_suspensao(tempo_limite_segundos=600)
            duracao = self.medir_tempo_de_cold_start()
            if duracao > 0:
                medicoes.append(duracao)
            time.sleep(1.0)
        if not medicoes:
            return {"erro": "nenhuma medicao valida"}
        medicoes_ordenadas = sorted(medicoes)
        total = len(medicoes_ordenadas)
        return {
            "quantidade": total,
            "media": sum(medicoes_ordenadas) / total,
            "mediana": medicoes_ordenadas[total // 2],
            "minimo": medicoes_ordenadas[0],
            "maximo": medicoes_ordenadas[-1],
            "percentil_95": medicoes_ordenadas[int(total * 0.95)],
            "percentil_99": medicoes_ordenadas[int(total * 0.99)],
            "todas_as_medicoes": medicoes_ordenadas,
        }
