"""
Servicio de recopilación web (Web Scraping) con navegación acotada,
pausas entre peticiones, manejo resiliente de errores y descarga idempotente.
"""

import time
import logging
from collections import deque
from pathlib import Path
import requests
import urllib3
from bs4 import BeautifulSoup

from database.db import get_connection
from errors.handlers import track_500
from helpers.file_helper import (
    generate_url_hash,
    build_local_pdf_path,
    file_exists_and_valid,
)
from helpers.url_helper import (
    normalize_url,
    is_pdf_url,
    is_within_crawl_scope,
    clean_anchor_text,
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger("unison_actas")


@track_500
def fetch_html_safely(session: requests.Session, url: str, timeout: int) -> str:
    """
    Descarga el contenido HTML de una página manejando errores de red o certificados
    sin detener el resto del proceso de scraping.

    Parámetros:
        session (requests.Session): Sesión HTTP reutilizable.
        url (str): Dirección de la página a consultar.
        timeout (int): Tiempo máximo de espera en segundos.

    Retorna:
        str: Código HTML de la respuesta o cadena vacía si hubo error.
    """
    try:
        response = session.get(url, timeout=timeout, verify=True)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            return ""
        return response.text
    except requests.exceptions.SSLError:
        try:
            response = session.get(url, timeout=timeout, verify=False)
            response.raise_for_status()
            return response.text
        except Exception as inner_exc:
            logger.warning("Fallo SSL/conexión al leer página [%s]: %s", url, inner_exc)
            return ""
    except Exception as exc:
        logger.warning("Enlace HTML inaccesible [%s]: %s", url, exc)
        return ""


@track_500
def download_pdf_safely(
    session: requests.Session,
    pdf_url: str,
    destination: Path,
    timeout: int
) -> int:
    """
    Descarga un archivo PDF en bloques (streaming) hacia su ruta local.
    Verifica que el archivo descargado no esté vacío y sea válido.

    Parámetros:
        session (requests.Session): Sesión HTTP reutilizable.
        pdf_url (str): URL directa al archivo PDF.
        destination (Path): Ruta local destino.
        timeout (int): Tiempo máximo de espera en segundos.

    Retorna:
        int: Tamaño en bytes del archivo descargado (0 si falló la descarga).
    """
    temp_path = destination.with_suffix(".part")
    try:
        try:
            response = session.get(pdf_url, timeout=timeout, stream=True, verify=True)
        except requests.exceptions.SSLError:
            response = session.get(pdf_url, timeout=timeout, stream=True, verify=False)

        response.raise_for_status()

        written_bytes = 0
        with open(temp_path, "wb") as file_handle:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    file_handle.write(chunk)
                    written_bytes += len(chunk)

        if written_bytes == 0:
            if temp_path.exists():
                temp_path.unlink()
            return 0

        temp_path.replace(destination)
        return written_bytes

    except Exception as exc:
        logger.warning("Descarga fallida para PDF [%s]: %s", pdf_url, exc)
        if temp_path.exists():
            temp_path.unlink()
        return 0


@track_500
def crawl_source_for_pdfs(
    session: requests.Session,
    seed_url: str,
    max_depth: int,
    max_pages: int,
    delay_seconds: float,
    timeout: int
) -> list[dict]:
    """
    Recorre mediante búsqueda en anchura (BFS) la fuente inicial y sus páginas
    intermedias permitidas para recolectar enlaces a documentos PDF.

    Parámetros:
        session (requests.Session): Sesión HTTP reutilizable.
        seed_url (str): URL inicial de la fuente.
        max_depth (int): Profundidad máxima de navegación desde la URL semilla.
        max_pages (int): Límite superior de páginas HTML a visitar por fuente.
        delay_seconds (float): Pausa entre solicitudes HTTP para no saturar el servidor.
        timeout (int): Timeout por petición.

    Retorna:
        list[dict]: Lista única de PDFs detectados con {'url', 'titulo_enlace'}.
    """
    visited_pages = set()
    discovered_pdfs = {}
    queue = deque([(seed_url, 0)])

    while queue and len(visited_pages) < max_pages:
        current_url, depth = queue.popleft()

        if current_url in visited_pages:
            continue
        visited_pages.add(current_url)

        if is_pdf_url(current_url):
            discovered_pdfs[current_url] = {
                "url": current_url,
                "titulo_enlace": clean_anchor_text("", current_url),
            }
            continue

        html = fetch_html_safely(session, current_url, timeout)
        if not html:
            continue

        soup = BeautifulSoup(html, "lxml")
        for anchor in soup.find_all("a", href=True):
            resolved_url = normalize_url(current_url, anchor["href"])
            if not resolved_url or not is_within_crawl_scope(resolved_url, seed_url):
                continue

            if is_pdf_url(resolved_url):
                if resolved_url not in discovered_pdfs:
                    discovered_pdfs[resolved_url] = {
                        "url": resolved_url,
                        "titulo_enlace": clean_anchor_text(anchor.get_text(), resolved_url),
                    }
            elif depth + 1 <= max_depth and resolved_url not in visited_pages:
                queue.append((resolved_url, depth + 1))

        if queue and delay_seconds > 0:
            time.sleep(delay_seconds)

    return list(discovered_pdfs.values())


@track_500
def synchronize_all_sources(config) -> dict:
    """
    Orquesta el rastreo y la descarga idempotente de todas las fuentes registradas.
    Verifica tanto el registro en SQLite como la existencia física en disco antes
    de descargar, evitando duplicados y re-descargas innecesarias.

    Parámetros:
        config: Clase de configuración activa (ProductionConfig o TestingConfig).

    Retorna:
        dict: Resumen estadístico de la ejecución (nuevos, omitidos, fallidos).
    """
    conn = get_connection(config.DB_PATH)
    stats = {
        "fuentes_procesadas": 0,
        "pdfs_encontrados": 0,
        "descargados_nuevos": 0,
        "omitidos_existentes": 0,
        "fallidos": 0,
    }

    session = requests.Session()
    session.headers.update({"User-Agent": config.USER_AGENT})

    try:
        sources = conn.execute("SELECT id, url FROM fuentes ORDER BY id ASC").fetchall()

        for source in sources:
            source_id = source["id"]
            seed_url = source["url"]
            stats["fuentes_procesadas"] += 1

            found_items = crawl_source_for_pdfs(
                session=session,
                seed_url=seed_url,
                max_depth=config.MAX_CRAWL_DEPTH,
                max_pages=config.MAX_PAGES_PER_SOURCE,
                delay_seconds=config.REQUEST_DELAY_SECONDS,
                timeout=config.REQUEST_TIMEOUT_SECONDS,
            )
            stats["pdfs_encontrados"] += len(found_items)

            for item in found_items:
                pdf_url = item["url"]
                anchor_title = item["titulo_enlace"]
                url_hash = generate_url_hash(pdf_url)
                local_path = build_local_pdf_path(config.PDF_DIR, url_hash)

                existing_doc = conn.execute(
                    "SELECT id, ruta_local FROM documentos WHERE url_hash = ?",
                    (url_hash,),
                ).fetchone()

                if existing_doc and file_exists_and_valid(existing_doc["ruta_local"]):
                    stats["omitidos_existentes"] += 1
                    continue

                if config.REQUEST_DELAY_SECONDS > 0:
                    time.sleep(config.REQUEST_DELAY_SECONDS * 0.5)

                byte_size = download_pdf_safely(
                    session=session,
                    pdf_url=pdf_url,
                    destination=local_path,
                    timeout=config.REQUEST_TIMEOUT_SECONDS,
                )

                if byte_size <= 0:
                    stats["fallidos"] += 1
                    continue

                with conn:
                    if existing_doc:
                        conn.execute(
                            """
                            UPDATE documentos
                            SET ruta_local = ?, tamano_bytes = ?, indexado = 0,
                                fecha_descarga = datetime('now', 'localtime')
                            WHERE id = ?
                            """,
                            (str(local_path), byte_size, existing_doc["id"]),
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO documentos
                                (fuente_id, url_original, url_hash, titulo_enlace, ruta_local, tamano_bytes)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                source_id,
                                pdf_url,
                                url_hash,
                                anchor_title,
                                str(local_path),
                                byte_size,
                            ),
                        )
                stats["descargados_nuevos"] += 1

            with conn:
                conn.execute(
                    "UPDATE fuentes SET ultima_revision = datetime('now', 'localtime') WHERE id = ?",
                    (source_id,),
                )
    finally:
        session.close()
        conn.close()

    return stats
