"""
Servicio de gestión persistente de URLs semilla.
Garantiza que la fuente inicial de la Facultad Interdisciplinaria de Ingeniería
exista desde el primer arranque y permite registrar nuevas URLs sin tocar código.
"""

from pathlib import Path
from database.db import get_connection
from errors.exceptions import AppSystemError
from errors.handlers import track_500
from helpers.url_helper import is_valid_http_url


@track_500
def ensure_initial_source(db_path: Path, initial_url: str, initial_label: str) -> None:
    """
    Inserta la URL oficial de actas de la Facultad Interdisciplinaria de Ingeniería
    si aún no se encuentra registrada en la base de datos.

    Parámetros:
        db_path (Path): Ruta a la base de datos SQLite.
        initial_url (str): URL inicial exigida por el proyecto.
        initial_label (str): Nombre descriptivo de la fuente.
    """
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO fuentes (url, etiqueta, es_inicial)
                VALUES (?, ?, 1)
                """,
                (initial_url.strip(), initial_label.strip()),
            )
    finally:
        conn.close()


@track_500
def add_new_source(db_path: Path, url: str, etiqueta: str = "") -> dict:
    """
    Valida y persiste una nueva URL para escaneo futuro.

    Parámetros:
        db_path (Path): Ruta a la base de datos SQLite.
        url (str): Nueva dirección HTTP/HTTPS a incorporar.
        etiqueta (str, opcional): Etiqueta descriptiva de la fuente.

    Retorna:
        dict: Registro recién creado de la fuente.

    Lanza:
        AppSystemError: Si la URL es inválida o ya existe en la base de datos.
    """
    clean_url = (url or "").strip()
    if not clean_url:
        raise AppSystemError("INPUT_EMPTY_URL", failed_function="services.source_service.add_new_source")

    if not is_valid_http_url(clean_url):
        raise AppSystemError("INPUT_INVALID_URL", failed_function="services.source_service.add_new_source")

    final_label = (etiqueta or "").strip() or f"Fuente externa ({clean_url[:45]})"

    conn = get_connection(db_path)
    try:
        existing = conn.execute("SELECT id FROM fuentes WHERE url = ?", (clean_url,)).fetchone()
        if existing:
            raise AppSystemError("INPUT_DUPLICATE_URL", failed_function="services.source_service.add_new_source")

        with conn:
            cursor = conn.execute(
                "INSERT INTO fuentes (url, etiqueta, es_inicial) VALUES (?, ?, 0)",
                (clean_url, final_label),
            )
            return {
                "id": cursor.lastrowid,
                "url": clean_url,
                "etiqueta": final_label,
                "es_inicial": 0,
            }
    finally:
        conn.close()


@track_500
def list_all_sources(db_path: Path) -> list[dict]:
    """
    Recupera todas las fuentes registradas junto con el conteo de documentos asociados.

    Parámetros:
        db_path (Path): Ruta a la base de datos SQLite.

    Retorna:
        list[dict]: Lista de fuentes ordenadas con la fuente inicial primero.
    """
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                f.id,
                f.url,
                f.etiqueta,
                f.es_inicial,
                f.fecha_registro,
                f.ultima_revision,
                COUNT(d.id) AS total_documentos
            FROM fuentes f
            LEFT JOIN documentos d ON d.fuente_id = f.id
            GROUP BY f.id
            ORDER BY f.es_inicial DESC, f.id ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
