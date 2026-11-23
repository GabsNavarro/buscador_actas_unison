"""
Helper de procesamiento lingüístico, normalización, fragmentación y cálculo
de similitud difusa con la biblioteca Levenshtein.
"""

import re
import unicodedata
import Levenshtein
from markupsafe import escape, Markup
from errors.handlers import track_500


@track_500
def normalize_text(text: str) -> str:
    """
    Normaliza una cadena para comparaciones tolerantes a errores:
    1. Convierte a minúsculas.
    2. Elimina tildes y diacríticos (ej. 'Ingeniería' -> 'ingenieria').
    3. Sustituye signos de puntuación por espacios y colapsa espacios múltiples.

    Parámetros:
        text (str): Texto original.

    Retorna:
        str: Texto normalizado listo para comparar con Levenshtein.
    """
    if not text:
        return ""
    lowered = text.lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    alphanumeric_only = re.sub(r"[^a-z0-9\s]", " ", without_accents)
    return re.sub(r"\s+", " ", alphanumeric_only).strip()


@track_500
def split_into_chunks(page_text: str, target_words: int = 55, overlap_words: int = 10) -> list[str]:
    """
    Divide el texto de una página en fragmentos contextuales con traslape.
    Respeta párrafos naturales cuando existen y subdivide bloques largos para evitar
    que la longitud diluya la puntuación de Levenshtein.

    Parámetros:
        page_text (str): Texto completo extraído de una página PDF.
        target_words (int): Cantidad aproximada de palabras por fragmento.
        overlap_words (int): Palabras compartidas entre ventanas consecutivas.

    Retorna:
        list[str]: Lista de fragmentos con texto original limpio.
    """
    if not page_text or not page_text.strip():
        return []

    raw_paragraphs = [
        re.sub(r"\s+", " ", p).strip()
        for p in re.split(r"\n\s*\n", page_text)
        if p.strip()
    ]

    chunks = []
    for paragraph in raw_paragraphs:
        words = paragraph.split()
        if len(words) <= target_words + 15:
            if len(words) >= 4:
                chunks.append(paragraph)
            continue

        step = max(1, target_words - overlap_words)
        for start in range(0, len(words), step):
            segment = " ".join(words[start : start + target_words])
            if len(segment.split()) >= 4:
                chunks.append(segment)
            if start + target_words >= len(words):
                break

    return chunks


@track_500
def compute_fragment_similarity(query_norm: str, fragment_norm: str) -> tuple[float, int, int]:
    """
    Calcula la similitud entre una consulta normalizada y un fragmento indexado
    utilizando Levenshtein.ratio() sobre ventanas deslizantes de palabras.

    Criterio matemático:
        - Si la consulta tiene N palabras, se deslizan ventanas de tamaño N sobre
          el fragmento para evitar penalizar el texto circundante.
        - También se evalúa el promedio de mejor coincidencia por token individual
          (ponderado al 0.85) para capturar términos separados dentro del mismo párrafo.

    Parámetros:
        query_norm (str): Consulta del usuario ya normalizada.
        fragment_norm (str): Fragmento del documento ya normalizado.

    Retorna:
        tuple[float, int, int]: (puntuacion_0_a_1, indice_palabra_inicio, indice_palabra_fin)
    """
    if not query_norm or not fragment_norm:
        return 0.0, 0, 0

    q_words = query_norm.split()
    f_words = fragment_norm.split()
    q_len = len(q_words)
    f_len = len(f_words)

    if f_len <= q_len:
        ratio = Levenshtein.ratio(query_norm, fragment_norm)
        return round(ratio, 4), 0, f_len

    best_window_score = 0.0
    best_start = 0
    best_end = q_len

    for idx in range(0, f_len - q_len + 1):
        window_str = " ".join(f_words[idx : idx + q_len])
        score = Levenshtein.ratio(query_norm, window_str)
        if score > best_window_score:
            best_window_score = score
            best_start = idx
            best_end = idx + q_len
            if best_window_score >= 0.99:
                break

    token_scores = []
    first_match_idx = best_start
    for q_idx, q_tok in enumerate(q_words):
        best_tok = 0.0
        for f_idx, f_tok in enumerate(f_words):
            if abs(len(q_tok) - len(f_tok)) > max(3, len(q_tok) // 2):
                continue
            tok_ratio = Levenshtein.ratio(q_tok, f_tok)
            if tok_ratio > best_tok:
                best_tok = tok_ratio
                if q_idx == 0 and best_window_score < 0.65:
                    first_match_idx = f_idx
        token_scores.append(best_tok)

    avg_token_score = (sum(token_scores) / len(token_scores)) * 0.85 if token_scores else 0.0

    if avg_token_score > best_window_score:
        return (
            round(avg_token_score, 4),
            first_match_idx,
            min(f_len, first_match_idx + q_len),
        )

    return round(best_window_score, 4), best_start, best_end


@track_500
def build_highlighted_snippet(
    original_text: str,
    match_start_word: int,
    match_end_word: int,
    context_radius: int = 12
) -> Markup:
    """
    Construye un fragmento HTML seguro resaltando con <mark> la sección coincidente
    y preservando palabras de contexto antes y después.

    Parámetros:
        original_text (str): Texto original sin modificar del acta.
        match_start_word (int): Índice inicial de palabra coincidente.
        match_end_word (int): Índice final de palabra coincidente.
        context_radius (int): Palabras extra de contexto a izquierda y derecha.

    Retorna:
        Markup: Fragmento HTML seguro listo para renderizar en Jinja2.
    """
    words = original_text.split()
    if not words:
        return Markup("")

    total = len(words)
    start_ctx = max(0, match_start_word - context_radius)
    end_ctx = min(total, match_end_word + context_radius)

    prefix_dots = "... " if start_ctx > 0 else ""
    suffix_dots = " ..." if end_ctx < total else ""

    before = escape(" ".join(words[start_ctx:match_start_word]))
    matched = escape(" ".join(words[match_start_word:match_end_word]))
    after = escape(" ".join(words[match_end_word:end_ctx]))

    parts = [prefix_dots]
    if before:
        parts.append(f"{before} ")
    if matched:
        parts.append(f"<mark>{matched}</mark>")
    if after:
        parts.append(f" {after}")
    parts.append(suffix_dots)

    return Markup("".join(parts))
