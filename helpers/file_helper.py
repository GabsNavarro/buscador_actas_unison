"""
Helper de operaciones sobre sistema de archivos e identificación única de PDFs.
"""

import hashlib
from pathlib import Path
from errors.handlers import track_500


@track_500
def generate_url_hash(url: str) -> str:
    """
    Genera un hash SHA-256 determinista a partir de la URL canónica de un PDF.
    Evita que dos actas con el mismo nombre de archivo (ej. 'acta_1.pdf' en años
    distintos) se sobrescriban en la carpeta local.

    Parámetros:
        url (str): Dirección URL original del documento PDF.

    Retorna:
        str: Cadena hexadecimal de 64 caracteres.
    """
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()


@track_500
def build_local_pdf_path(pdf_dir: Path, url_hash: str) -> Path:
    """
    Construye la ruta física de almacenamiento para un documento PDF.

    Parámetros:
        pdf_dir (Path): Directorio raíz de almacenamiento de PDFs.
        url_hash (str): Hash SHA-256 único del documento.

    Retorna:
        Path: Ruta completa del archivo local (ej. storage/prod/pdfs/<hash>.pdf).
    """
    pdf_dir.mkdir(parents=True, exist_ok=True)
    return pdf_dir / f"{url_hash}.pdf"


@track_500
def file_exists_and_valid(file_path: str) -> bool:
    """
    Verifica si un archivo existe físicamente en disco y no está vacío (0 bytes).

    Parámetros:
        file_path (str): Ruta al archivo local.

    Retorna:
        bool: True si el archivo existe y tiene contenido; False en caso contrario.
    """
    if not file_path:
        return False
    path_obj = Path(file_path)
    return path_obj.is_file() and path_obj.stat().st_size > 0
