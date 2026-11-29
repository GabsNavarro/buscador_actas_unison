import os
import shutil

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "unison-fi-actas-v2-secret-key")
    DATABASE_PATH = os.environ.get(
        "ACTAS_DB_PATH", os.path.join(BASE_DIR, "actas_prod.db")
    )
    PDF_STORAGE_DIR = os.environ.get(
        "ACTAS_PDF_DIR", os.path.join(BASE_DIR, "data", "pdfs")
    )

    # Única fuente institucional oficial del H. Consejo Divisional de Ingeniería (UNISON)
    OFFICIAL_SOURCE_URL = os.environ.get(
        "ACTAS_SOURCE_URL",
        "https://fi-ing.unison.mx/historial-de-acuerdos-de-sesiones-del-h-consejo-divisional-de-ingenieria-2018-2023/",
    )
    OFFICIAL_SOURCE_LABEL = (
        "Historial de Acuerdos del H. Consejo Divisional de Ingeniería (UNISON)"
    )

    # Sincronización automática en segundo plano (cada 30 minutos por defecto)
    AUTO_SYNC_ON_STARTUP = os.environ.get("ACTAS_AUTO_SYNC_STARTUP", "1") == "1"
    AUTO_SYNC_INTERVAL_SECONDS = int(
        os.environ.get("ACTAS_AUTO_SYNC_SECONDS", "1800")
    )

    MAX_QUERY_LENGTH = 600
    MIN_QUERY_LENGTH = 2
    DEFAULT_PAGE_SIZE = 15
    MAX_PAGE_SIZE = 50
    FUZZY_THRESHOLD = 0
    MAX_BITMASK_DIFF = 3

    TESSERACT_CMD = (
        os.environ.get("TESSERACT_CMD")
        or shutil.which("tesseract")
        or (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            if os.name == "nt"
            else "/usr/bin/tesseract"
        )
    )
    OCR_LANG = os.environ.get("OCR_LANG", "spa+eng")
    OCR_DPI = int(os.environ.get("OCR_DPI", "200"))
    MIN_NATIVE_CHARS_PER_PAGE = int(os.environ.get("MIN_NATIVE_CHARS_PER_PAGE", "40"))

    REQUEST_TIMEOUT = 25
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "BuscadorActasUNISON/2.4 (+https://fi-ing.unison.mx/)"
    )
