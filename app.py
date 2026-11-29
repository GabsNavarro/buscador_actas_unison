import argparse
import os
import time
from datetime import datetime
from flask import (
    Flask,
    abort,
    jsonify,
    render_template,
    request,
    send_from_directory,
)

from config import Config
from database.db import (
    delete_acta,
    get_all_actas,
    get_available_years,
    get_stats,
    get_sync_state,
    init_db,
)
from services.pdf_service import PDFExtractionService
from services.scraper_service import ActaScraperService, start_background_auto_sync
from services.search_service import FuzzySearchService, clear_search_caches


def create_app(enable_auto_sync: bool = True) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)

    os.makedirs(Config.PDF_STORAGE_DIR, exist_ok=True)
    init_db()

    search_service = FuzzySearchService()
    pdf_service = PDFExtractionService()

    # Evitar doble hilo con el reloader de Werkzeug en modo debug
    is_reloader_parent = os.environ.get("WERKZEUG_RUN_MAIN") == "false"
    if enable_auto_sync and not is_reloader_parent:
        start_background_auto_sync()

    logo_path = os.path.join(app.static_folder, "img", "logo_unison.png")

    # Invalidación automática de caché (cache busting) al modificar CSS, JS o imágenes
    @app.url_defaults
    def static_cache_buster(endpoint: str, values: dict) -> None:
        if endpoint == "static" or endpoint.endswith(".static"):
            filename = values.get("filename")
            if filename and app.static_folder:
                file_path = os.path.join(app.static_folder, filename)
                if os.path.isfile(file_path):
                    values["v"] = format(os.stat(file_path).st_mtime_ns, "x")

    @app.context_processor
    def inject_globals():
        return {
            "max_query_length": Config.MAX_QUERY_LENGTH,
            "ocr_available": pdf_service.ocr_available,
            "has_custom_logo": os.path.exists(logo_path),
            "current_year": datetime.now().year,
            "official_source_url": Config.OFFICIAL_SOURCE_URL,
        }

    @app.route("/", methods=["GET"])
    def index():
        stats = get_stats()
        years = get_available_years()
        actas = get_all_actas()
        sync_state = get_sync_state()
        return render_template(
            "index.html",
            stats=stats,
            years=years,
            actas=actas,
            sync_state=sync_state,
        )

    @app.route("/api/search", methods=["GET"])
    def api_search():
        t0 = time.perf_counter()
        query = request.args.get("q", "")
        year_raw = request.args.get("year", "").strip()
        mode = request.args.get("mode", "all").strip()
        limit_raw = request.args.get("limit", str(Config.DEFAULT_PAGE_SIZE))
        offset_raw = request.args.get("offset", "0")

        year = None
        if year_raw and year_raw.isdigit():
            year = int(year_raw)

        try:
            limit = max(1, min(Config.MAX_PAGE_SIZE, int(limit_raw)))
            offset = max(0, int(offset_raw))
        except ValueError:
            limit = Config.DEFAULT_PAGE_SIZE
            offset = 0

        try:
            payload = search_service.search(
                query=query,
                year=year,
                extraction_mode=mode,
                limit=limit,
                offset=offset,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            payload["elapsed_ms"] = elapsed_ms
            return jsonify({"ok": True, **payload})
        except ValueError as err:
            return jsonify({"ok": False, "error": str(err)}), 400
        except Exception as exc:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": f"Error interno al ejecutar la búsqueda: {exc}",
                    }
                ),
                500,
            )

    @app.route("/api/sync-status", methods=["GET"])
    def api_sync_status():
        return jsonify(
            {
                "ok": True,
                "sync_state": get_sync_state(),
                "stats": get_stats(),
                "years": get_available_years(),
                "actas": get_all_actas(),
            }
        )

    @app.route("/api/actas", methods=["GET"])
    def api_actas():
        year_raw = request.args.get("year", "").strip()
        mode = request.args.get("mode", "all").strip()
        year = int(year_raw) if (year_raw and year_raw.isdigit()) else None
        actas = get_all_actas(year=year, extraction_mode=mode)
        return jsonify({"ok": True, "total": len(actas), "actas": actas})

    @app.route("/api/actas/<int:acta_id>", methods=["DELETE"])
    def api_delete_acta(acta_id: int):
        res = delete_acta(acta_id)
        if not res["deleted"]:
            return (
                jsonify({"ok": False, "error": "El documento solicitado no existe."}),
                404,
            )

        clear_search_caches()
        return jsonify(
            {
                "ok": True,
                "deleted_acta": res,
                "actas": get_all_actas(),
                "stats": get_stats(),
                "years": get_available_years(),
            }
        )

    @app.route("/api/stats", methods=["GET"])
    def api_stats():
        return jsonify(
            {
                "ok": True,
                "stats": get_stats(),
                "years": get_available_years(),
                "ocr_available": pdf_service.ocr_available,
            }
        )

    @app.route("/pdf/<path:filename>", methods=["GET"])
    def serve_pdf(filename: str):
        safe_name = os.path.basename(filename)
        full_path = os.path.join(Config.PDF_STORAGE_DIR, safe_name)
        if not os.path.isfile(full_path):
            abort(404)
        return send_from_directory(
            Config.PDF_STORAGE_DIR,
            safe_name,
            mimetype="application/pdf",
            as_attachment=False,
        )

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Buscador de Actas — Facultad Interdisciplinaria de Ingeniería (UNISON) v2.4"
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Ejecuta una sincronización inteligente por año vigente y sale.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Fuerza el reindexado completo de todos los PDFs.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host de escucha")
    parser.add_argument("--port", type=int, default=5000, help="Puerto de escucha")
    args = parser.parse_args()

    init_db()
    if args.sync:
        print("[UNISON Actas v2.4] Ejecutando sincronización inteligente por año vigente...")
        scraper = ActaScraperService()
        result = scraper.sync_smart(force_reindex=args.force)
        print(f"Resumen de sincronización: {result}")
    else:
        application = create_app(enable_auto_sync=True)
        application.run(host=args.host, port=args.port, debug=True)
