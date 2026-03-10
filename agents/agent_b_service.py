from fastapi import FastAPI, Query, HTTPException
from typing import Dict, Any, List
from agents.parsers.ontology_parser import OntologyIndex

# optional: fuzzy matching
try:
    from rapidfuzz import process, fuzz
except ImportError:
    process = None
    fuzz = None

app = FastAPI(title="Agent B Service")
index = OntologyIndex(ontology_path="data/travel_booking.owl")

def _normalize(s: str) -> str:
    return (s or "").strip().lower()

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "Agent B Service"}

@app.get("/terms")
def terms(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0)
) -> Dict[str, Any]:
    return {"total": len(index.terms), "items": index.terms[offset: offset + limit]}

@app.get("/term")
def term(iri: str) -> Dict[str, Any]:
    item = index.term_by_iri(iri)
    if not item:
        raise HTTPException(status_code=404, detail="IRI not found")
    return item

@app.get("/search")
def search(q: str, limit: int = Query(10, ge=1, le=50)) -> Dict[str, Any]:
    """Case-insensitive + fuzzy search across label/comment/synonyms."""
    query = _normalize(q)
    if not query:
        return {"query": q, "items": []}

    hits: List[Dict[str, Any]] = []

    # 1. Exact/substring search on label/comment/synonyms
    for t in index.terms:
        lab = _normalize(t.get("label", ""))
        com = _normalize(t.get("comment", ""))
        syns = [_normalize(s) for s in t.get("synonyms", [])] if "synonyms" in t else []
        if query in lab or query in com or any(query in s for s in syns):
            hits.append(t)
            if len(hits) >= limit:
                return {"query": q, "items": hits}

    # 2. Fuzzy fallback (if rapidfuzz is available)
    if not hits and process and fuzz:
        labels = {t.get("label", ""): t for t in index.terms if t.get("label")}
        if labels:
            scored = process.extract(
                query, list(labels.keys()),
                scorer=fuzz.token_set_ratio, limit=limit
            )
            for cand, score, _ in scored:
                if score >= 70:  # threshold
                    hits.append(labels[cand])

    return {"query": q, "items": hits[:limit]}