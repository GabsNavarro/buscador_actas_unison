"""
Controlador de consultas y visualización de resultados de búsqueda.
"""

from flask import Blueprint, current_app, render_template, request
from errors.catalog import build_error_payload
from errors.handlers import track_500
from services.search_service import search_indexed_actas, get_system_overview
from services.source_service import list_all_sources

search_bp = Blueprint("search", __name__)


@search_bp.route("/", methods=["GET"])
@track_500
def index():
    """
    Vista inicial del buscador web.

    Variables de entrada esperadas:
        - Ninguna (carga estado inicial del índice y fuentes registradas).

    Retorna:
        - Renderizado HTML de views/index.html.
    """
    cfg = current_app.config["APP_CONFIG"]
    sources = list_all_sources(cfg.DB_PATH)
    stats = get_system_overview(cfg)
    return render_template(
        "views/index.html",
        results=[],
        query="",
        searched=False,
        sources=sources,
        stats=stats,
        error=None,
        success_message=request.args.get("msg"),
    )


@search_bp.route("/buscar", methods=["GET"])
@track_500
def buscar():
    """
    Controlador de ejecución de búsqueda difusa sobre el índice almacenado.

    Variables de entrada esperadas (Query Params GET):
        - q (str, obligatoria): Término o frase a buscar dentro de las actas indexadas.

    Validaciones de entrada:
        - Verifica que 'q' no esté vacía (INPUT_EMPTY_QUERY - 400).
        - Verifica que 'q' no supere MAX_QUERY_LENGTH (INPUT_QUERY_TOO_LONG - 400).

    Retorna:
        - Renderizado HTML de views/index.html con resultados ordenados por similitud.
    """
    cfg = current_app.config["APP_CONFIG"]
    raw_query = request.args.get("q", "").strip()
    sources = list_all_sources(cfg.DB_PATH)
    stats = get_system_overview(cfg)

    if not raw_query:
        err = build_error_payload(
            error_key="INPUT_EMPTY_QUERY",
            failed_function="controllers.search_controller.buscar",
        )
        return (
            render_template(
                "views/index.html",
                results=[],
                query="",
                searched=False,
                sources=sources,
                stats=stats,
                error=err,
            ),
            err["status"],
        )

    if len(raw_query) > cfg.MAX_QUERY_LENGTH:
        err = build_error_payload(
            error_key="INPUT_QUERY_TOO_LONG",
            failed_function="controllers.search_controller.buscar",
        )
        return (
            render_template(
                "views/index.html",
                results=[],
                query=raw_query[: cfg.MAX_QUERY_LENGTH],
                searched=False,
                sources=sources,
                stats=stats,
                error=err,
            ),
            err["status"],
        )

    results = search_indexed_actas(cfg, raw_query)
    return (
        render_template(
            "views/index.html",
            results=results,
            query=raw_query,
            searched=True,
            sources=sources,
            stats=stats,
            error=None,
        ),
        200,
    )
