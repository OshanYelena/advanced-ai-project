# --- add near the top ---
import re
from rdflib import Graph, RDF, RDFS, OWL, URIRef, Literal, Namespace

SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
OIO  = Namespace("http://www.geneontology.org/formats/oboInOwl#")

def _label_from_iri(iri: str) -> str:
    """Derive a human-ish label from an IRI fragment."""
    frag = iri.rsplit("#", 1)[-1] if "#" in iri else iri.rstrip("/").rsplit("/", 1)[-1]
    frag = frag.replace("_", " ").replace("-", " ").strip()
    # optional: split CamelCase -> "Hotel Room" (keeps acronyms okay-ish)
    frag = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", frag)
    return frag or iri

def _norm(s: str) -> str:
    return (s or "").strip().lower()

class OntologyIndex:
    def __init__(self, ontology_path: str):
        self.g = Graph()
        self.g.parse(ontology_path)
        self.terms = self._load_terms()

    def _first_literal(self, subject: URIRef, *preds) -> str:
        for p in preds:
            for o in self.g.objects(subject, p):
                if isinstance(o, Literal):
                    return str(o)
        return ""

    def _all_literals(self, subject: URIRef, *preds) -> list[str]:
        vals = []
        for p in preds:
            for o in self.g.objects(subject, p):
                if isinstance(o, Literal):
                    vals.append(str(o))
        return vals

    def _parents(self, subject: URIRef) -> list[str]:
        ps = []
        for o in self.g.objects(subject, RDFS.subClassOf):
            if isinstance(o, URIRef):
                ps.append(str(o))
        return ps

    def _children(self, subject: URIRef) -> list[str]:
        cs = []
        for s in self.g.subjects(RDFS.subClassOf, subject):
            if isinstance(s, URIRef):
                cs.append(str(s))
        return cs

    def _load_terms(self) -> list[dict]:
        terms = []
        for s in self.g.subjects(RDF.type, OWL.Class):
            if not isinstance(s, URIRef):
                continue
            iri = str(s)
            # Prefer rdfs:label; fallback to IRI fragment
            label = self._first_literal(s, RDFS.label)
            if not label:
                label = _label_from_iri(iri)

            comment = self._first_literal(s, RDFS.comment)
            synonyms = self._all_literals(s, SKOS.altLabel, OIO.hasExactSynonym, OIO.hasRelatedSynonym)

            item = {
                "iri": iri,
                "label": label,
                "comment": comment,
                "synonyms": synonyms,
                "parents": self._parents(s),
                "children": self._children(s),
            }
            terms.append(item)
        # (optional) sort for consistent paging
        terms.sort(key=lambda t: _norm(t["label"]))
        return terms

    def term_by_iri(self, iri: str) -> dict | None:
        for t in self.terms:
            if t["iri"] == iri:
                return t
        return None

    def search(self, q: str, limit: int = 10) -> list[dict]:
        query = _norm(q)
        if not query:
            return []
        hits = []
        for t in self.terms:
            lab = _norm(t.get("label", ""))
            com = _norm(t.get("comment", ""))
            syns = [_norm(s) for s in t.get("synonyms", [])]
            if query in lab or query in com or any(query in s for s in syns):
                hits.append(t)
                if len(hits) >= limit:
                    break
        # fuzzy fallback if you like (requires rapidfuzz)
        if not hits:
            try:
                from rapidfuzz import process, fuzz
                labels = {t["label"]: t for t in self.terms if t.get("label")}
                scored = process.extract(query, list(labels.keys()), scorer=fuzz.token_set_ratio, limit=limit)
                for cand, score, _ in scored:
                    if score >= 70:
                        hits.append(labels[cand])
            except Exception:
                pass
        return hits[:limit]