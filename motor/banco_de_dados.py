"""Persistencia dos resultados experimentais em PostgreSQL."""

import os
import json
import psycopg2
import psycopg2.extras
from datetime import datetime

from motor.modelos import (
    Estrategia,
    ResultadoDaRodada,
    EstadoDaRodada,
    PerfilDeCarga,
    CenarioDeColdStart,
    ModeloPreditivo,
    ConfiguracaoDaRodada,
)


class BancoDeResultados:
    """Gerencia a persistencia de rodadas e resultados em PostgreSQL."""

    def __init__(
        self,
        host: str = "localhost",
        porta: int = 5432,
        banco: str = "coldstart",
        usuario: str = "coldstart",
    ):
        self.parametros_de_conexao = {
            "host": host,
            "porta": porta,
            "banco": banco,
            "usuario": usuario,
        }
        self.conexao = psycopg2.connect(
            host=host,
            port=porta,
            dbname=banco,
            user=usuario,
            password=os.environ.get("TCC_PG_SENHA", ""),
            cursor_factory=psycopg2.extras.RealDictCursor,
        )
        self._criar_tabelas()

    def _criar_tabelas(self) -> None:
        with self.conexao.cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS rodadas (
                    id SERIAL PRIMARY KEY,
                    estado TEXT NOT NULL DEFAULT 'pendente',
                    semente INTEGER NOT NULL,
                    estrategia TEXT NOT NULL,
                    perfil_de_carga TEXT NOT NULL,
                    horas_simuladas INTEGER NOT NULL,
                    margem_de_conservadorismo REAL NOT NULL,
                    tempo_limite_de_suspensao_segundos REAL NOT NULL,
                    identificador_do_trace TEXT,
                    cenario_de_cold_start TEXT NOT NULL DEFAULT 'moderado',
                    modelo_preditivo TEXT NOT NULL DEFAULT 'random_forest',
                    infraestrutura_real BOOLEAN NOT NULL DEFAULT false,
                    inicio_da_execucao TEXT,
                    fim_da_execucao TEXT,
                    criado_em TIMESTAMPTZ NOT NULL DEFAULT now()
                );

                CREATE TABLE IF NOT EXISTS resultados (
                    id SERIAL PRIMARY KEY,
                    rodada_id INTEGER NOT NULL UNIQUE REFERENCES rodadas(id),
                    custo_total REAL NOT NULL,
                    custo_do_banco_ligado REAL NOT NULL,
                    custo_da_espera_por_cold_start REAL NOT NULL,
                    numero_de_cold_starts INTEGER NOT NULL,
                    numero_de_requisicoes INTEGER NOT NULL,
                    tempo_total_ativo_segundos REAL NOT NULL,
                    tempo_total_de_espera_segundos REAL NOT NULL,
                    latencia_media_segundos REAL NOT NULL,
                    latencia_maxima_segundos REAL NOT NULL,
                    percentual_de_cold_starts REAL NOT NULL,
                    acuracia_do_preditor REAL,
                    latencia_p50_segundos REAL NOT NULL DEFAULT 0.0,
                    latencia_p90_segundos REAL NOT NULL DEFAULT 0.0,
                    latencia_p95_segundos REAL NOT NULL DEFAULT 0.0,
                    latencia_p99_segundos REAL NOT NULL DEFAULT 0.0,
                    numero_de_transicoes_frio_quente INTEGER NOT NULL DEFAULT 0,
                    tempo_medio_entre_cold_starts_segundos REAL NOT NULL DEFAULT 0.0,
                    tempo_ate_primeiro_cold_start_segundos REAL NOT NULL DEFAULT 0.0,
                    maior_sequencia_sem_cold_start INTEGER NOT NULL DEFAULT 0,
                    custo_normalizado_por_requisicao REAL NOT NULL DEFAULT 0.0,
                    eventos_json TEXT
                );

                CREATE TABLE IF NOT EXISTS heartbeats (
                    id SERIAL PRIMARY KEY,
                    rodada_id INTEGER NOT NULL REFERENCES rodadas(id),
                    instante TIMESTAMPTZ NOT NULL DEFAULT now(),
                    progresso_percentual REAL,
                    mensagem TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_rodadas_estado ON rodadas(estado);
                CREATE INDEX IF NOT EXISTS idx_resultados_rodada ON resultados(rodada_id);
                CREATE INDEX IF NOT EXISTS idx_rodadas_estrategia ON rodadas(estrategia);
            """)
        self.conexao.commit()

    def registrar_rodada(self, configuracao: ConfiguracaoDaRodada, infraestrutura_real: bool = False) -> int:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                """INSERT INTO rodadas
                   (semente, estrategia, perfil_de_carga, horas_simuladas,
                    margem_de_conservadorismo, tempo_limite_de_suspensao_segundos,
                    identificador_do_trace, cenario_de_cold_start, modelo_preditivo,
                    infraestrutura_real)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (
                    configuracao.semente,
                    configuracao.estrategia.value,
                    configuracao.perfil_de_carga.value,
                    configuracao.horas_simuladas,
                    configuracao.margem_de_conservadorismo,
                    configuracao.tempo_limite_de_suspensao_segundos,
                    configuracao.identificador_do_trace,
                    configuracao.cenario_de_cold_start.value,
                    configuracao.modelo_preditivo.value,
                    infraestrutura_real,
                ),
            )
            rodada_id = cursor.fetchone()["id"]
        self.conexao.commit()
        return rodada_id

    def buscar_chaves_existentes(self) -> set[tuple]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                """SELECT semente, estrategia, perfil_de_carga,
                   tempo_limite_de_suspensao_segundos, margem_de_conservadorismo,
                   cenario_de_cold_start, modelo_preditivo
                   FROM rodadas""",
            )
            return {
                (
                    linha["semente"],
                    linha["estrategia"],
                    linha["perfil_de_carga"],
                    linha["tempo_limite_de_suspensao_segundos"],
                    linha["margem_de_conservadorismo"],
                    linha["cenario_de_cold_start"],
                    linha["modelo_preditivo"],
                )
                for linha in cursor.fetchall()
            }

    def registrar_rodadas_em_lote(self, configuracoes: list[ConfiguracaoDaRodada]) -> int:
        if not configuracoes:
            return 0
        valores = [
            (
                configuracao.semente,
                configuracao.estrategia.value,
                configuracao.perfil_de_carga.value,
                configuracao.horas_simuladas,
                configuracao.margem_de_conservadorismo,
                configuracao.tempo_limite_de_suspensao_segundos,
                configuracao.identificador_do_trace,
                configuracao.cenario_de_cold_start.value,
                configuracao.modelo_preditivo.value,
            )
            for configuracao in configuracoes
        ]
        with self.conexao.cursor() as cursor:
            psycopg2.extras.execute_values(
                cursor,
                """INSERT INTO rodadas
                   (semente, estrategia, perfil_de_carga, horas_simuladas,
                    margem_de_conservadorismo, tempo_limite_de_suspensao_segundos,
                    identificador_do_trace, cenario_de_cold_start, modelo_preditivo)
                   VALUES %s""",
                valores,
                page_size=5000,
            )
        self.conexao.commit()
        return len(valores)

    def marcar_como_executando(self, rodada_id: int) -> None:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "UPDATE rodadas SET estado = %s, inicio_da_execucao = %s WHERE id = %s",
                (EstadoDaRodada.EXECUTANDO.value, datetime.now().isoformat(), rodada_id),
            )
        self.conexao.commit()

    def registrar_heartbeat(self, rodada_id: int, progresso: float, mensagem: str = "") -> None:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "INSERT INTO heartbeats (rodada_id, progresso_percentual, mensagem) VALUES (%s, %s, %s)",
                (rodada_id, progresso, mensagem),
            )
        self.conexao.commit()

    def salvar_resultado(self, rodada_id: int, resultado: ResultadoDaRodada) -> None:
        eventos_serializados = json.dumps([
            {
                "instante": evento.instante_segundos,
                "cold_start": evento.houve_cold_start,
                "latencia": evento.latencia_cold_start_segundos,
            }
            for evento in resultado.eventos
        ])
        with self.conexao.cursor() as cursor:
            cursor.execute(
                """INSERT INTO resultados
                   (rodada_id, custo_total, custo_do_banco_ligado, custo_da_espera_por_cold_start,
                    numero_de_cold_starts, numero_de_requisicoes, tempo_total_ativo_segundos,
                    tempo_total_de_espera_segundos, latencia_media_segundos, latencia_maxima_segundos,
                    percentual_de_cold_starts, acuracia_do_preditor,
                    latencia_p50_segundos, latencia_p90_segundos, latencia_p95_segundos, latencia_p99_segundos,
                    numero_de_transicoes_frio_quente, tempo_medio_entre_cold_starts_segundos,
                    tempo_ate_primeiro_cold_start_segundos, maior_sequencia_sem_cold_start,
                    custo_normalizado_por_requisicao, eventos_json)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    rodada_id,
                    resultado.custo_total,
                    resultado.custo_do_banco_ligado,
                    resultado.custo_da_espera_por_cold_start,
                    resultado.numero_de_cold_starts,
                    resultado.numero_de_requisicoes,
                    resultado.tempo_total_ativo_segundos,
                    resultado.tempo_total_de_espera_segundos,
                    resultado.latencia_media_segundos,
                    resultado.latencia_maxima_segundos,
                    resultado.percentual_de_cold_starts,
                    resultado.acuracia_do_preditor,
                    resultado.latencia_p50_segundos,
                    resultado.latencia_p90_segundos,
                    resultado.latencia_p95_segundos,
                    resultado.latencia_p99_segundos,
                    resultado.numero_de_transicoes_frio_quente,
                    resultado.tempo_medio_entre_cold_starts_segundos,
                    resultado.tempo_ate_primeiro_cold_start_segundos,
                    resultado.maior_sequencia_sem_cold_start,
                    resultado.custo_normalizado_por_requisicao,
                    eventos_serializados,
                ),
            )
            cursor.execute(
                "UPDATE rodadas SET estado = %s, fim_da_execucao = %s WHERE id = %s",
                (EstadoDaRodada.CONCLUIDA.value, datetime.now().isoformat(), rodada_id),
            )
        self.conexao.commit()

    def marcar_como_falha(self, rodada_id: int, mensagem_de_erro: str = "") -> None:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "UPDATE rodadas SET estado = %s, fim_da_execucao = %s WHERE id = %s",
                (EstadoDaRodada.FALHA.value, datetime.now().isoformat(), rodada_id),
            )
        self.registrar_heartbeat(rodada_id, -1.0, f"FALHA: {mensagem_de_erro}")
        self.conexao.commit()

    def buscar_rodadas_pendentes(self) -> list[dict]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM rodadas WHERE estado = %s ORDER BY id",
                (EstadoDaRodada.PENDENTE.value,),
            )
            return [dict(linha) for linha in cursor.fetchall()]

    def buscar_rodadas_com_falha(self) -> list[dict]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM rodadas WHERE estado = %s ORDER BY id",
                (EstadoDaRodada.FALHA.value,),
            )
            return [dict(linha) for linha in cursor.fetchall()]

    def recuperar_rodadas_presas(self) -> int:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "UPDATE rodadas SET estado = %s WHERE estado = %s",
                (EstadoDaRodada.PENDENTE.value, EstadoDaRodada.EXECUTANDO.value),
            )
            quantidade = cursor.rowcount
        self.conexao.commit()
        return quantidade

    def buscar_todos_os_resultados(self) -> list[dict]:
        with self.conexao.cursor() as cursor:
            cursor.execute("""
                SELECT rodadas.*, resultados.*
                FROM rodadas
                JOIN resultados ON rodadas.id = resultados.rodada_id
                ORDER BY rodadas.id
            """)
            return [dict(linha) for linha in cursor.fetchall()]

    def contar_por_estado(self) -> dict[str, int]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "SELECT estado, COUNT(*) as quantidade FROM rodadas GROUP BY estado",
            )
            return {linha["estado"]: linha["quantidade"] for linha in cursor.fetchall()}

    def verificar_rodada_ja_existe(self, configuracao: ConfiguracaoDaRodada) -> bool:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                """SELECT COUNT(*) as quantidade FROM rodadas
                   WHERE semente = %s AND estrategia = %s AND perfil_de_carga = %s
                   AND tempo_limite_de_suspensao_segundos = %s AND margem_de_conservadorismo = %s
                   AND cenario_de_cold_start = %s AND modelo_preditivo = %s""",
                (
                    configuracao.semente,
                    configuracao.estrategia.value,
                    configuracao.perfil_de_carga.value,
                    configuracao.tempo_limite_de_suspensao_segundos,
                    configuracao.margem_de_conservadorismo,
                    configuracao.cenario_de_cold_start.value,
                    configuracao.modelo_preditivo.value,
                ),
            )
            return cursor.fetchone()["quantidade"] > 0

    def fechar(self) -> None:
        self.conexao.close()
