"""Persistencia dos resultados experimentais em PostgreSQL."""

import json
import os
import psycopg2
import psycopg2.extras
from datetime import datetime, timedelta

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
        self.conexao = self._conectar(host, porta, banco, usuario)
        self._criar_tabelas()

    def _conectar(self, host: str, porta: int, banco: str, usuario: str):
        return psycopg2.connect(
            host=host,
            port=porta,
            dbname=banco,
            user=usuario,
            password=os.environ.get("TCC_PG_SENHA", ""),
            cursor_factory=psycopg2.extras.RealDictCursor,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=5,
        )

    def _reconectar(self) -> None:
        p = self.parametros_de_conexao
        try:
            self.conexao.close()
        except Exception:
            pass
        self.conexao = self._conectar(p["host"], p["porta"], p["banco"], p["usuario"])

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
                    acuracia_da_decisao_preditiva REAL,
                    recall_de_desligamento REAL,
                    numero_de_desligamentos_antecipados INTEGER NOT NULL DEFAULT 0,
                    latencia_p50_segundos REAL NOT NULL DEFAULT 0.0,
                    latencia_p90_segundos REAL NOT NULL DEFAULT 0.0,
                    latencia_p95_segundos REAL NOT NULL DEFAULT 0.0,
                    latencia_p99_segundos REAL NOT NULL DEFAULT 0.0,
                    numero_de_transicoes_frio_quente INTEGER NOT NULL DEFAULT 0,
                    tempo_medio_entre_cold_starts_segundos REAL NOT NULL DEFAULT 0.0,
                    tempo_ate_primeiro_cold_start_segundos REAL NOT NULL DEFAULT 0.0,
                    maior_sequencia_sem_cold_start INTEGER NOT NULL DEFAULT 0,
                    custo_normalizado_por_requisicao REAL NOT NULL DEFAULT 0.0,
                    eventos_json TEXT,
                    importancia_das_features TEXT
                );

                ALTER TABLE resultados ADD COLUMN IF NOT EXISTS recall_de_desligamento REAL;
                ALTER TABLE resultados ADD COLUMN IF NOT EXISTS numero_de_desligamentos_antecipados INTEGER NOT NULL DEFAULT 0;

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
        try:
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
        except Exception:
            self.conexao.rollback()
            raise

    def buscar_chaves_existentes(self) -> set[tuple]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                """SELECT semente, estrategia, perfil_de_carga,
                   tempo_limite_de_suspensao_segundos, margem_de_conservadorismo,
                   cenario_de_cold_start, modelo_preditivo, identificador_do_trace
                   FROM rodadas""",
            )
            # identificador_do_trace entra na chave desde a generalizacao
            # multi-usuario (auditoria de 08/11): sem ele, rodadas de
            # usuarios DIFERENTES do trace real com o mesmo S/tau/cenario/
            # modelo colidiam na mesma chave e so a primeira era registrada
            # -- nunca dava problema antes porque so existia 1 usuario.
            chaves = {
                (
                    linha["semente"],
                    linha["estrategia"],
                    linha["perfil_de_carga"],
                    linha["tempo_limite_de_suspensao_segundos"],
                    linha["margem_de_conservadorismo"],
                    linha["cenario_de_cold_start"],
                    linha["modelo_preditivo"],
                    linha["identificador_do_trace"],
                )
                for linha in cursor.fetchall()
            }
        # SELECT tambem abre transacao no psycopg2 (autocommit=False); sem
        # commit aqui, a conexao fica "idle in transaction" segurando lock
        # ate ser fechada, travando quem precisar de um lock exclusivo
        # (ex: TRUNCATE nos testes) enquanto essa conexao ficar aberta.
        self.conexao.commit()
        return chaves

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
        try:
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
        except Exception:
            self.conexao.rollback()
            raise

    def marcar_como_executando(self, rodada_id: int) -> None:
        try:
            with self.conexao.cursor() as cursor:
                cursor.execute(
                    "UPDATE rodadas SET estado = %s, inicio_da_execucao = %s WHERE id = %s",
                    (EstadoDaRodada.EXECUTANDO.value, datetime.now().isoformat(), rodada_id),
                )
            self.conexao.commit()
        except Exception:
            self.conexao.rollback()
            raise

    def registrar_heartbeat(self, rodada_id: int, progresso: float, mensagem: str = "") -> None:
        try:
            with self.conexao.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO heartbeats (rodada_id, progresso_percentual, mensagem) VALUES (%s, %s, %s)",
                    (rodada_id, progresso, mensagem),
                )
            self.conexao.commit()
        except Exception:
            self.conexao.rollback()
            raise

    def salvar_resultado(self, rodada_id: int, resultado: ResultadoDaRodada, eventos_json: str) -> None:
        try:
            with self.conexao.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO resultados
                       (rodada_id, custo_total, custo_do_banco_ligado, custo_da_espera_por_cold_start,
                        numero_de_cold_starts, numero_de_requisicoes, tempo_total_ativo_segundos,
                        tempo_total_de_espera_segundos, latencia_media_segundos, latencia_maxima_segundos,
                        percentual_de_cold_starts, acuracia_da_decisao_preditiva,
                        recall_de_desligamento, numero_de_desligamentos_antecipados,
                        latencia_p50_segundos, latencia_p90_segundos, latencia_p95_segundos, latencia_p99_segundos,
                        numero_de_transicoes_frio_quente, tempo_medio_entre_cold_starts_segundos,
                        tempo_ate_primeiro_cold_start_segundos, maior_sequencia_sem_cold_start,
                        custo_normalizado_por_requisicao, eventos_json, importancia_das_features)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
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
                        resultado.acuracia_da_decisao_preditiva,
                        resultado.recall_de_desligamento,
                        resultado.numero_de_desligamentos_antecipados,
                        resultado.latencia_p50_segundos,
                        resultado.latencia_p90_segundos,
                        resultado.latencia_p95_segundos,
                        resultado.latencia_p99_segundos,
                        resultado.numero_de_transicoes_frio_quente,
                        resultado.tempo_medio_entre_cold_starts_segundos,
                        resultado.tempo_ate_primeiro_cold_start_segundos,
                        resultado.maior_sequencia_sem_cold_start,
                        resultado.custo_normalizado_por_requisicao,
                        eventos_json,
                        json.dumps(resultado.importancia_das_features) if resultado.importancia_das_features else None,
                    ),
                )
                cursor.execute(
                    "UPDATE rodadas SET estado = %s, fim_da_execucao = %s WHERE id = %s",
                    (EstadoDaRodada.CONCLUIDA.value, datetime.now().isoformat(), rodada_id),
                )
            self.conexao.commit()
        except Exception:
            self.conexao.rollback()
            raise

    def salvar_resultados_em_lote(self, triplas: list[tuple[int, ResultadoDaRodada, str, str]]) -> None:
        """Grava varios resultados em uma unica transacao (execute_values + 1 commit).

        `eventos_json` ja vem serializado pelo chamador (worker do multiprocessing),
        para que a serializacao aconteça em paralelo em vez de presa ao processo principal.

        O 4o elemento de cada tupla e o `inicio_da_execucao` capturado pelo
        proprio worker (ver _executar_rodada_isolada): antes esse caminho em
        lote nunca gravava inicio_da_execucao (so o caminho sequencial via
        marcar_como_executando fazia isso), deixando a coluna sempre NULL em
        producao -- achado real da auditoria de 08/11.
        """
        if not triplas:
            return
        agora = datetime.now().isoformat()
        valores = [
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
                resultado.acuracia_da_decisao_preditiva,
                resultado.recall_de_desligamento,
                resultado.numero_de_desligamentos_antecipados,
                resultado.latencia_p50_segundos,
                resultado.latencia_p90_segundos,
                resultado.latencia_p95_segundos,
                resultado.latencia_p99_segundos,
                resultado.numero_de_transicoes_frio_quente,
                resultado.tempo_medio_entre_cold_starts_segundos,
                resultado.tempo_ate_primeiro_cold_start_segundos,
                resultado.maior_sequencia_sem_cold_start,
                resultado.custo_normalizado_por_requisicao,
                eventos_json,
                json.dumps(resultado.importancia_das_features) if resultado.importancia_das_features else None,
            )
            for rodada_id, resultado, eventos_json, _inicio in triplas
        ]
        atualizacoes_de_rodada = [
            (rodada_id, inicio, EstadoDaRodada.CONCLUIDA.value, agora)
            for rodada_id, _, _, inicio in triplas
        ]
        def _executar() -> None:
            with self.conexao.cursor() as cursor:
                psycopg2.extras.execute_values(
                    cursor,
                    """INSERT INTO resultados
                       (rodada_id, custo_total, custo_do_banco_ligado, custo_da_espera_por_cold_start,
                        numero_de_cold_starts, numero_de_requisicoes, tempo_total_ativo_segundos,
                        tempo_total_de_espera_segundos, latencia_media_segundos, latencia_maxima_segundos,
                        percentual_de_cold_starts, acuracia_da_decisao_preditiva,
                        recall_de_desligamento, numero_de_desligamentos_antecipados,
                        latencia_p50_segundos, latencia_p90_segundos, latencia_p95_segundos, latencia_p99_segundos,
                        numero_de_transicoes_frio_quente, tempo_medio_entre_cold_starts_segundos,
                        tempo_ate_primeiro_cold_start_segundos, maior_sequencia_sem_cold_start,
                        custo_normalizado_por_requisicao, eventos_json, importancia_das_features)
                       VALUES %s""",
                    valores,
                    page_size=1000,
                )
                psycopg2.extras.execute_values(
                    cursor,
                    """UPDATE rodadas SET estado = dados.estado,
                        inicio_da_execucao = dados.inicio, fim_da_execucao = dados.fim
                        FROM (VALUES %s) AS dados (id, inicio, estado, fim)
                        WHERE rodadas.id = dados.id""",
                    atualizacoes_de_rodada,
                    page_size=1000,
                )
            self.conexao.commit()

        try:
            _executar()
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            # Reconecta e tenta uma segunda vez; se falhar de novo, propaga.
            self._reconectar()
            _executar()

    def marcar_como_falha(self, rodada_id: int, mensagem_de_erro: str = "") -> None:
        try:
            with self.conexao.cursor() as cursor:
                cursor.execute(
                    "UPDATE rodadas SET estado = %s, fim_da_execucao = %s WHERE id = %s",
                    (EstadoDaRodada.FALHA.value, datetime.now().isoformat(), rodada_id),
                )
                cursor.execute(
                    "INSERT INTO heartbeats (rodada_id, progresso_percentual, mensagem) VALUES (%s, %s, %s)",
                    (rodada_id, -1.0, f"FALHA: {mensagem_de_erro}"),
                )
            self.conexao.commit()
        except Exception:
            self.conexao.rollback()
            raise

    def marcar_varias_como_falha(self, pares: list[tuple[int, str]]) -> None:
        """Marca varias rodadas como falha em uma unica transacao."""
        if not pares:
            return
        agora = datetime.now().isoformat()
        try:
            with self.conexao.cursor() as cursor:
                ids = [rodada_id for rodada_id, _ in pares]
                cursor.execute(
                    "UPDATE rodadas SET estado = %s, fim_da_execucao = %s WHERE id = ANY(%s)",
                    (EstadoDaRodada.FALHA.value, agora, ids),
                )
                psycopg2.extras.execute_values(
                    cursor,
                    "INSERT INTO heartbeats (rodada_id, progresso_percentual, mensagem) VALUES %s",
                    [
                        (rodada_id, -1.0, f"FALHA: {mensagem_de_erro}")
                        for rodada_id, mensagem_de_erro in pares
                    ],
                )
            self.conexao.commit()
        except Exception:
            self.conexao.rollback()
            raise

    def buscar_rodadas_pendentes(self) -> list[dict]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM rodadas WHERE estado = %s ORDER BY id",
                (EstadoDaRodada.PENDENTE.value,),
            )
            resultado = [dict(linha) for linha in cursor.fetchall()]
        self.conexao.commit()
        return resultado

    def buscar_rodadas_com_falha(self) -> list[dict]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM rodadas WHERE estado = %s ORDER BY id",
                (EstadoDaRodada.FALHA.value,),
            )
            resultado = [dict(linha) for linha in cursor.fetchall()]
        self.conexao.commit()
        return resultado

    def recuperar_rodadas_presas(self, idade_minima_minutos: float = 30.0) -> int:
        """Volta para PENDENTE so as rodadas em EXECUTANDO ha mais tempo que o limite.

        Sem esse limite, duas execucoes concorrentes (ex: reinicio acidental
        enquanto a anterior ainda esta viva) roubam rodadas uma da outra.
        """
        limite = (datetime.now() - timedelta(minutes=idade_minima_minutos)).isoformat()
        try:
            with self.conexao.cursor() as cursor:
                cursor.execute(
                    """UPDATE rodadas SET estado = %s
                       WHERE estado = %s AND (inicio_da_execucao IS NULL OR inicio_da_execucao < %s)""",
                    (EstadoDaRodada.PENDENTE.value, EstadoDaRodada.EXECUTANDO.value, limite),
                )
                quantidade = cursor.rowcount
            self.conexao.commit()
            return quantidade
        except Exception:
            self.conexao.rollback()
            raise

    def buscar_todos_os_resultados(self) -> list[dict]:
        with self.conexao.cursor() as cursor:
            cursor.execute("""
                SELECT rodadas.*, resultados.*
                FROM rodadas
                JOIN resultados ON rodadas.id = resultados.rodada_id
                ORDER BY rodadas.id
            """)
            resultado = [dict(linha) for linha in cursor.fetchall()]
        self.conexao.commit()
        return resultado

    def contar_por_estado(self) -> dict[str, int]:
        with self.conexao.cursor() as cursor:
            cursor.execute(
                "SELECT estado, COUNT(*) as quantidade FROM rodadas GROUP BY estado",
            )
            resultado = {linha["estado"]: linha["quantidade"] for linha in cursor.fetchall()}
        self.conexao.commit()
        return resultado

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
            resultado = cursor.fetchone()["quantidade"] > 0
        self.conexao.commit()
        return resultado

    def fechar(self) -> None:
        self.conexao.close()
