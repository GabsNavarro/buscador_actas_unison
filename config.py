"""
Módulo de configuración centralizada por entorno.
Permite aislar completamente el entorno productivo (main) del entorno de pruebas (dev).
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class BaseConfig:
    """Configuración base compartida entre entornos."""

    SECRET_KEY = os.getenv("SECRET_KEY", "unison-actas-secret-key-2026")
    INITIAL_SEED_URL = "https://fi-ing.unison.mx/actas/"
    INITIAL_SEED_LABEL = "Actas - Facultad Interdisciplinaria de Ingeniería (UNISON)"
    SEND_FILE_MAX_AGE_DEFAULT = 0
    # Parámetros del crawler
    MAX_CRAWL_DEPTH = 3
    MAX_PAGES_PER_SOURCE = 80
    REQUEST_DELAY_SECONDS = 0.8
    REQUEST_TIMEOUT_SECONDS = 15
    USER_AGENT = (
        "Mozilla/5.0 (compatible; UnisonActasIndexer/1.0; "
        "+https://fi-ing.unison.mx/actas/)"
    )

    # Parámetros de segmentación e indexación
    CHUNK_TARGET_WORDS = 55
    CHUNK_OVERLAP_WORDS = 10
    MIN_EXTRACTABLE_CHARS = 30

    # Parámetros de similitud Levenshtein
    SIMILARITY_THRESHOLD = 0.65
    MAX_SEARCH_RESULTS = 30
    MAX_QUERY_LENGTH = 150


class ProductionConfig(BaseConfig):
    """Configuración para la rama main (sistema productivo y presentación)."""

    ENV_NAME = "production"
    DEBUG = False
    PORT = int(os.getenv("PORT", 5000))
    SEND_FILE_MAX_AGE_DEFAULT = 86400  # 24 horas en navegador
    STORAGE_DIR = BASE_DIR / "storage" / "prod"
    PDF_DIR = STORAGE_DIR / "pdfs"
    DB_PATH = STORAGE_DIR / "actas_prod.db"
    LOG_PATH = STORAGE_DIR / "prod_errors.log"


class TestingConfig(BaseConfig):
    """Configuración para la rama dev (laboratorio de pruebas y nuevos componentes)."""

    ENV_NAME = "testing"
    DEBUG = True
    PORT = int(os.getenv("PORT", 5001))
    SEND_FILE_MAX_AGE_DEFAULT = 0
    STORAGE_DIR = BASE_DIR / "storage" / "test"
    PDF_DIR = STORAGE_DIR / "pdfs"
    DB_PATH = STORAGE_DIR / "actas_test.db"
    LOG_PATH = STORAGE_DIR / "test_errors.log"


CONFIG_BY_ENV = {
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def get_config():
    """
    Obtiene la clase de configuración activa según la variable de entorno APP_ENV.
    Por defecto arranca en 'production' si no se especifica otra cosa.
    """
    env = os.getenv("APP_ENV", "production").strip().lower()
    return CONFIG_BY_ENV.get(env, ProductionConfig)

class ProductionConfig(BaseConfig):
    # ...
    SEND_FILE_MAX_AGE_DEFAULT = 86400  # 24 horas en navegador para static/

class TestingConfig(BaseConfig):
    # ...
    SEND_FILE_MAX_AGE_DEFAULT = 0      # Sin caché en pruebas para ver cambios de SCSS al instante