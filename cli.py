import argparse
import sys
from config import Config
from database.db import (
    delete_acta,
    get_all_actas,
    get_stats,
    get_sync_state,
    init_db,
)
from services.scraper_service import ActaScraperService
from services.search_service import FuzzySearchService


def main() -> int:
    init_db()
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="CLI Administrativo — Buscador de Actas UNISON v2.4",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # status
    subparsers.add_parser(
        "status", help="Muestra el estado del monitoreo automático y desglose por años"
    )

    # sync
    p_sync = subparsers.add_parser(
        "sync", help="Ejecuta la sincronización inteligente por año vigente"
    )
    p_sync.add_argument(
        "--force", action="store_true", help="Fuerza reindexado completo"
    )

    # list-actas
    p_actas = subparsers.add_parser(
        "list-actas", help="Lista todos los documentos analizados"
    )
    p_actas.add_argument("--year", type=int, default=None, help="Filtrar por año")

    # remove-acta
    p_del_acta = subparsers.add_parser(
        "remove-acta",
        help="Elimina un acta de la base de datos y borra su archivo .pdf en disco",
    )
    p_del_acta.add_argument("id", type=int, help="ID numérico del acta")

    # search
    p_search = subparsers.add_parser(
        "search", help="Ejecuta una búsqueda difusa en las actas"
    )
    p_search.add_argument("query", help="Término o frase a buscar")
    p_search.add_argument("--year", type=int, default=None, help="Filtrar por año")
    p_search.add_argument("--limit", type=int, default=10, help="Límite de resultados")

    args = parser.parse_args()

    if args.command == "status":
        state = get_sync_state()
        stats = get_stats()
        print(f"Fuente oficial: {Config.OFFICIAL_SOURCE_URL}")
        print(f"Año vigente monitoreado: {state['active_year']}")
        print(f"Histórico inicial cargado: {'Sí' if state['historical_seeded'] else 'Pendiente'}")
        print(f"Última actualización automática: {state['last_auto_sync_at'] or 'En proceso'}")
        print(f"Total actas indexadas: {stats['total_actas']} ({stats['total_pages']} páginas)")
        breakdown = stats.get("years_breakdown") or {}
        if breakdown:
            detalle = ", ".join(f"{yr}: {cnt}" for yr, cnt in sorted(breakdown.items()))
            print(f"Desglose por año: {detalle}")
        return 0

    if args.command == "sync":
        scraper = ActaScraperService()
        res = scraper.sync_smart(force_reindex=args.force)
        print("Sincronización inteligente completada:", res)
        return 0

    if args.command == "list-actas":
        actas = get_all_actas(year=args.year)
        if not actas:
            print("No hay documentos analizados.")
            return 0
        for a in actas:
            print(
                f"[{a['id']}] {a['title']} | Archivo: {a['filename']} | "
                f"Año: {a['year'] or 'N/A'} | Páginas: {a['total_pages']} | Modo: {a['extraction_mode']}"
            )
        return 0

    if args.command == "remove-acta":
        res = delete_acta(args.id)
        if res["deleted"]:
            print(
                f"[OK] Acta '{res['title']}' eliminada "
                f"(Archivo físico borrado: {'Sí' if res['file_deleted'] else 'No encontrado'})."
            )
            return 0
        print(f"[ERROR] No existe un acta con ID {args.id}.", file=sys.stderr)
        return 1

    if args.command == "search":
        service = FuzzySearchService()
        try:
            res = service.search(query=args.query, year=args.year, limit=args.limit)
            print(f"Coincidencias totales: {res['total_matches']}")
            for item in res["results"]:
                print(
                    f"- {item['title']} (Pág. {item['page_number']}/{item['total_pages']}, "
                    f"Score: {item['score']}%, Modo: {item['extraction_method']}) -> {item['pdf_url']}"
                )
            return 0
        except ValueError as err:
            print(f"[ERROR] {err}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
