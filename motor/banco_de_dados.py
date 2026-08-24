"""Persistencia dos resultados experimentais em SQLite."""

import json
import sqlite3
from pathlib import Path
from datetime import datetime

from motor.modelos import (
    Estrategia,
    ResultadoDaRodada,
    EstadoDaRodada,
    PerfilDeCarga,
    ConfiguracaoDaRodada,
)


CAMINHO_PADRAO = Path("resultados.db")


class BancoDeResultados:
    """Gerencia a persistencia de rodadas e resultados em SQLite."""

    def __init__(self, caminho: Path = CAMINHO_PADRAO):
        self.caminho = caminho
        self.conexao = sqlite3.connect(str(caminho))
        self.conexao.row_factory = sqlite3.Row
        self._criar_tabelas()

    def _criar_tabelas(self) -> None:
        self.conexao.executescript("""
            CREATE TABLE IF NOT EXISTS rodadas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                estado TEXT NOT NULL DEFAULT 'pendente',
                semente INTEGER NOT NULL,
                estrategia TEXT NOT NULL,
                perfil_de_carga TEXT NOT NULL,
                horas_simuladas INTEGER NOT NULL,
                margem_de_conservadorismo REAL NOT NULL,
                tempo_limite_de_suspensao_segundos REAL NOT NULL,
                identificador_do_trace TEXT,
                infraestrutura_real BOOLEAN NOT NULL DEFAULT 0,
                inicio_da_execucao TEXT,
                fim_da_execucao TEXT,
                criado_em TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS resultados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rodada_id INTEGER NOT NULL UNIQUE,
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
                eventos_json TEXT,
                FOREIGN KEY (rodada_id) REFERENCES rodadas(id)
            );

            CREATE TABLE IF NOT EXISTS heartbeats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rodada_id INTEGER NOT NULL,
                instante TEXT NOT NULL DEFAULT (datetime('now')),
                progresso_percentual REAL,
                mensagem TEXT,
                FOREIGN KEY (rodada_id) REFERENCES rodadas(id)
            );

            CREATE INDEX IF NOT EXISTS idx_rodadas_estado ON rodadas(estado);
            CREATE INDEX IF NOT EXISTS idx_resultados_rodada ON resultados(rodada_id);
            CREATE INDEX IF NOT EXISTS idx_rodadas_estrategia ON rodadas(estrategia);
        """)
        self.conexao.commit()

    def registrar_rodada(self, configuracao: ConfiguracaoDaRodada, infraestrutura_real: bool = False) -> int:
        cursor = self.conexao.execute(
            """INSERT INTO rodadas
               (semente, estrategia, perfil_de_carga, horas_simuladas,
                margem_de_conservadorismo, tempo_limite_de_suspensao_segundos,
                identificador_do_trace, infraestrutura_real)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                configuracao.semente,
                configuracao.estrategia.value,
                configuracao.perfil_de_carga.value,
                configuracao.horas_simuladas,
                configuracao.margem_de_conservadorismo,
                configuracao.tempo_limite_de_suspensao_segundos,
                configuracao.identificador_do_trace,
                infraestrutura_real,
            ),
        )
        self.conexao.commit()
        return cursor.lastrowid

    def marcar_como_executando(self, rodada_id: int) -> None:
        self.conexao.execute(
            "UPDATE rodadas SET estado = ?, inicio_da_execucao = ? WHERE id = ?",
            (EstadoDaRodada.EXECUTANDO.value, datetime.now().isoformat(), rodada_id),
        )
        self.conexao.commit()

    def registrar_heartbeat(self, rodada_id: int, progresso: float, mensagem: str = "") -> None:
        self.conexao.execute(
            "INSERT INTO heartbeats (rodada_id, progresso_percentual, mensagem) VALUES (?, ?, ?)",
            (rodada_id, progresso, mensagem),
        )
        self.conexao.commit()

