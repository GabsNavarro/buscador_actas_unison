import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional, Set
from config import Config


@contextmanager
def get_connection(db_path: str = Config.DATABASE_PATH):
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _safe_remove_pdf_file(
    local_path: Optional[str],
    filename: Optional[str],
    pdf_storage_dir: str = Config.PDF_STORAGE_DIR,
) -> bool:
    """
    Elimina físicamente el archivo PDF en disco verificando que se encuentre
    dentro del directorio configurado de almacenamiento (Config.PDF_STORAGE_DIR).
    """
    storage_real = os.path.realpath(pdf_storage_dir)
    candidates: List[str] = []

    if local_path:
        candidates.append(local_path)
    if filename:
        candidates.append(os.path.join(pdf_storage_dir, os.path.basename(filename)))

    removed = False
    seen = set()
    for candidate in candidates:
        real_file = os.path.realpath(candidate)
        if real_file in seen:
            continue
        seen.add(real_file)

        if not real_file.startswith(storage_real + os.sep):
            continue

        if os.path.isfile(real_file):
            try:
                os.remove(real_file)
                removed = True
            except OSError:
                pass

    return removed


def init_db(db_path: str = Config.DATABASE_PATH) -> None:
    current_year = datetime.now().year
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sync_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                active_year INTEGER NOT NULL,
                historical_seeded INTEGER NOT NULL DEFAULT 0,
                last_auto_sync_at TIMESTAMP,
                last_sync_summary TEXT
            );

            CREATE TABLE IF NOT EXISTS actas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                source_url TEXT,
                local_path TEXT NOT NULL,
                year INTEGER,
                session_type TEXT DEFAULT 'General',
                total_pages INTEGER NOT NULL DEFAULT 0,
                extraction_mode TEXT NOT NULL DEFAULT 'native',
                file_hash TEXT,
                indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS acta_pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                acta_id INTEGER NOT NULL,
                page_number INTEGER NOT NULL,
                raw_text TEXT NOT NULL,
                normalized_text TEXT NOT NULL,
                bitmask INTEGER NOT NULL DEFAULT 0,
                extraction_method TEXT NOT NULL DEFAULT 'native',
                FOREIGN KEY (acta_id) REFERENCES actas(id) ON DELETE CASCADE,
                UNIQUE(acta_id, page_number)
            );

            CREATE INDEX IF NOT EXISTS idx_actas_year ON actas(year);
            CREATE INDEX IF NOT EXISTS idx_actas_source_url ON actas(source_url);
            CREATE INDEX IF NOT EXISTS idx_actas_mode ON actas(extraction_mode);
            CREATE INDEX IF NOT EXISTS idx_pages_acta_id ON acta_pages(acta_id);
            """
        )

        conn.execute(
            """
            INSERT OR IGNORE INTO sync_state (id, active_year, historical_seeded)
            VALUES (1, ?, 0)
            """,
            (current_year,),
        )


def get_sync_state(db_path: str = Config.DATABASE_PATH) -> Dict[str, Any]:
    current_year = datetime.now().year
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
        if not row:
            return {
                "active_year": current_year,
                "historical_seeded": False,
                "last_auto_sync_at": None,
                "last_sync_summary": None,
            }

        data = dict(row)
        # Si cambió el año calendario (ej. 2026 -> 2027), actualizar el año activo automáticamente
        if int(data["active_year"]) != current_year:
            conn.execute(
                "UPDATE sync_state SET active_year = ? WHERE id = 1",
                (current_year,),
            )
            data["active_year"] = current_year

        summary_raw = data.get("last_sync_summary")
        parsed_summary = None
        if summary_raw:
            try:
                parsed_summary = json.loads(summary_raw)
            except Exception:
                parsed_summary = None

        return {
            "active_year": int(data["active_year"]),
            "historical_seeded": bool(data["historical_seeded"]),
            "last_auto_sync_at": data.get("last_auto_sync_at"),
            "last_sync_summary": parsed_summary,
        }


def update_sync_state(
    active_year: int,
    historical_seeded: bool,
    summary: Dict[str, Any],
    db_path: str = Config.DATABASE_PATH,
) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE sync_state
            SET active_year = ?,
                historical_seeded = ?,
                last_auto_sync_at = CURRENT_TIMESTAMP,
                last_sync_summary = ?
            WHERE id = 1
            """,
            (
                int(active_year),
                1 if historical_seeded else 0,
                json.dumps(summary, ensure_ascii=False),
            ),
        )


def delete_acta(
    acta_id: int,
    db_path: str = Config.DATABASE_PATH,
    pdf_storage_dir: str = Config.PDF_STORAGE_DIR,
) -> Dict[str, Any]:
    """
    Elimina un acta individual de la base de datos (y en cascada sus páginas en 'acta_pages')
    junto con su archivo físico .pdf en 'data/pdfs/'.
    """
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, title, filename, local_path FROM actas WHERE id = ?",
            (int(acta_id),),
        ).fetchone()
        if not row:
            return {"deleted": False, "file_deleted": False, "title": None}

        conn.execute("DELETE FROM actas WHERE id = ?", (int(acta_id),))

    file_deleted = _safe_remove_pdf_file(
        row["local_path"], row["filename"], pdf_storage_dir=pdf_storage_dir
    )
    return {
        "deleted": True,
        "file_deleted": file_deleted,
        "title": row["title"],
        "filename": row["filename"],
    }


def upsert_acta(
    filename: str,
    title: str,
    source_url: Optional[str],
    local_path: str,
    year: Optional[int],
    session_type: str,
    total_pages: int,
    extraction_mode: str,
    file_hash: str,
    db_path: str = Config.DATABASE_PATH,
) -> int:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO actas (
                filename, title, source_url, local_path, year,
                session_type, total_pages, extraction_mode, file_hash, indexed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(filename) DO UPDATE SET
                title = excluded.title,
                source_url = COALESCE(excluded.source_url, actas.source_url),
                local_path = excluded.local_path,
                year = COALESCE(excluded.year, actas.year),
                session_type = excluded.session_type,
                total_pages = excluded.total_pages,
                extraction_mode = excluded.extraction_mode,
                file_hash = excluded.file_hash,
                indexed_at = CURRENT_TIMESTAMP
            """,
            (
                filename,
                title,
                source_url,
                local_path,
                year,
                session_type,
                total_pages,
                extraction_mode,
                file_hash,
            ),
        )
        row = conn.execute(
            "SELECT id FROM actas WHERE filename = ?", (filename,)
        ).fetchone()
        return int(row["id"])


def replace_acta_pages(
    acta_id: int,
    pages: List[Dict[str, Any]],
    db_path: str = Config.DATABASE_PATH,
) -> None:
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM acta_pages WHERE acta_id = ?", (acta_id,))
        conn.executemany(
            """
            INSERT INTO acta_pages (
                acta_id, page_number, raw_text, normalized_text, bitmask, extraction_method
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    acta_id,
                    p["page_number"],
                    p["raw_text"],
                    p["normalized_text"],
                    int(p["bitmask"]),
                    p["extraction_method"],
                )
                for p in pages
            ],
        )


def get_acta_by_filename(
    filename: str, db_path: str = Config.DATABASE_PATH
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM actas WHERE filename = ?", (filename,)
        ).fetchone()
        return dict(row) if row else None


def get_indexed_source_urls(db_path: str = Config.DATABASE_PATH) -> Set[str]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT source_url, local_path
            FROM actas
            WHERE source_url IS NOT NULL AND source_url != '' AND total_pages > 0
            """
        ).fetchall()
        urls: Set[str] = set()
        for r in rows:
            if r["local_path"] and os.path.isfile(r["local_path"]):
                urls.add(str(r["source_url"]).strip())
        return urls


def get_all_actas(
    year: Optional[int] = None,
    extraction_mode: Optional[str] = None,
    db_path: str = Config.DATABASE_PATH,
) -> List[Dict[str, Any]]:
    query = """
        SELECT
            id,
            filename,
            title,
            source_url,
            year,
            session_type,
            total_pages,
            extraction_mode,
            indexed_at
        FROM actas
        WHERE 1 = 1
    """
    params: List[Any] = []
    if year is not None:
        query += " AND year = ?"
        params.append(year)
    if extraction_mode and extraction_mode != "all":
        query += " AND extraction_mode = ?"
        params.append(extraction_mode)

    query += " ORDER BY COALESCE(year, 0) DESC, title ASC, filename ASC"

    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            item["pdf_url"] = f"/pdf/{item['filename']}"
            results.append(item)
        return results


def get_all_indexed_pages(
    year: Optional[int] = None,
    extraction_mode: Optional[str] = None,
    db_path: str = Config.DATABASE_PATH,
) -> List[Dict[str, Any]]:
    query = """
        SELECT
            p.id AS page_id,
            p.acta_id,
            p.page_number,
            p.raw_text,
            p.normalized_text,
            p.bitmask,
            p.extraction_method,
            a.filename,
            a.title,
            a.source_url,
            a.year,
            a.session_type,
            a.total_pages,
            a.extraction_mode AS acta_extraction_mode
        FROM acta_pages p
        INNER JOIN actas a ON a.id = p.acta_id
        WHERE 1 = 1
    """
    params: List[Any] = []
    if year is not None:
        query += " AND a.year = ?"
        params.append(year)
    if extraction_mode and extraction_mode != "all":
        query += " AND a.extraction_mode = ?"
        params.append(extraction_mode)

    query += " ORDER BY COALESCE(a.year, 0) DESC, a.filename ASC, p.page_number ASC"

    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_available_years(db_path: str = Config.DATABASE_PATH) -> List[int]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT year FROM actas WHERE year IS NOT NULL ORDER BY year DESC"
        ).fetchall()
        return [int(r["year"]) for r in rows]


def get_indexed_years(db_path: str = Config.DATABASE_PATH) -> Set[int]:
    return set(get_available_years(db_path=db_path))


def backfill_missing_years(db_path: str = Config.DATABASE_PATH) -> int:
    """
    Repara actas existentes en la base de datos que hayan quedado con year IS NULL
    utilizando metadatos de título, URL y texto de la primera página.
    """
    from services.pdf_service import PDFExtractionService

    updated = 0
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.filename, a.title, a.source_url, p.raw_text AS first_page_text
            FROM actas a
            LEFT JOIN acta_pages p ON p.acta_id = a.id AND p.page_number = 1
            WHERE a.year IS NULL
            """
        ).fetchall()

        for r in rows:
            _, detected_year, _ = PDFExtractionService.infer_metadata(
                filename=r["filename"],
                link_text=r["title"] or "",
                source_url=r["source_url"] or "",
                first_page_text=r["first_page_text"] or "",
            )
            if detected_year is not None:
                conn.execute(
                    "UPDATE actas SET year = ? WHERE id = ?",
                    (int(detected_year), int(r["id"])),
                )
                updated += 1
    return updated


def get_stats(db_path: str = Config.DATABASE_PATH) -> Dict[str, Any]:
    current_year = datetime.now().year
    with get_connection(db_path) as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_actas,
                COALESCE(SUM(total_pages), 0) AS total_pages,
                SUM(CASE WHEN extraction_mode = 'native' THEN 1 ELSE 0 END) AS native_count,
                SUM(CASE WHEN extraction_mode = 'ocr' THEN 1 ELSE 0 END) AS ocr_count,
                SUM(CASE WHEN extraction_mode = 'hybrid' THEN 1 ELSE 0 END) AS hybrid_count,
                MAX(indexed_at) AS last_sync
            FROM actas
            """
        ).fetchone()
        year_rows = conn.execute(
            """
            SELECT year, COUNT(*) AS cnt
            FROM actas
            WHERE year IS NOT NULL
            GROUP BY year
            ORDER BY year DESC
            """
        ).fetchall()
        years_breakdown = {int(r["year"]): int(r["cnt"]) for r in year_rows}
        sync_row = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
        return {
            "total_actas": int(totals["total_actas"] or 0),
            "total_pages": int(totals["total_pages"] or 0),
            "native_count": int(totals["native_count"] or 0),
            "ocr_count": int(totals["ocr_count"] or 0),
            "hybrid_count": int(totals["hybrid_count"] or 0),
            "years_breakdown": years_breakdown,
            "active_year": int(sync_row["active_year"]) if sync_row else current_year,
            "last_sync": (
                sync_row["last_auto_sync_at"]
                if (sync_row and sync_row["last_auto_sync_at"])
                else totals["last_sync"]
            ),
        }
