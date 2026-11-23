"""
Motor de búsqueda difusa sobre el índice persistente en SQLite utilizando
similitud de Levenshtein (python-Levenshtein).
No ejecuta scraping ni lee PDFs en tiempo de consulta.
"""

from database.db import get_connection
from errors.handlers import track_500
from helpers.text_helper import (
    normalize_text,
    compute_fragment_similarity,
    build_highlighted_snippet,
)
import functools
from database.db import get_connection
from errors.handlers import track_500
from helpers.text_helper import (
    normalize_text,
    compute_fragment_similarity,
    build_highlighted_snippet,
)


@functools.lru_cache(maxsize=128)
def _cached_levenshtein_search(
    db_path_str: str,
    query_norm: str,
    threshold: float,
    max_results: int,
) -> tuple[dict, ...]:
    """
    Ejecuta y almacena en memoria (LRU) los resultados de similitud Levenshtein
    para una consulta normalizada sobre una base de datos específica.
    """
    conn = get_connection(db_path_str)
    try:
        rows = conn.execute(
            """
            SELECT
                f.id AS fragmento_id,
                f.numero_pagina,
                f.texto_original,
                f.texto_normalizado,
                d.id AS documento_id,
                d.titulo_enlace,
                d.url_original
            FROM fragmentos f
            INNER JOIN documentos d ON d.id = f.documento_id
            WHERE d.indexado = 1
            """
        ).fetchall()
    finally:
        conn.close()

    matches = []
    for row in rows:
        frag_score, start_w, end_w = compute_fragment_similarity(
            query_norm=query_norm,
            fragment_norm=row["texto_normalizado"],
        )
        title_score, _, _ = compute_fragment_similarity(
            query_norm=query_norm,
            fragment_norm=normalize_text(row["titulo_enlace"]),
        )
        final_score = max(frag_score, round(title_score * 0.95, 4))

        if final_score < threshold:
            continue

        matches.append(
            {
                "fragmento_id": row["fragmento_id"],
                "documento_id": row["documento_id"],
                "titulo_enlace": row["titulo_enlace"],
                "url_original": row["url_original"],
                "numero_pagina": row["numero_pagina"],
                "similitud": final_score,
                "porcentaje": round(final_score * 100, 1),
                "snippet_html": build_highlighted_snippet(
                    original_text=row["texto_original"],
                    match_start_word=start_w,
                    match_end_word=end_w,
                ),
            }
        )

    matches.sort(key=lambda item: (-item["similitud"], item["documento_id"], item["numero_pagina"]))
    return tuple(matches[:max_results])


@track_500
def search_indexed_actas(config, raw_query: str) -> list[dict]:
    """
    Punto de entrada público de búsqueda con soporte de caché y trazabilidad 500.
    """
    query_norm = normalize_text(raw_query)
    if not query_norm:
        return []

    cached_results = _cached_levenshtein_search(
        db_path_str=str(config.DB_PATH),
        query_norm=query_norm,
        threshold=config.SIMILARITY_THRESHOLD,
        max_results=config.MAX_SEARCH_RESULTS,
    )
    return list(cached_results)


@track_500
def clear_search_cache() -> None:
    """
    Limpia la caché de búsquedas en memoria. Debe invocarse tras indexar
    nuevos documentos para evitar resultados desactualizados.
    """
    _cached_levenshtein_search.cache_clear()

@track_500
def search_indexed_actas(config, raw_query: str) -> list[dict]:
    """
    Busca coincidencias exactas y aproximadas en los fragmentos indexados.

    Proceso de cálculo y filtrado:
        1. Normaliza la consulta del usuario (minúsculas, sin tildes ni puntuación).
        2. Evalúa cada fragmento indexado con ventana deslizante + Levenshtein.ratio().
        3. También compara contra el título del acta para priorizar coincidencias en encabezado.
        4. Descarta cualquier resultado inferior a config.SIMILARITY_THRESHOLD.
        5. Ordena de mayor a menor puntuación de similitud.

    Parámetros:
        config: Clase de configuración activa.
        raw_query (str): Texto de búsqueda ingresado por el usuario.

    Retorna:
        list[dict]: Lista ordenada de coincidencias con metadatos, porcentaje y snippet HTML.
    """
    query_norm = normalize_text(raw_query)
    if not query_norm:
        return []

    conn = get_connection(config.DB_PATH)
    try:
        rows = conn.execute(
            """
            SELECT
                f.id AS fragmento_id,
                f.numero_pagina,
                f.texto_original,
                f.texto_normalizado,
                d.id AS documento_id,
                d.titulo_enlace,
                d.url_original
            FROM fragmentos f
            INNER JOIN documentos d ON d.id = f.documento_id
            WHERE d.indexado = 1
            """
        ).fetchall()
    finally:
        conn.close()

    matches = []
    threshold = config.SIMILARITY_THRESHOLD

    for row in rows:
        frag_score, start_w, end_w = compute_fragment_similarity(
            query_norm=query_norm,
            fragment_norm=row["texto_normalizado"],
        )

        title_norm = normalize_text(row["titulo_enlace"])
        title_score, _, _ = compute_fragment_similarity(
            query_norm=query_norm,
            fragment_norm=title_norm,
        )

        final_score = max(frag_score, round(title_score * 0.95, 4))

        if final_score < threshold:
            continue

        snippet_html = build_highlighted_snippet(
            original_text=row["texto_original"],
            match_start_word=start_w,
            match_end_word=end_w,
        )

        matches.append(
            {
                "fragmento_id": row["fragmento_id"],
                "documento_id": row["documento_id"],
                "titulo_enlace": row["titulo_enlace"],
                "url_original": row["url_original"],
                "numero_pagina": row["numero_pagina"],
                "similitud": final_score,
                "porcentaje": round(final_score * 100, 1),
                "snippet_html": snippet_html,
            }
        )

    matches.sort(key=lambda item: (-item["similitud"], item["documento_id"], item["numero_pagina"]))
    return matches[: config.MAX_SEARCH_RESULTS]


@track_500
def get_system_overview(config) -> dict:
    """
    Obtiene métricas globales del índice persistente y la bitácora de PDFs sin texto.

    Parámetros:
        config: Clase de configuración activa.

    Retorna:
        dict: Totales de fuentes, documentos, fragmentos y lista de errores de extracción.
    """
    conn = get_connection(config.DB_PATH)
    try:
        total_fuentes = conn.execute("SELECT COUNT(*) FROM fuentes").fetchone()[0]
        total_docs = conn.execute("SELECT COUNT(*) FROM documentos").fetchone()[0]
        docs_indexados = conn.execute("SELECT COUNT(*) FROM documentos WHERE indexado = 1").fetchone()[0]
        docs_sin_texto = conn.execute("SELECT COUNT(*) FROM documentos WHERE sin_texto = 1").fetchone()[0]
        total_fragmentos = conn.execute("SELECT COUNT(*) FROM fragmentos").fetchone()[0]

        extraction_errors = conn.execute(
            """
            SELECT url_origen, titulo_enlace, motivo, fecha_registro
            FROM errores_extraccion
            ORDER BY id DESC
            LIMIT 50
            """
        ).fetchall()

        indexed_docs = conn.execute(
            """
            SELECT d.id, d.titulo_enlace, d.url_original, d.tamano_bytes,
                   d.indexado, d.sin_texto, d.fecha_descarga,
                   COUNT(f.id) AS total_fragmentos
            FROM documentos d
            LEFT JOIN fragmentos f ON f.documento_id = d.id
            GROUP BY d.id
            ORDER BY d.id DESC
            """
        ).fetchall()

        return {
            "total_fuentes": total_fuentes,
            "total_documentos": total_docs,
            "documentos_indexados": docs_indexados,
            "documentos_sin_texto": docs_sin_texto,
            "total_fragmentos": total_fragmentos,
            "errores_extraccion": [dict(r) for r in extraction_errors],
            "documentos": [dict(r) for r in indexed_docs],
        }
    finally:
        conn.close()
