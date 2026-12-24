"""Local keyword-based RAG over Noor Skin Clinic markdown documents (no stdout, no external libs)."""

import os
import re
import unicodedata
from pathlib import Path
from typing import Optional

DOCS_DIR = Path(__file__).resolve().parent / "clinic_docs"
MAX_CHUNK_CHARS = 900
MAX_QUERY_CHARS = 200

STOP_WORDS = {
    # English
    "the", "and", "for", "with", "what", "how", "can", "you", "your", "are",
    "please", "clinic", "noor", "skin", "this", "that", "from", "they", "will",
    "have", "has", "was", "were", "about", "here", "there", "does", "did",
    "much", "many", "when", "where", "which", "who", "should", "would", "could",
    "any", "all", "not", "but", "into", "out", "tell", "give", "need", "want",
    # Roman Urdu
    "hai", "hain", "kya", "ka", "ki", "ke", "ko", "mein", "main", "aap",
    "kar", "karun", "karna", "kaise", "kab", "kitni", "kitna", "kitne",
    "par", "aur", "se", "nahi", "kuch", "bhi", "mujhe", "mera", "meri",
    "mere", "hum", "aapka", "apna", "ho", "gaya", "gayi", "sakta", "sakti",
    "lagte", "lagti", "hoti", "hota", "hote", "kaun", "kahan", "available",
}


def _normalize(text: str) -> str:
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    return s.lower()


def _tokenize(text: str) -> list[str]:
    norm = _normalize(text)
    tokens = re.findall(r"[a-z0-9]+", norm)
    return [t for t in tokens if len(t) >= 3 and t not in STOP_WORDS]


def _is_safe_docs_folder(folder_path: Path) -> bool:
    """Reject clinic_docs_staff or path-escape attempts."""
    parts = [p.lower() for p in folder_path.parts]
    if "clinic_docs_staff" in parts:
        return False
    if ".." in folder_path.parts:
        return False
    return True


def load_chunks(folder: Optional[str | Path] = None) -> list[dict]:
    """Load markdown chunks split at '## ' headings from clinic_docs only."""
    if folder is None:
        env_dir = os.environ.get("CLINIC_DOCS_DIR", "").strip()
        if env_dir:
            if ".." in env_dir or "clinic_docs_staff" in env_dir.lower():
                return []
            folder_path = Path(env_dir)
        else:
            folder_path = DOCS_DIR
    else:
        raw = str(folder)
        if ".." in raw or "clinic_docs_staff" in raw.lower():
            return []
        folder_path = Path(raw)

    if not _is_safe_docs_folder(folder_path):
        return []

    try:
        resolved_dir = folder_path.resolve()
    except Exception:
        return []

    if not resolved_dir.exists() or not resolved_dir.is_dir():
        return []
    if resolved_dir.name.lower() == "clinic_docs_staff":
        return []

    chunks: list[dict] = []
    for path in sorted(resolved_dir.iterdir(), key=lambda p: p.name):
        if path.suffix.lower() != ".md":
            continue
        if path.is_symlink():
            continue
        try:
            resolved_file = path.resolve()
            if resolved_file.parent != resolved_dir or not resolved_file.is_file():
                continue
            content = resolved_file.read_text(encoding="utf-8")
        except Exception:
            continue

        lines = content.splitlines()
        title = path.stem
        for ln in lines:
            if ln.startswith("# "):
                title = ln[2:].strip()
                break

        # Split at '## ' headings
        sections = re.split(r"(?m)^## ", content)
        for idx, sec in enumerate(sections):
            if idx == 0:
                # Header before the first '## ' heading
                continue
            sec_lines = sec.splitlines()
            heading = sec_lines[0].strip() if sec_lines else ""
            body = "\n".join(sec_lines[1:]).strip()
            full_text = f"{heading}\n{body}".strip()
            if len(full_text) > MAX_CHUNK_CHARS:
                full_text = full_text[:MAX_CHUNK_CHARS - 3].rstrip() + "..."
            chunks.append({
                "title": title,
                "heading": heading,
                "text": full_text,
                "file": path.name,
            })
    return chunks


def keyword_search(query: str, chunks: list[dict], top: int = 3) -> list[dict]:
    """Score chunks by query token matches (3x in heading or 'Also asked as', plus prefix bonus)."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []

    scored: list[tuple[float, dict]] = []
    for ch in chunks:
        heading_and_aka = [ch.get("heading", "")]
        for ln in ch.get("text", "").splitlines():
            if ln.lower().startswith("also asked as:"):
                heading_and_aka.append(ln)
        boost_tokens = set(_tokenize(" ".join(heading_and_aka)))
        all_tokens = set(_tokenize(ch.get("text", "")))
        title_tokens = set(_tokenize(ch.get("title", "")))
        combined_tokens = all_tokens | title_tokens

        score = 0.0
        for qt in q_tokens:
            if qt in boost_tokens:
                score += 3.0
            elif qt in combined_tokens:
                score += 1.0
            else:
                # Prefix match bonus (e.g. fee <-> fees, timing <-> timings)
                if any(ct.startswith(qt) or qt.startswith(ct) for ct in boost_tokens if len(ct) >= 3):
                    score += 2.0
                elif any(ct.startswith(qt) or qt.startswith(ct) for ct in combined_tokens if len(ct) >= 3):
                    score += 0.5

        if score > 0:
            scored.append((score, ch))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:top]]


# TOOL: Search public clinic markdown documents by keywords and return fenced title, heading, and text pieces.
def search_clinic_docs(query: str) -> dict:
    """Search Noor Skin Clinic documents for clinic hours, doctors, fees, booking rules, and location.

    When to use: for general clinic questions (timings, doctors, fees, payment methods, what to bring,
    cancellation/late rules, location, phone, or what this chat can do).
    When NOT to use: never use for live slot availability or booking actions (use find_free_slots/book_slot),
    or for medical advice/diagnosis.
    Inputs: query (short keywords in English, e.g. 'fee consultation' or 'timing open').
    Returns: dict with success, count, and matching pieces (title, heading, text) without file names.
    """
    import guards

    raw_query = str(query or "").strip()
    if not raw_query:
        return {"success": False, "error": "Query cannot be empty."}
    if ".." in raw_query or "clinic_docs_staff" in raw_query.lower():
        return {"success": True, "count": 0, "pieces": [], "message": "No matching information found."}

    capped_query = raw_query[:MAX_QUERY_CHARS]
    chunks = load_chunks()
    hits = keyword_search(capped_query, chunks, top=3)
    if not hits:
        return {
            "success": True,
            "count": 0,
            "pieces": [],
            "message": "No matching information found.",
        }

    pieces = []
    for h in hits:
        safe_text = guards.fence_doc_text(h["text"])
        pieces.append({
            "title": h["title"],
            "heading": h["heading"],
            "text": safe_text,
        })
    return {
        "success": True,
        "count": len(pieces),
        "pieces": pieces,
    }
