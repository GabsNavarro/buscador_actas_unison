"""
Gestión de conexión y esquema relacional en SQLite.
Usa modo WAL (Write-Ahead Logging) para lecturas concurrentes rápidas y seguras.
"""

import sqlite3
from pathlib import Path
from errors.handlers import track_500


@track_500
def get_connection(db_path: Path) -> sqlite3.Connection:
    """
    Abre una conexión SQLite con soporte de claves foráneas y acceso por nombre de columna.

    Parámetros:
        db_path (Path): Ruta física al archivo .db.

    Retorna:
        sqlite3.Connection: Conexión lista para ejecutar consultas.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@track_500
def init_database(db_path: Path) -> None:
    """
    Crea las tablas persistentes del sistema si aún no existen:
    - fuentes: URLs semilla registradas por el usuario o sistema.
    - documentos: Registro de PDFs descargados con hash único, URL original y texto del enlace.
    - fragmentos: Segmentos de texto original y normalizado vinculados a cada documento.
    - errores_extraccion: Bitácora persistente de PDFs ilegibles o sin capa de texto.

    Parámetros:
        db_path (Path): Ruta física al archivo .db.
    """
    conn = get_connection(db_path)
    try:
        with conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS fuentes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    etiqueta TEXT NOT NULL,
                    es_inicial INTEGER NOT NULL DEFAULT 0,
                    fecha_registro TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    ultima_revision TEXT
                );

                CREATE TABLE IF NOT EXISTS documentos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fuente_id INTEGER NOT NULL,
                    url_original TEXT NOT NULL UNIQUE,
                    url_hash TEXT NOT NULL UNIQUE,
                    titulo_enlace TEXT NOT NULL,
                    ruta_local TEXT NOT NULL,
                    tamano_bytes INTEGER NOT NULL DEFAULT 0,
                    indexado INTEGER NOT NULL DEFAULT 0,
                    sin_texto INTEGER NOT NULL DEFAULT 0,
                    fecha_descarga TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    FOREIGN KEY (fuente_id) REFERENCES fuentes(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS fragmentos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    documento_id INTEGER NOT NULL,
                    numero_pagina INTEGER NOT NULL DEFAULT 1,
                    orden_fragmento INTEGER NOT NULL DEFAULT 0,
                    texto_original TEXT NOT NULL,
                    texto_normalizado TEXT NOT NULL,
                    FOREIGN KEY (documento_id) REFERENCES documentos(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS errores_extraccion (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    documento_id INTEGER,
                    url_origen TEXT NOT NULL,
                    titulo_enlace TEXT NOT NULL,
                    motivo TEXT NOT NULL,
                    fecha_registro TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    FOREIGN KEY (documento_id) REFERENCES documentos(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_documentos_hash ON documentos(url_hash);
                CREATE INDEX IF NOT EXISTS idx_fragmentos_doc ON fragmentos(documento_id);
                """
            )
    finally:
        conn.close()
