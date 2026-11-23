"""
Interfaz de línea de comandos (CLI) para ejecutar el pipeline de recopilación
e indexación directamente desde terminal si se desea durante la demostración.

Uso:
    python cli.py sync
    python cli.py add-url "https://fi-ing.unison.mx/actas/" "Actas FI"
    python cli.py search "presupuesto"
"""

import sys
from config import get_config
from database.db import init_database
from services.source_service import ensure_initial_source, add_new_source
from services.scraper_service import synchronize_all_sources
from services.pdf_service import index_pending_documents
from services.search_service import search_indexed_actas


def main() -> None:
    """Punto de entrada CLI."""
    cfg = get_config()
    init_database(cfg.DB_PATH)
    ensure_initial_source(cfg.DB_PATH, cfg.INITIAL_SEED_URL, cfg.INITIAL_SEED_LABEL)

    if len(sys.argv) < 2:
        print("Comandos disponibles: sync | add-url <url> [etiqueta] | search <consulta>")
        sys.exit(1)

    command = sys.argv[1].lower()

    if command == "sync":
        print(f"[{cfg.ENV_NAME.upper()}] Iniciando recopilación de PDFs...")
        s_stats = synchronize_all_sources(cfg)
        print("Resultado scraping:", s_stats)
        print(f"[{cfg.ENV_NAME.upper()}] Iniciando extracción e indexación...")
        i_stats = index_pending_documents(cfg)
        print("Resultado indexación:", i_stats)

    elif command == "add-url":
        if len(sys.argv) < 3:
            print("Uso: python cli.py add-url <url> [etiqueta]")
            sys.exit(1)
        url = sys.argv[2]
        label = sys.argv[3] if len(sys.argv) >= 4 else ""
        created = add_new_source(cfg.DB_PATH, url, label)
        print("URL registrada:", created)

    elif command == "search":
        if len(sys.argv) < 3:
            print("Uso: python cli.py search <consulta>")
            sys.exit(1)
        query = " ".join(sys.argv[2:])
        results = search_indexed_actas(cfg, query)
        print(f"Resultados para '{query}': {len(results)}")
        for r in results:
            print(f"- [{r['porcentaje']}%] {r['titulo_enlace']} (Pág. {r['numero_pagina']}) -> {r['url_original']}")
    else:
        print(f"Comando desconocido: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
