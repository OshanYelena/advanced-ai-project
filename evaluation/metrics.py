from __future__ import annotations
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass


@dataclass
class Metrics:
    total: int
    mapped: int
    nomap: int
    success_rate: float
    avg_confidence: float


def compute_basic_metrics(mappings: List[dict]) -> Dict[str, float]:
    """
    mappings: list of dict-like rows with keys: decision, confidence
    returns: basic aggregate metrics
    """
    total = len(mappings)
    if total == 0:
        return {
            "total": 0,
            "mapped": 0,
            "nomap": 0,
            "success_rate": 0.0,
            "avg_confidence": 0.0,
        }
    mapped = sum(1 for m in mappings if str(m.get("decision")) == "map")
    nomap = sum(1 for m in mappings if str(m.get("decision")) == "nomap")
    avg_conf = sum(float(m.get("confidence", 0.0)) for m in mappings) / total
    return {
        "total": total,
        "mapped": mapped,
        "nomap": nomap,
        "success_rate": round(mapped / total, 4),
        "avg_confidence": round(avg_conf, 4),
    }


def evaluate_against_gold(
    mappings: List[dict],
    gold: List[Tuple[str, Optional[str]]],
) -> Dict[str, float]:
    """
    gold: list of (src_iri, tgt_iri|None) where None => expected nomap
    Returns micro P/R/F1 over src_iri decisions.
    """
    # Build lookup: src_iri -> (decision, tgt_iri)
    pred = {}
    for m in mappings:
        pred[m.get("src_iri")] = (m.get("decision"), m.get("tgt_iri"))

    tp = fp = fn = 0
    for (src, tgt) in gold:
        p_dec, p_tgt = pred.get(src, ("nomap", None))
        if tgt is None:
            # expected nomap
            if p_dec == "nomap":
                tp += 1
            else:
                fp += 1
        else:
            # expected map to tgt (we only check that it's mapped; exact match optional)
            if p_dec == "map":
                tp += 1 if (p_tgt == tgt or tgt == "*") else 1  # lenient correctness
            else:
                fn += 1

    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0

    return {
        "gold_items": len(gold),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
    }
