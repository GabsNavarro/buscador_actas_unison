"""
Punto de entrada principal de la aplicación web Flask.
Inicializa la base de datos, registra la fuente oficial de la FI-UNISON,
conecta los Blueprints y configura el registro de logs por entorno.
"""

import logging
from flask import Flask
from config import get_config
from database.db import init_database
from services.source_service import ensure_initial_source
from controllers.search_controller import search_bp
from controllers.pipeline_controller import pipeline_bp
from errors.handlers import register_error_handlers


def configure_logging(log_path) -> None:
    """
    Configura el sistema de bitácora en archivo y consola para registrar errores 500.

    Parámetros:
        log_path (Path): Ruta del archivo de log del entorno activo.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def create_app() -> Flask:
    """
    Fábrica de la aplicación Flask.

    Retorna:
        Flask: Instancia configurada y lista para servir peticiones.
    """
    cfg = get_config()
    configure_logging(cfg.LOG_PATH)

    init_database(cfg.DB_PATH)
    ensure_initial_source(
        db_path=cfg.DB_PATH,
        initial_url=cfg.INITIAL_SEED_URL,
        initial_label=cfg.INITIAL_SEED_LABEL,
    )

    app = Flask(__name__)
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = cfg.SEND_FILE_MAX_AGE_DEFAULT
    app.config["SECRET_KEY"] = cfg.SECRET_KEY
    app.config["APP_CONFIG"] = cfg
    @app.context_processor
    def inject_env_context():
        return {
            "app_env": cfg.ENV_NAME,
            "similarity_threshold_pct": int(cfg.SIMILARITY_THRESHOLD * 100),
        }

    app.register_blueprint(search_bp)
    app.register_blueprint(pipeline_bp)
    register_error_handlers(app)

    return app


app = create_app()

if __name__ == "__main__":
    active_cfg = app.config["APP_CONFIG"]
    app.run(
        host="127.0.0.1",
        port=active_cfg.PORT,
        debug=active_cfg.DEBUG,
    )
