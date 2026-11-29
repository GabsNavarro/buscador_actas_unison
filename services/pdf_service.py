import hashlib
import io
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import fitz  # PyMuPDF
from PIL import Image, ImageOps
import pytesseract

from config import Config
from services.search_service import compute_36bit_mask, normalize_text

_SPANISH_MONTHS = (
    "enero|febrero|marzo|abril|mayo|junio|"
    "julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre"
)


class PDFExtractionService:
    """
    Servicio de extracción avanzada v2.4:
    - Extrae texto nativo página por página con PyMuPDF.
    - Detecta páginas escaneadas o con poco texto nativo (< MIN_NATIVE_CHARS_PER_PAGE)
      y aplica OCR con Pillow + Tesseract.
    - Identifica el año de creación del acta mediante 5 niveles (apartado/subpágina web,
      texto del enlace, nombre de archivo, fecha en primera página del PDF y ruta URL).
    """

    def __init__(self) -> None:
        if Config.TESSERACT_CMD and os.path.exists(Config.TESSERACT_CMD):
            pytesseract.pytesseract.tesseract_cmd = Config.TESSERACT_CMD
        self._ocr_available = self._check_tesseract()

    @staticmethod
    def _check_tesseract() -> bool:
        try:
            pytesseract.get_tesseract_version()
            return True
        except Exception:
            return False

    @property
    def ocr_available(self) -> bool:
        return self._ocr_available

    @staticmethod
    def compute_file_hash(file_path: str) -> str:
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha256.update(chunk)
        return sha256.hexdigest()

    @staticmethod
    def _valid_year(year_val: int) -> Optional[int]:
        max_allowed = datetime.now().year + 1
        if 2000 <= year_val <= max_allowed:
            return year_val
        return None

    @classmethod
    def extract_year_from_text(cls, text: str) -> Optional[int]:
        """
        Extrae el año de creación de un acta a partir de fechas institucionales
        en español o menciones de sesión en el encabezado/portada del documento.
        """
        if not text:
            return None

        head = text[:2800]
        # 1. Fecha explícita en español: "15 de marzo de 2022", "del año 2023"
        date_match = re.search(
            rf"(?:^|\D)\d{{1,2}}\s+de\s+(?:{_SPANISH_MONTHS})\s+(?:de|del)\s+(20\d{{2}})(?:\D|$)",
            head,
            flags=re.IGNORECASE,
        )
        if date_match:
            yr = cls._valid_year(int(date_match.group(1)))
            if yr:
                return yr

        # 2. Encabezado de acta o sesión: "Acta No. 12/2021", "Sesión Ordinaria 2020"
        session_match = re.search(
            r"(?:acta|sesi[oó]n|acuerdos|hermosillo)[^\n]{0,70}?(?:^|\D)(20\d{2})(?:\D|$)",
            head,
            flags=re.IGNORECASE,
        )
        if session_match:
            yr = cls._valid_year(int(session_match.group(1)))
            if yr:
                return yr

        # 3. Cualquier año válido 2000..año_actual+1 en los primeros 1400 caracteres
        for m in re.finditer(r"(?:^|\D)(20\d{2})(?:\D|$)", head[:1400]):
            yr = cls._valid_year(int(m.group(1)))
            if yr:
                return yr

        return None

    @classmethod
    def infer_metadata(
        cls,
        filename: str,
        section_year: Optional[int] = None,
        link_text: str = "",
        source_url: str = "",
        first_page_text: str = "",
    ) -> Tuple[str, Optional[int], str]:
        stem = os.path.splitext(filename)[0]
        # Quitar prefijo técnico de año "2018__" si fue generado para evitar colisiones
        stem_display = re.sub(r"^20\d{2}__", "", stem)
        clean_title = re.sub(r"[_\-]+", " ", stem_display).strip()
        clean_title = re.sub(r"\s+", " ", clean_title)
        if clean_title:
            clean_title = clean_title[0].upper() + clean_title[1:]

        detected_year: Optional[int] = None

        # Nivel 1: Año del apartado / subpágina web donde estaba ubicado el enlace (ACTAS 2000..2023+)
        if section_year is not None:
            detected_year = cls._valid_year(int(section_year))

        # Nivel 2: Año explícito en el texto del enlace (<a>) o título del documento
        if detected_year is None and link_text:
            m_link = re.search(r"(?:^|\D)(20\d{2})(?:\D|$)", link_text)
            if m_link:
                detected_year = cls._valid_year(int(m_link.group(1)))

        # Nivel 3: Año en el nombre del archivo PDF (soporta Acta2008.pdf o Acta_2008.pdf)
        if detected_year is None and filename:
            m_file = re.search(r"(?:^|\D)(20\d{2})(?:\D|$)", filename)
            if m_file:
                detected_year = cls._valid_year(int(m_file.group(1)))

        # Nivel 4: Año en la fecha/portada de la primera página del PDF
        if detected_year is None and first_page_text:
            detected_year = cls.extract_year_from_text(first_page_text)

        # Nivel 5: Año en la ruta URL (ej. /wp-content/uploads/2021/... o /actas-2018/)
        if detected_year is None and source_url:
            m_url = re.search(r"(?:^|\D)(20\d{2})(?:\D|$)", source_url)
            if m_url:
                detected_year = cls._valid_year(int(m_url.group(1)))

        combined_hint = f"{filename} {link_text}".lower()
        if "extraordinaria" in combined_hint or re.search(r"\bext\b", combined_hint):
            session_type = "Extraordinaria"
        elif "ordinaria" in combined_hint or re.search(r"\bord\b", combined_hint):
            session_type = "Ordinaria"
        elif "solemne" in combined_hint:
            session_type = "Solemne"
        else:
            session_type = "Consejo Divisional"

        return clean_title or filename, detected_year, session_type

    def _ocr_page(self, page: fitz.Page) -> str:
        if not self._ocr_available:
            return ""
        zoom = Config.OCR_DPI / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        gray = ImageOps.grayscale(img)
        enhanced = ImageOps.autocontrast(gray)
        text = pytesseract.image_to_string(enhanced, lang=Config.OCR_LANG)
        return text or ""

    def extract_pdf(self, file_path: str) -> Dict[str, Any]:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"No se encontró el archivo PDF: {file_path}")

        pages_data: List[Dict[str, Any]] = []
        native_pages = 0
        ocr_pages = 0

        with fitz.open(file_path) as doc:
            total_pages = len(doc)
            for idx, page in enumerate(doc, start=1):
                native_text = (page.get_text("text") or "").strip()
                method = "native"
                final_text = native_text

                if len(native_text) < Config.MIN_NATIVE_CHARS_PER_PAGE:
                    ocr_text = self._ocr_page(page).strip()
                    if len(ocr_text) > len(native_text):
                        final_text = (
                            f"{native_text}\n{ocr_text}".strip()
                            if native_text
                            else ocr_text
                        )
                        method = "ocr"

                if method == "ocr":
                    ocr_pages += 1
                else:
                    native_pages += 1

                normalized = normalize_text(final_text)
                bitmask = compute_36bit_mask(normalized)

                pages_data.append(
                    {
                        "page_number": idx,
                        "raw_text": final_text,
                        "normalized_text": normalized,
                        "bitmask": bitmask,
                        "extraction_method": method,
                    }
                )

        if ocr_pages == 0:
            doc_mode = "native"
        elif native_pages == 0:
            doc_mode = "ocr"
        else:
            doc_mode = "hybrid"

        return {
            "total_pages": total_pages,
            "extraction_mode": doc_mode,
            "pages": pages_data,
        }
