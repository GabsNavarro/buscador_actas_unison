"""
Controlador del flujo de ingesta: registro de nuevas URLs, descarga idempotente,
indexación de PDFs y consulta del estado del repositorio local.
"""

from flask import Blueprint, current_app, redirect, render_template, request, url_for
from errors.exceptions import AppSystemError
from errors.handlers import track_500
from services.source_service import add_new_source, list_all_sources
from services.scraper_service import synchronize_all_sources
from services.pdf_service import index_pending_documents
from services.search_service import get_system_overview

pipeline_bp = Blueprint("pipeline", __name__)


@pipeline_bp.route("/fuentes", methods=["POST"])
@track_500
def registrar_fuente():
    """
    Controlador para agregar una nueva URL al catálogo persistente sin modificar código.

    Variables de entrada esperadas (Form POST):
        - url (str, obligatoria): Dirección HTTP/HTTPS del sitio o página con actas en PDF.
        - etiqueta (str, opcional): Nombre identificador de la fuente.

    Retorna:
        - Redirección a la vista principal con confirmación o alerta de validación (400/409/422).
    """
    cfg = current_app.config["APP_CONFIG"]
    url_input = request.form.get("url", "").strip()
    etiqueta_input = request.form.get("etiqueta", "").strip()

    try:
        created = add_new_source(cfg.DB_PATH, url_input, etiqueta_input)
        return redirect(
            url_for(
                "search.index",
                msg=f"Fuente agregada correctamente: {created['etiqueta']}",
            )
        )
    except AppSystemError as app_err:
        sources = list_all_sources(cfg.DB_PATH)
        stats = get_system_overview(cfg)
        return (
            render_template(
                "views/index.html",
                results=[],
                query="",
                searched=False,
                sources=sources,
                stats=stats,
                error=app_err.payload,
            ),
            app_err.status_code,
        )


@pipeline_bp.route("/sincronizar", methods=["POST"])
@track_500
def ejecutar_sincronizacion():
    """
    Controlador que ejecuta el pipeline completo:
    1. Rastreo de URLs registradas y descarga de PDFs nuevos.
    2. Extracción de texto e indexación incremental en SQLite.

    Variables de entrada esperadas:
        - Ninguna (opera sobre todas las fuentes persistidas en SQLite).

    Retorna:
        - Redirección a la vista principal con el resumen numérico de la ejecución.
    """
    cfg = current_app.config["APP_CONFIG"]
    scrape_stats = synchronize_all_sources(cfg)
    index_stats = index_pending_documents(cfg)

    summary_msg = (
        f"Sincronización completada: {scrape_stats['descargados_nuevos']} PDFs nuevos descargados, "
        f"{scrape_stats['omitidos_existentes']} ya existentes omitidos, "
        f"{index_stats['documentos_indexados']} indexados ({index_stats['fragmentos_creados']} fragmentos). "
        f"PDFs sin texto detectados: {index_stats['pdfs_sin_texto']}."
    )
    return redirect(url_for("search.index", msg=summary_msg))


@pipeline_bp.route("/estado", methods=["GET"])
@track_500
def estado_indice():
    """
    Controlador de diagnóstico del índice persistente y reporte de PDFs sin texto.

    Variables de entrada esperadas:
        - Ninguna.

    Retorna:
        - Renderizado HTML de views/status.html.
    """
    cfg = current_app.config["APP_CONFIG"]
    sources = list_all_sources(cfg.DB_PATH)
    stats = get_system_overview(cfg)
    return render_template(
        "views/status.html",
        sources=sources,
        stats=stats,
        error=None,
    )
