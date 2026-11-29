import hashlib
import os
import re
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import unquote, urljoin, urlparse
import requests
from bs4 import BeautifulSoup, Tag

from config import Config
from database.db import (
    backfill_missing_years,
    get_acta_by_filename,
    get_indexed_source_urls,
    get_sync_state,
    replace_acta_pages,
    update_sync_state,
    upsert_acta,
)
from services.pdf_service import PDFExtractionService
from services.search_service import clear_search_caches

_SYNC_LOCK = threading.Lock()
_SCHEDULER_STARTED = False


class ActaScraperService:
    """
    Servicio de sincronización automática inteligente v2.4:
    - Fuente fija: https://fi-ing.unison.mx/historial-de-acuerdos-de-sesiones-del-h-consejo-divisional-de-ingenieria-2018-2023/
    - Recorre toda la cuadrícula/tabla de años (ACTAS 2000 .. ACTAS 2023 y años nuevos),
      acordeones/pestañas ocultas de WordPress y subpáginas de cada año hasta profundidad 3.
    - Deduplica por URL completa (nunca por nombre corto de archivo) y asigna un nombre
      local único prefijado por año (ej. 2018__Acta-1.pdf) para que archivos con el mismo
      nombre en distintos años jamás se sobrescriban ni se omitan.
    - Detecta el año calendario actual (datetime.now().year):
      * Los años históricos (< año actual) se descargan/indexan completos y quedan congelados
        una vez que todas sus URLs están en la base de datos.
      * Solo se actualiza y monitorea el año en curso (y cualquier año nuevo agregado).
      * Al cambiar de año (ej. 2026 -> 2027), deja de actualizar el año anterior y pasa
        automáticamente al nuevo año.
    """

    def __init__(self) -> None:
        os.makedirs(Config.PDF_STORAGE_DIR, exist_ok=True)
        self.pdf_service = PDFExtractionService()

    @staticmethod
    def _extract_single_year_label(text: str) -> Optional[int]:
        if not text:
            return None
        clean = re.sub(r"\s+", " ", text).strip()
        if len(clean) > 120:
            return None
        # Ignorar rangos globales como "2000-2023" o "2018-2023" en el encabezado general
        if re.search(r"20\d{2}\s*[-–—a/]\s*20\d{2}", clean):
            return None
        matches = re.findall(r"(?:^|\D)(20\d{2})(?:\D|$)", clean)
        unique_years = list(dict.fromkeys(int(m) for m in matches))
        if len(unique_years) == 1:
            yr = unique_years[0]
            if 2000 <= yr <= datetime.now().year + 1:
                return yr
        return None

    @classmethod
    def _detect_container_year(cls, anchor: Tag) -> Optional[int]:
        """
        Inspecciona texto propio, atributos y contenedores ancestrales de WordPress
        (celdas <td>/<tr>, acordeones, tabs de Elementor/WPBakery/Divi, <details>)
        para deducir el año del apartado al que pertenece el enlace.
        """
        # 1. Texto visible o atributos title / aria-label del enlace
        for candidate_txt in (
            anchor.get_text(" ", strip=True),
            anchor.get("title") or "",
            anchor.get("aria-label") or "",
        ):
            yr = cls._extract_single_year_label(candidate_txt)
            if yr:
                return yr

        # 2. Celda <td> o fila <tr> inmediata (como la tabla ACTAS 2000..ACTAS 2023)
        parent_cell = anchor.find_parent(["td", "th", "li"])
        if parent_cell:
            cell_yr = cls._extract_single_year_label(parent_cell.get_text(" ", strip=True))
            if cell_yr:
                return cell_yr

        # 3. Acordeones, tabs o secciones de WordPress
        for parent in anchor.parents:
            if not isinstance(parent, Tag):
                continue

            if parent.name == "details":
                summary = parent.find("summary")
                if summary:
                    yr = cls._extract_single_year_label(summary.get_text(" ", strip=True))
                    if yr:
                        return yr

            labelled_by = parent.get("aria-labelledby")
            if labelled_by and parent.parent:
                label_el = parent.parent.find(id=labelled_by)
                if label_el:
                    yr = cls._extract_single_year_label(label_el.get_text(" ", strip=True))
                    if yr:
                        return yr

            classes = " ".join(parent.get("class") or []).lower()
            if any(
                k in classes
                for k in (
                    "tab-content",
                    "tab-pane",
                    "tta-panel",
                    "accordion",
                    "toggle",
                    "collapse",
                    "elementor-tab-content",
                    "wpb_tab",
                )
            ):
                prev_header = parent.find_previous_sibling()
                if prev_header:
                    yr = cls._extract_single_year_label(prev_header.get_text(" ", strip=True))
                    if yr:
                        return yr

        return None

    @staticmethod
    def _build_unique_local_filename(
        raw_filename: str,
        resolved_year: Optional[int],
        full_url: str,
        used_filenames: Set[str],
    ) -> str:
        """
        Construye un nombre de archivo local seguro y único en data/pdfs/
        para que archivos llamados igual en diferentes años (ej. Acta-1.pdf en 2018
        y Acta-1.pdf en 2019) nunca se sobrescriban entre sí.
        """
        clean_base = os.path.basename(unquote(raw_filename)).strip()
        clean_base = re.sub(r'[<>:"/\\|?*]+', "_", clean_base)
        if not clean_base.lower().endswith(".pdf"):
            clean_base += ".pdf"

        stem, ext = os.path.splitext(clean_base)
        if resolved_year is not None and not re.search(
            rf"(?:^|\D){resolved_year}(?:\D|$)", stem
        ):
            candidate = f"{resolved_year}__{stem}{ext}"
        else:
            candidate = f"{stem}{ext}"

        if candidate.lower() not in used_filenames:
            used_filenames.add(candidate.lower())
            return candidate

        short_hash = hashlib.sha1(full_url.encode("utf-8")).hexdigest()[:6]
        hashed_candidate = f"{os.path.splitext(candidate)[0]}_{short_hash}{ext}"
        used_filenames.add(hashed_candidate.lower())
        return hashed_candidate

    def _parse_page_for_pdfs_and_year_links(
        self,
        page_url: str,
        html_text: str,
        inherited_year: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Tuple[str, Optional[int]]]]:
        soup = BeautifulSoup(html_text, "html.parser")
        root = soup.body or soup

        # Detectar si la página actual corresponde a un año específico (por URL o título)
        page_year = inherited_year
        if page_year is None:
            url_slug = unquote(urlparse(page_url).path).replace("-", " ").replace("/", " ")
            page_year = self._extract_single_year_label(url_slug)
        if page_year is None:
            for heading in root.find_all(["h1", "h2"], limit=3):
                yr = self._extract_single_year_label(heading.get_text(" ", strip=True))
                if yr is not None:
                    page_year = yr
                    break

        active_heading_year: Optional[int] = page_year
        discovered_pdfs: List[Dict[str, Any]] = []
        year_subpages: List[Tuple[str, Optional[int]]] = []
        seen_pdf_urls: Set[str] = set()
        seen_subpages: Set[str] = set()

        base_netloc = urlparse(Config.OFFICIAL_SOURCE_URL).netloc.lower()

        selectors = [
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "summary",
            "dt",
            "button",
            "strong",
            "a",
            "iframe",
            "embed",
            "object",
        ]

        for el in root.find_all(selectors):
            # Ignorar navegación global del sitio para no salir hacia otras facultades/noticias
            if el.find_parent(["nav", "header", "footer"]) is not None:
                continue

            if el.name not in ("a", "iframe", "embed", "object"):
                if el.find("a") is None:
                    yr = self._extract_single_year_label(el.get_text(" ", strip=True))
                    if yr is not None:
                        active_heading_year = yr
                continue

            raw_ref = (
                el.get("href")
                or el.get("src")
                or el.get("data")
                or ""
            ).strip()
            if (
                not raw_ref
                or raw_ref.startswith("#")
                or raw_ref.startswith("mailto:")
                or raw_ref.startswith("tel:")
                or raw_ref.startswith("javascript:")
            ):
                continue

            full_url = urljoin(page_url, raw_ref).split("#")[0]
            parsed = urlparse(full_url)
            if parsed.scheme not in ("http", "https"):
                continue

            link_text = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            clean_link_text = re.sub(r"^[▸►•\-–—\s]+", "", link_text).strip()
            clean_path = parsed.path.lower()

            # Caso 1: Enlace o visor embebido directo a archivo PDF
            if clean_path.endswith(".pdf") or ".pdf" in raw_ref.lower():
                if full_url in seen_pdf_urls:
                    continue
                raw_name = os.path.basename(unquote(parsed.path))
                if not raw_name.lower().endswith(".pdf"):
                    continue
                seen_pdf_urls.add(full_url)

                container_year = self._detect_container_year(el)
                resolved_year = container_year or active_heading_year or page_year

                discovered_pdfs.append(
                    {
                        "url": full_url,
                        "raw_filename": raw_name,
                        "link_text": clean_link_text,
                        "section_year": resolved_year,
                    }
                )
                continue

            # Caso 2: Enlace interno del dominio UNISON a un apartado/subpágina de años (ej. ▸ ACTAS 2000 .. ACTAS 2023)
            if el.name == "a" and parsed.netloc.lower() == base_netloc:
                if full_url.rstrip("/") == page_url.rstrip("/"):
                    continue

                if any(
                    skip in clean_path
                    for skip in (
                        "/wp-admin",
                        "/wp-login",
                        "/feed",
                        "/categoria",
                        "/tag/",
                        "/author/",
                        "/wp-json",
                    )
                ):
                    continue

                url_words = unquote(parsed.path).replace("-", " ").replace("/", " ")
                link_yr = (
                    self._detect_container_year(el)
                    or self._extract_single_year_label(clean_link_text)
                    or self._extract_single_year_label(url_words)
                )

                combined_label = f"{clean_link_text} {url_words}".lower()
                is_year_or_acta_page = (
                    link_yr is not None
                    or any(
                        kw in combined_label
                        for kw in (
                            "acta",
                            "acuerdo",
                            "consejo-divisional",
                            "consejo divisional",
                            "sesion",
                            "sesión",
                            "historial",
                        )
                    )
                )

                if is_year_or_acta_page and full_url not in seen_subpages:
                    seen_subpages.add(full_url)
                    year_subpages.append((full_url, link_yr or active_heading_year))

        return discovered_pdfs, year_subpages

    def discover_all_actas(self) -> List[Dict[str, Any]]:
        """
        Explora la URL oficial y entra automáticamente en todas las subpáginas/apartados
        por año (ACTAS 2000 .. ACTAS 2023 y años nuevos) hasta 3 niveles de profundidad,
        recolectando todos los PDFs sin colisiones de nombre.
        """
        headers = {"User-Agent": Config.USER_AGENT}
        root_url = Config.OFFICIAL_SOURCE_URL

        all_pdfs: List[Dict[str, Any]] = []
        seen_pdf_urls: Set[str] = set()
        used_local_filenames: Set[str] = set()
        visited_pages: Set[str] = set()

        queue: List[Tuple[str, Optional[int], int]] = [(root_url, None, 0)]

        while queue:
            current_url, inherited_year, depth = queue.pop(0)
            norm_page = current_url.rstrip("/")
            if norm_page in visited_pages or depth > 3:
                continue
            visited_pages.add(norm_page)

            try:
                resp = requests.get(
                    current_url, headers=headers, timeout=Config.REQUEST_TIMEOUT
                )
                resp.raise_for_status()
            except Exception:
                if depth == 0:
                    raise
                continue

            pdfs, subpages = self._parse_page_for_pdfs_and_year_links(
                page_url=current_url,
                html_text=resp.text,
                inherited_year=inherited_year,
            )

            for item in pdfs:
                pdf_url = item["url"]
                if pdf_url in seen_pdf_urls:
                    continue
                seen_pdf_urls.add(pdf_url)

                unique_fname = self._build_unique_local_filename(
                    raw_filename=item["raw_filename"],
                    resolved_year=item.get("section_year"),
                    full_url=pdf_url,
                    used_filenames=used_local_filenames,
                )
                all_pdfs.append(
                    {
                        "url": pdf_url,
                        "filename": unique_fname,
                        "raw_filename": item["raw_filename"],
                        "link_text": item["link_text"],
                        "section_year": item.get("section_year"),
                    }
                )

            if depth < 3:
                for sub_url, sub_yr in subpages:
                    if sub_url.rstrip("/") not in visited_pages:
                        queue.append((sub_url, sub_yr, depth + 1))

        return all_pdfs

    def download_pdf(self, url: str, dest_path: str) -> None:
        headers = {"User-Agent": Config.USER_AGENT}
        with requests.get(
            url, headers=headers, timeout=Config.REQUEST_TIMEOUT, stream=True
        ) as resp:
            resp.raise_for_status()
            tmp_path = dest_path + ".part"
            with open(tmp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
            os.replace(tmp_path, dest_path)

    def index_local_file(
        self,
        local_path: str,
        source_url: Optional[str] = None,
        override_title: Optional[str] = None,
        section_year: Optional[int] = None,
        force_reindex: bool = False,
    ) -> str:
        filename = os.path.basename(local_path)
        file_hash = self.pdf_service.compute_file_hash(local_path)
        existing = get_acta_by_filename(filename)

        if (
            existing
            and not force_reindex
            and existing.get("file_hash") == file_hash
            and existing.get("total_pages", 0) > 0
        ):
            if section_year is not None and existing.get("year") != section_year:
                upsert_acta(
                    filename=filename,
                    title=existing["title"],
                    source_url=source_url or existing.get("source_url"),
                    local_path=local_path,
                    year=section_year,
                    session_type=existing.get("session_type") or "Consejo Divisional",
                    total_pages=existing["total_pages"],
                    extraction_mode=existing["extraction_mode"],
                    file_hash=file_hash,
                )
            return "skipped"

        extracted = self.pdf_service.extract_pdf(local_path)
        first_page_text = (
            extracted["pages"][0]["raw_text"] if extracted["pages"] else ""
        )

        inferred_title, detected_year, session_type = self.pdf_service.infer_metadata(
            filename=filename,
            section_year=section_year,
            link_text=override_title or "",
            source_url=source_url or "",
            first_page_text=first_page_text,
        )
        title = (
            override_title.strip()
            if override_title and len(override_title.strip()) > 3
            else inferred_title
        )

        acta_id = upsert_acta(
            filename=filename,
            title=title,
            source_url=source_url,
            local_path=local_path,
            year=detected_year,
            session_type=session_type,
            total_pages=extracted["total_pages"],
            extraction_mode=extracted["extraction_mode"],
            file_hash=file_hash,
        )
        replace_acta_pages(acta_id, extracted["pages"])
        return "indexed"

    def sync_smart(self, force_reindex: bool = False) -> Dict[str, Any]:
        """
        Sincronización inteligente por año vigente:
        1. Detecta el año calendario actual (current_year = datetime.now().year).
        2. Recorre todos los apartados por año (2000..2023 y años nuevos).
        3. Para años históricos (< current_year), verifica por URL exacta si el documento
           ya fue descargado e indexado en la BD: si ya existe completo en la BD, lo congela
           y no vuelve a descargarlo; si falta algún año o archivo histórico, lo descarga.
        4. Para el año actual (== current_year) o años nuevos (> current_year), siempre
           revisa si se añadieron nuevos archivos y los descarga/indexa automáticamente.
        """
        with _SYNC_LOCK:
            current_year = datetime.now().year
            state = get_sync_state()
            historical_seeded = state["historical_seeded"]
            indexed_urls = get_indexed_source_urls()

            summary: Dict[str, Any] = {
                "active_year": current_year,
                "remote_found": 0,
                "downloaded": 0,
                "indexed": 0,
                "skipped": 0,
                "frozen_historical_skipped": 0,
                "years_repaired": 0,
                "errors": [],
                "ocr_enabled": self.pdf_service.ocr_available,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            }

            summary["years_repaired"] = backfill_missing_years()

            remote_meta_by_file: Dict[str, Dict[str, Any]] = {}
            try:
                discovered = self.discover_all_actas()
                summary["remote_found"] = len(discovered)

                for item in discovered:
                    fname = item["filename"]
                    pdf_url = item["url"]
                    remote_meta_by_file[fname] = item
                    dest_path = os.path.join(Config.PDF_STORAGE_DIR, fname)

                    _, prelim_year, _ = self.pdf_service.infer_metadata(
                        filename=fname,
                        section_year=item.get("section_year"),
                        link_text=item.get("link_text") or "",
                        source_url=pdf_url,
                    )

                    is_historical_year = (
                        prelim_year is not None and prelim_year < current_year
                    )

                    if (
                        is_historical_year
                        and pdf_url in indexed_urls
                        and os.path.exists(dest_path)
                        and not force_reindex
                    ):
                        summary["frozen_historical_skipped"] += 1
                        continue

                    if not os.path.exists(dest_path) or force_reindex:
                        try:
                            self.download_pdf(pdf_url, dest_path)
                            summary["downloaded"] += 1
                        except Exception as exc:
                            summary["errors"].append(f"Error descargando {fname}: {exc}")

                if len(discovered) > 0:
                    historical_seeded = True

            except Exception as exc:
                summary["errors"].append(
                    f"Error consultando el portal institucional UNISON: {exc}"
                )

            local_pdfs = sorted(
                f
                for f in os.listdir(Config.PDF_STORAGE_DIR)
                if f.lower().endswith(".pdf")
            )

            for fname in local_pdfs:
                full_path = os.path.join(Config.PDF_STORAGE_DIR, fname)
                meta = remote_meta_by_file.get(fname, {})
                try:
                    status = self.index_local_file(
                        local_path=full_path,
                        source_url=meta.get("url"),
                        override_title=meta.get("link_text"),
                        section_year=meta.get("section_year"),
                        force_reindex=force_reindex,
                    )
                    if status == "indexed":
                        summary["indexed"] += 1
                    else:
                        summary["skipped"] += 1
                except Exception as exc:
                    summary["errors"].append(f"Error procesando {fname}: {exc}")

            if summary["indexed"] > 0 or summary["years_repaired"] > 0:
                clear_search_caches()

            update_sync_state(
                active_year=current_year,
                historical_seeded=historical_seeded,
                summary=summary,
            )
            return summary


def start_background_auto_sync() -> None:
    """
    Inicia un hilo daemon en segundo plano que ejecuta la sincronización inteligente
    al arrancar la aplicación y la repite automáticamente según AUTO_SYNC_INTERVAL_SECONDS.
    """
    global _SCHEDULER_STARTED
    if _SCHEDULER_STARTED:
        return
    _SCHEDULER_STARTED = True

    def _worker() -> None:
        service = ActaScraperService()
        if Config.AUTO_SYNC_ON_STARTUP:
            try:
                service.sync_smart(force_reindex=False)
            except Exception:
                pass

        interval = max(60, int(Config.AUTO_SYNC_INTERVAL_SECONDS))
        while True:
            time.sleep(interval)
            try:
                service.sync_smart(force_reindex=False)
            except Exception:
                pass

    thread = threading.Thread(
        target=_worker, name="unison-actas-auto-sync", daemon=True
    )
    thread.start()
