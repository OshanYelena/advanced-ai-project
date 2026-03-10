from fastapi import FastAPI, Query, HTTPException
from typing import Dict, Any
from agents.parsers.ontology_parser import OntologyIndex

app = FastAPI(title="Agent A Service")
index = OntologyIndex(ontology_path="data/travel_accomodation.owl")

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "Agent A Service"}

@app.get("/terms")
def terms(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)) -> Dict[str, Any]:
    return {"total": len(index.terms), "items": index.terms[offset: offset + limit]}

@app.get("/term")
def term(iri: str) -> Dict[str, Any]:
    item = index.term_by_iri(iri)
    if not item:
        raise HTTPException(status_code=404, detail="IRI not found")
    return item

@app.get("/search")
def search(q: str) -> Dict[str, Any]:
    return {"query": q, "items": index.search(q)}
