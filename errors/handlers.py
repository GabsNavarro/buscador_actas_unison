"""
Decorador universal de captura de errores 500 y manejadores globales de Flask.
Garantiza que cada función informe exactamente cuál falló en caso de excepción.
"""

import functools
import logging
from flask import render_template
from errors.exceptions import AppSystemError
from errors.catalog import build_error_payload

logger = logging.getLogger("unison_actas")


def track_500(func):
    """
    Decorador de responsabilidad única para envolver funciones del sistema.
    Si ocurre una excepción no controlada, registra la traza completa, identifica
    exactamente qué función falló (módulo.función) y lanza un AppSystemError 500.

    Parámetros:
        func (callable): Función a proteger y monitorear.

    Retorna:
        callable: Función envuelta con captura de error 500.
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except AppSystemError:
            raise
        except Exception as exc:
            qualified_name = f"{func.__module__}.{func.__name__}"
            logger.exception("Error 500 detectado en la función [%s]: %s", qualified_name, str(exc))
            raise AppSystemError(
                error_key="SYS_INTERNAL_FUNCTION_ERROR",
                failed_function=qualified_name,
                detail=str(exc)
            ) from exc

    return wrapper


def register_error_handlers(app):
    """
    Registra los manejadores globales de excepciones en la instancia de Flask.

    Parámetros:
        app (Flask): Instancia principal de la aplicación Flask.
    """
    @app.errorhandler(AppSystemError)
    def handle_app_system_error(error: AppSystemError):
        return (
            render_template(
                "views/index.html",
                error=error.payload,
                results=[],
                query="",
                searched=False,
                sources=[],
                stats={}
            ),
            error.status_code,
        )

    @app.errorhandler(404)
    def handle_not_found(_error):
        payload = {
            "code": "HTTP_404_NOT_FOUND",
            "status": 404,
            "category": "Ruta no encontrada",
            "message": "La página solicitada no existe dentro de la aplicación.",
            "failed_function": "flask.router",
            "detail": None
        }
        return (
            render_template(
                "views/index.html",
                error=payload,
                results=[],
                query="",
                searched=False,
                sources=[],
                stats={}
            ),
            404,
        )

    @app.errorhandler(500)
    def handle_unexpected_500(error):
        payload = build_error_payload(
            error_key="SYS_INTERNAL_FUNCTION_ERROR",
            failed_function="flask.wsgi_handler",
            detail=str(error)
        )
        return (
            render_template(
                "views/index.html",
                error=payload,
                results=[],
                query="",
                searched=False,
                sources=[],
                stats={}
            ),
            500,
        )
