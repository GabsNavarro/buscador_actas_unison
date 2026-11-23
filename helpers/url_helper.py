"""
Helper de validación, normalización y filtrado de alcance para URLs del crawler.
"""

import re
from urllib.parse import urljoin, urlparse, urldefrag
from errors.handlers import track_500

IGNORED_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".css", ".js", ".xml", ".json", ".zip", ".rar", ".mp4",
    ".mp3", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"
)

ACTAS_PATH_KEYWORDS = ("acta", "sesion", "consejo", "acuerdo", "minuta")


@track_500
def is_valid_http_url(url: str) -> bool:
    """
    Verifica que una cadena sea una URL HTTP o HTTPS sintácticamente válida.

    Parámetros:
        url (str): URL a validar.

    Retorna:
        bool: True si posee esquema http/https y un dominio válido.
    """
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and "." in parsed.netloc


@track_500
def normalize_url(base_url: str, href: str) -> str:
    """
    Resuelve enlaces relativos contra la página actual y elimina fragmentos (#seccion).

    Parámetros:
        base_url (str): URL de la página donde se encontró el enlace.
        href (str): Valor del atributo href de la etiqueta <a>.

    Retorna:
        str: URL absoluta limpia o cadena vacía si no es navegable (ej. mailto:, tel:).
    """
    if not href:
        return ""
    cleaned = href.strip()
    if cleaned.startswith(("#", "mailto:", "tel:", "javascript:")):
        return ""
    absolute = urljoin(base_url, cleaned)
    defragged, _ = urldefrag(absolute)
    return defragged.strip()


@track_500
def is_pdf_url(url: str) -> bool:
    """
    Determina si una URL apunta directamente a un archivo PDF.

    Parámetros:
        url (str): URL a evaluar.

    Retorna:
        bool: True si la ruta termina en .pdf (ignorando query strings).
    """
    parsed = urlparse(url.lower())
    return parsed.path.endswith(".pdf")


@track_500
def is_within_crawl_scope(candidate_url: str, seed_url: str) -> bool:
    """
    Evalúa si un enlace intermedio pertenece al alcance permitido del sitio de actas,
    evitando que el crawler salte a redes sociales o secciones ajenas de la universidad.

    Reglas:
        1. Si es un PDF dentro del mismo dominio raíz institucional, se permite.
        2. Si es una página HTML, debe compartir exactamente el mismo host que la URL semilla
           y mantenerse dentro de su ruta base o contener palabras clave de actas.

    Parámetros:
        candidate_url (str): URL candidata encontrada durante el rastreo.
        seed_url (str): URL semilla desde donde inició el rastreo.

    Retorna:
        bool: True si el enlace debe seguirse o descargarse.
    """
    if not is_valid_http_url(candidate_url):
        return False

    cand_parsed = urlparse(candidate_url.lower())
    seed_parsed = urlparse(seed_url.lower())

    if any(cand_parsed.path.endswith(ext) for ext in IGNORED_EXTENSIONS):
        return False

    seed_root_domain = ".".join(seed_parsed.netloc.split(".")[-2:])
    if is_pdf_url(candidate_url):
        return cand_parsed.netloc.endswith(seed_root_domain)

    if cand_parsed.netloc != seed_parsed.netloc:
        return False

    seed_base_path = seed_parsed.path.rstrip("/")
    cand_path = cand_parsed.path.rstrip("/")

    if seed_base_path and cand_path.startswith(seed_base_path):
        return True

    return any(keyword in cand_path for keyword in ACTAS_PATH_KEYWORDS)


@track_500
def clean_anchor_text(raw_text: str, fallback_url: str) -> str:
    """
    Limpia el texto visible del enlace publicado en la web (nombre del acta).
    Si el enlace estaba vacío o solo contenía un ícono, extrae un nombre legible desde la URL.

    Parámetros:
        raw_text (str): Texto extraído de la etiqueta <a>.
        fallback_url (str): URL del PDF como respaldo.

    Retorna:
        str: Título legible del acta.
    """
    collapsed = re.sub(r"\s+", " ", (raw_text or "")).strip()
    if len(collapsed) >= 3:
        return collapsed

    filename = urlparse(fallback_url).path.split("/")[-1]
    clean_name = re.sub(r"[-_]+", " ", filename.replace(".pdf", "").replace(".PDF", "")).strip()
    return clean_name.capitalize() if clean_name else "Acta sin título"
