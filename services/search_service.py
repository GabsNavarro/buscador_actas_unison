import re
import unicodedata
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
from rapidfuzz import fuzz

from config import Config
from database.db import get_all_indexed_pages

_ALPHABET_36 = "abcdefghijklmnopqrstuvwxyz0123456789"
_CHAR_TO_BIT = {ch: (1 << idx) for idx, ch in enumerate(_ALPHABET_36)}


@lru_cache(maxsize=16384)
def normalize_text(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(
        ch for ch in decomposed if unicodedata.category(ch) != "Mn"
    )
    cleaned = re.sub(r"[^a-z0-9\s]", " ", stripped)
    return re.sub(r"\s+", " ", cleaned).strip()


@lru_cache(maxsize=32768)
def compute_36bit_mask(token_or_text: str) -> int:
    mask = 0
    for ch in token_or_text:
        bit = _CHAR_TO_BIT.get(ch)
        if bit:
            mask |= bit
    return mask


@lru_cache(maxsize=65536)
def cached_token_similarity(query_token: str, candidate_token: str) -> float:
    if query_token == candidate_token:
        return 100.0
    return float(fuzz.ratio(query_token, candidate_token))


def clear_search_caches() -> None:
    normalize_text.cache_clear()
    compute_36bit_mask.cache_clear()
    cached_token_similarity.cache_clear()


class FuzzySearchService:
    @staticmethod
    def _tokenize_query(normalized_query: str) -> List[str]:
        tokens = [t for t in normalized_query.split() if len(t) >= 2]
        seen = set()
        unique_tokens: List[str] = []
        for tok in tokens:
            if tok not in seen:
                seen.add(tok)
                unique_tokens.append(tok)
        return unique_tokens

    @staticmethod
    def _build_snippet(
        raw_text: str, query_tokens: List[str], window: int = 240
    ) -> Tuple[str, List[str]]:
        if not raw_text:
            return "(Página sin texto legible)", []

        clean_raw = re.sub(r"\s+", " ", raw_text).strip()
        norm_raw = normalize_text(clean_raw)

        matched_terms: List[str] = []
        first_pos = -1

        for tok in query_tokens:
            idx = norm_raw.find(tok)
            if idx != -1:
                matched_terms.append(tok)
                if first_pos == -1 or idx < first_pos:
                    first_pos = idx

        if first_pos == -1:
            raw_words = clean_raw.split()
            best_word_idx = 0
            best_score = 0.0
            for i, word in enumerate(raw_words):
                norm_w = normalize_text(word)
                if not norm_w:
                    continue
                w_mask = compute_36bit_mask(norm_w)
                for tok in query_tokens:
                    q_mask = compute_36bit_mask(tok)
                    if (q_mask ^ w_mask).bit_count() > Config.MAX_BITMASK_DIFF + 2:
                        continue
                    score = cached_token_similarity(tok, norm_w)
                    if score > best_score:
                        best_score = score
                        best_word_idx = i
                        if score >= Config.FUZZY_THRESHOLD and word not in matched_terms:
                            matched_terms.append(word)

            approx_char = len(" ".join(raw_words[:best_word_idx]))
            first_pos = approx_char

        start = max(0, first_pos - window // 2)
        end = min(len(clean_raw), start + window)
        snippet = clean_raw[start:end].strip()
        if start > 0:
            snippet = "..." + snippet
        if end < len(clean_raw):
            snippet = snippet + "..."

        return snippet, matched_terms

    def search(
        self,
        query: str,
        year: Optional[int] = None,
        extraction_mode: Optional[str] = None,
        limit: int = Config.DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> Dict[str, Any]:
        if not query or not query.strip():
            raise ValueError("Ingresa un término o frase para buscar en las actas.")

        raw_query = query.strip()
        if len(raw_query) > Config.MAX_QUERY_LENGTH:
            raise ValueError(
                f"La consulta excede el límite máximo de {Config.MAX_QUERY_LENGTH} caracteres "
                f"(actual: {len(raw_query)})."
            )

        norm_query = normalize_text(raw_query)
        if len(norm_query) < Config.MIN_QUERY_LENGTH:
            raise ValueError(
                f"La consulta debe contener al menos {Config.MIN_QUERY_LENGTH} caracteres alfanuméricos."
            )

        query_tokens = self._tokenize_query(norm_query)
        if not query_tokens:
            query_tokens = [norm_query]

        token_masks = [(tok, compute_36bit_mask(tok)) for tok in query_tokens]
        pages = get_all_indexed_pages(year=year, extraction_mode=extraction_mode)

        scored_results: List[Dict[str, Any]] = []

        for page in pages:
            page_mask = int(page["bitmask"] or 0)
            page_norm = page["normalized_text"] or ""
            if not page_norm:
                continue

            possible_page = False
            for _, q_mask in token_masks:
                missing_bits = (q_mask & ~page_mask).bit_count()
                if missing_bits <= 2:
                    possible_page = True
                    break

            if not possible_page:
                continue

            page_words = set(page_norm.split())
            word_masks = [(w, compute_36bit_mask(w)) for w in page_words]

            matched_tokens = 0
            total_token_score = 0.0

            for q_tok, q_mask in token_masks:
                if q_tok in page_words or q_tok in page_norm:
                    matched_tokens += 1
                    total_token_score += 100.0
                    continue

                best_tok_score = 0.0
                q_len = len(q_tok)
                for cand_word, cand_mask in word_masks:
                    if abs(len(cand_word) - q_len) > 3:
                        continue
                    if (q_mask ^ cand_mask).bit_count() > Config.MAX_BITMASK_DIFF:
                        continue
                    sim = cached_token_similarity(q_tok, cand_word)
                    if sim > best_tok_score:
                        best_tok_score = sim
                        if sim >= 96.0:
                            break

                if best_tok_score >= Config.FUZZY_THRESHOLD:
                    matched_tokens += 1
                    total_token_score += best_tok_score

            if matched_tokens == 0:
                continue

            coverage = matched_tokens / len(query_tokens)
            avg_sim = total_token_score / len(query_tokens)
            phrase_bonus = 18.0 if (len(query_tokens) > 1 and norm_query in page_norm) else 0.0
            final_score = min(100.0, round((avg_sim * 0.75) + (coverage * 25.0) + phrase_bonus, 1))

            if final_score < 45.0:
                continue

            snippet, matched_terms = self._build_snippet(page["raw_text"], query_tokens)

            scored_results.append(
                {
                    "acta_id": page["acta_id"],
                    "filename": page["filename"],
                    "title": page["title"],
                    "year": page["year"],
                    "session_type": page["session_type"],
                    "page_number": page["page_number"],
                    "total_pages": page["total_pages"],
                    "extraction_method": page["extraction_method"],
                    "acta_extraction_mode": page["acta_extraction_mode"],
                    "score": final_score,
                    "matched_tokens": matched_tokens,
                    "total_query_tokens": len(query_tokens),
                    "matched_terms": matched_terms,
                    "snippet": snippet,
                    "pdf_url": f"/pdf/{page['filename']}#page={page['page_number']}",
                    "source_url": page["source_url"],
                }
            )

        scored_results.sort(
            key=lambda r: (r["score"], r["year"] or 0, -r["page_number"]),
            reverse=True,
        )

        total_matches = len(scored_results)
        paginated = scored_results[offset : offset + limit]

        return {
            "query": raw_query,
            "normalized_query": norm_query,
            "token_count": len(query_tokens),
            "total_matches": total_matches,
            "limit": limit,
            "offset": offset,
            "results": paginated,
        }
