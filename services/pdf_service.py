"""
Servicio de extracción de texto desde archivos PDF e indexación incremental en SQLite.
Identifica y reporta documentos escaneados o corruptos cuyo texto no pueda extraerse.
"""

import logging
import fitz  # PyMuPDF
from database.db import get_connection
from errors.handlers import track_500
from helpers.file_helper import file_exists_and_valid
from helpers.text_helper import normalize_text, split_into_chunks

logger = logging.getLogger("unison_actas")


@track_500
def extract_pages_from_pdf(pdf_path: str) -> list[tuple[int, str]]:
    """
    Abre un archivo PDF con PyMuPDF y extrae el texto limpio página por página.

    Parámetros:
        pdf_path (str): Ruta física del archivo PDF.

    Retorna:
        list[tuple[int, str]]: Lista de tuplas (numero_pagina_1_based, texto_extraido).
    """
    pages_content = []
    with fitz.open(pdf_path) as doc:
        for page_index, page in enumerate(doc, start=1):
            raw_text = page.get_text("text") or ""
            if raw_text.strip():
                pages_content.append((page_index, raw_text))
    return pages_content


@track_500
def index_pending_documents(config) -> dict:
    """
    Procesa únicamente los documentos descargados que aún no han sido indexados
    (indexado = 0 y sin_texto = 0), evitando duplicar fragmentos existentes.

    Parámetros:
        config: Clase de configuración activa.

    Retorna:
        dict: Conteo de documentos indexados, fragmentos creados y PDFs sin texto.
    """
    conn = get_connection(config.DB_PATH)
    summary = {
        "documentos_indexados": 0,
        "fragmentos_creados": 0,
        "pdfs_sin_texto": 0,
    }

    try:
        pending_docs = conn.execute(
            """
            SELECT id, url_original, titulo_enlace, ruta_local
            FROM documentos
            WHERE indexado = 0 AND sin_texto = 0
            ORDER BY id ASC
            """
        ).fetchall()

        for doc in pending_docs:
            doc_id = doc["id"]
            pdf_path = doc["ruta_local"]

            if not file_exists_and_valid(pdf_path):
                with conn:
                    conn.execute("UPDATE documentos SET sin_texto = 1 WHERE id = ?", (doc_id,))
                    conn.execute(
                        """
                        INSERT INTO errores_extraccion (documento_id, url_origen, titulo_enlace, motivo)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            doc_id,
                            doc["url_original"],
                            doc["titulo_enlace"],
                            "Archivo PDF ausente o vacío en el almacenamiento local.",
                        ),
                    )
                summary["pdfs_sin_texto"] += 1
                continue

            try:
                pages = extract_pages_from_pdf(pdf_path)
            except Exception as exc:
                logger.warning("PDF ilegible o corrupto [%s]: %s", pdf_path, exc)
                with conn:
                    conn.execute("UPDATE documentos SET sin_texto = 1 WHERE id = ?", (doc_id,))
                    conn.execute(
                        """
                        INSERT INTO errores_extraccion (documento_id, url_origen, titulo_enlace, motivo)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            doc_id,
                            doc["url_original"],
                            doc["titulo_enlace"],
                            f"Error al abrir o decodificar el PDF: {str(exc)}",
                        ),
                    )
                summary["pdfs_sin_texto"] += 1
                continue

            total_chars = sum(len(text.strip()) for _, text in pages)
            if total_chars < config.MIN_EXTRACTABLE_CHARS:
                with conn:
                    conn.execute("UPDATE documentos SET sin_texto = 1 WHERE id = ?", (doc_id,))
                    conn.execute(
                        """
                        INSERT INTO errores_extraccion (documento_id, url_origen, titulo_enlace, motivo)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            doc_id,
                            doc["url_original"],
                            doc["titulo_enlace"],
                            "PDF sin capa de texto extraíble (posible documento escaneado como imagen).",
                        ),
                    )
                summary["pdfs_sin_texto"] += 1
                continue

            records_to_insert = []
            chunk_order = 0
            for page_num, page_text in pages:
                chunks = split_into_chunks(
                    page_text=page_text,
                    target_words=config.CHUNK_TARGET_WORDS,
                    overlap_words=config.CHUNK_OVERLAP_WORDS,
                )
                for chunk_original in chunks:
                    chunk_norm = normalize_text(chunk_original)
                    if not chunk_norm:
                        continue
                    chunk_order += 1
                    records_to_insert.append(
                        (doc_id, page_num, chunk_order, chunk_original, chunk_norm)
                    )

            with conn:
                conn.execute("DELETE FROM fragmentos WHERE documento_id = ?", (doc_id,))
                conn.executemany(
                    """
                    INSERT INTO fragmentos
                        (documento_id, numero_pagina, orden_fragmento, texto_original, texto_normalizado)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    records_to_insert,
                )
                conn.execute("UPDATE documentos SET indexado = 1 WHERE id = ?", (doc_id,))

            summary["documentos_indexados"] += 1
            summary["fragmentos_creados"] += len(records_to_insert)
            if summary["documentos_indexados"] > 0:
                from services.search_service import clear_search_cache
                clear_search_cache()

    finally:
        conn.close()

    return summary
