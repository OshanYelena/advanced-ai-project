from __future__ import annotations
from typing import Dict, Any, Optional, List
from fastapi import FastAPI, HTTPException
import httpx, os, json, logging
from controller.reasoners import run_react, run_rewoo
from evaluation.metrics import compute_basic_metrics, evaluate_against_gold

# Optional .env loader
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

from llm.gateway import LLMGateway
from store.dao import (
    init_db, save_mapping, save_session_log, list_mappings, list_sessions,
    get_session, list_all_mappings
)
from store.models import Mapping
from controller.protocols import Policy, NegotiationRequest, NegotiationResponse, Turn, TraceStep

logger = logging.getLogger("negotiate")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

AGENT_A_URL = os.getenv("AGENT_A_URL", "http://localhost:8001")
AGENT_B_URL = os.getenv("AGENT_B_URL", "http://localhost:8002")
SC_N = int(os.getenv("SC_N", "3"))

app = FastAPI(title="Negotiation Hub (Multi-Turn + SC + Trace)")
init_db()
llm = LLMGateway(model=os.getenv("NEGOTIATE_MODEL", "gemini-1.5-flash"))

# ---- prompt helpers ----
def _read_prompt(path: str, fallback: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return fallback

PROPOSE_PROMPT = _read_prompt(
    "prompts/propose_v2.md",
    "You are Agent-A proposing an alignment for the given source/target. "
    "Return JSON: {decision: [agree|reject|uncertain], confidence: 0..1, reasons: string}",
)
EVALUATE_PROMPT = _read_prompt(
    "prompts/evaluate_v2.md",
    "You are Agent-B evaluating Agent-A's proposal. "
    "Return JSON: {decision: [agree|reject|counter], confidence: 0..1, reasons: string, counter_iri?: string}",
)
MEDIATE_PROMPT = _read_prompt(
    "prompts/mediate_v2.md",
    "You are a neutral mediator. Decide final mapping based on dialogue summary. "
    "Return JSON: {decision: [map|nomap], confidence: 0..1, reasons: string}",
)

REACT_PROMPT = _read_prompt("prompts/react_negotiator.md",
                            "You are a ReAct negotiator. See tools and format in the system text above.")
REWOO_PLAN_PROMPT = _read_prompt("prompts/rewoo_planner.md", '{"plan":[]}')
REWOO_AGG_PROMPT  = _read_prompt("prompts/rewoo_aggregator.md",
                                 '{"decision":"uncertain","confidence":0.4,"reasons":"fallback"}')


def _pack(src: Dict[str, Any], tgt: Dict[str, Any]) -> str:
    return json.dumps({
        "src_label": src.get("label"),
        "src_iri": src.get("iri"),
        "src_comment": src.get("comment"),
        "src_parents": src.get("parents", []),
        "src_children": src.get("children", []),

        "tgt_label": tgt.get("label"),
        "tgt_iri": tgt.get("iri"),
        "tgt_comment": tgt.get("comment"),
        "tgt_parents": tgt.get("parents", []),
        "tgt_children": tgt.get("children", []),
    })

def _summarize_transcript(transcript: List[Turn]) -> str:
    bits = []
    for t in transcript[-10:]:
        bits.append(f"{t.role.upper()}: {json.dumps(t.content, ensure_ascii=False)}")
    return "\n".join(bits)

@app.get("/health")
def health() -> Dict[str, str]:
    return {
        "status": "ok",
        "service": "Negotiation Hub",
        "stage": "week3-multiturn-sc-trace",
        "llm_live": str(getattr(llm, "live", False)),
        "model": llm.model,
        "sc_n": str(SC_N),
    }

@app.get("/mappings")
def get_mappings(limit: int = 50) -> List[Dict[str, Any]]:
    rows = list_mappings(limit=limit)
    return [
        {
            "id": m.id,
            "src_iri": m.src_iri,
            "tgt_iri": m.tgt_iri,
            "decision": m.decision,
            "confidence": m.confidence,
            "created_at": str(m.created_at),
        }
        for m in rows
    ]

@app.get("/sessions")
def get_sessions(limit: int = 20) -> List[Dict[str, Any]]:
    rows = list_sessions(limit=limit)
    return [{"id": s.id, "src_iri": s.src_iri, "created_at": str(s.created_at)} for s in rows]

@app.get("/session/{session_id}")
def get_session_api(session_id: int) -> Dict[str, Any]:
    row = get_session(session_id)
    if not row:
        raise HTTPException(404, "Session not found")
    try:
        transcript = json.loads(row.transcript)
    except Exception:
        transcript = []
    return {"id": row.id, "src_iri": row.src_iri, "transcript": transcript, "created_at": str(row.created_at)}

@app.post("/batch_negotiate_multiturn")
def batch_negotiate_multiturn(items: List[NegotiationRequest]) -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    for req in items:
        try:
            res: NegotiationResponse = negotiate_multiturn(req)
            results.append(res.model_dump())
        except HTTPException as e:
            results.append({"error": True, "src_iri": req.src_iri, "status": e.status_code, "detail": e.detail})
        except Exception as e:
            results.append({"error": True, "src_iri": req.src_iri, "status": 500, "detail": str(e)})
    return {"count": len(results), "items": results}

@app.get("/metrics")
def get_metrics() -> Dict[str, Any]:
    rows = list_all_mappings()
    mappings = [
        {
            "src_iri": r.src_iri,
            "tgt_iri": r.tgt_iri,
            "decision": r.decision,
            "confidence": r.confidence,
            "created_at": str(r.created_at),
        } for r in rows
    ]
    basic = compute_basic_metrics(mappings)

    gold_file = os.getenv("GOLDSET_JSON")
    gold_pairs: List = []
    if gold_file and os.path.exists(gold_file):
        try:
            from pathlib import Path
            raw = json.loads(Path(gold_file).read_text())
            if isinstance(raw, list):
                for item in raw:
                    gold_pairs.append((item.get("src_iri"), item.get("tgt_iri")))
        except Exception:
            pass

    gold_eval = evaluate_against_gold(mappings, gold_pairs) if gold_pairs else None
    return {"basic": basic, "gold": gold_eval, "n_mappings": len(mappings)}

# ---- trace helper ----
def _make_step(
    step: str,
    role: str,
    src: Dict[str, Any],
    tgt: Dict[str, Any],
    payload_json: str,
    samples: List[Dict[str, Any]],
    vote: Dict[str, Any],
    note: Optional[str] = None,
) -> TraceStep:
    return TraceStep(
        step=step, role=role,
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": tgt.get("iri"), "label": tgt.get("label")} if tgt else {},
        payload=json.loads(payload_json) if payload_json else {},
        samples=samples,
        vote=vote,
        note=note,
    )

@app.post("/negotiate_multiturn", response_model=NegotiationResponse)
def negotiate_multiturn(req: NegotiationRequest) -> NegotiationResponse:
    """Multi-turn flow with self-consistency: propose -> evaluate/counter -> (optional) re-propose -> mediate -> finalize."""
    policy: Policy = req.policy
    transcript: List[Turn] = []
    trace: List[TraceStep] = []

    # fetch src + candidates
    with httpx.Client(timeout=15) as client:
        r = client.get(f"{AGENT_A_URL}/term", params={"iri": req.src_iri})
        if r.status_code != 200:
            raise HTTPException(404, "src_iri not found at Agent A")
        src = r.json()

        query = req.candidate_query or src.get("label", "") or ""
        rb = client.get(f"{AGENT_B_URL}/search", params={"q": query})
        if rb.status_code != 200:
            raise HTTPException(502, "Agent B search failed")
        cands = rb.json().get("items", [])
        if not cands:
            raise HTTPException(404, "No candidates in Agent B for the query")
        cands = cands[: max(1, policy.candidate_limit)]

    agreed_tgt: Optional[Dict[str, Any]] = None
    reasons: str = "no-decision"
    conf: float = 0.0

    for turn_idx, tgt in enumerate(cands, start=1):
        # PROPOSE
        payload = _pack(src, tgt)
        prop_samples = llm.generate_json_n(PROPOSE_PROMPT, payload, n=SC_N)
        out_prop = llm.aggregate_votes(prop_samples)
        transcript.append(Turn(role="agent_a", content={"samples": [dict(s) for s in prop_samples], "vote": out_prop}))
        trace.append(_make_step("propose", "agent_a", src, tgt, payload, [dict(s) for s in prop_samples], dict(out_prop)))

        if out_prop.get("decision") == "agree" and float(out_prop.get("confidence", 0)) >= policy.min_confidence:
            agreed_tgt = tgt
            reasons = out_prop.get("reasons", "propose-accept")
            conf = float(out_prop.get("confidence", 0))
            break

        # EVALUATE
        eval_payload = json.dumps({"propose_result": dict(out_prop), "context": json.loads(payload)})
        eval_samples = llm.generate_json_n(EVALUATE_PROMPT, eval_payload, n=SC_N)
        out_eval = llm.aggregate_votes(eval_samples)
        transcript.append(Turn(role="agent_b", content={"samples": [dict(s) for s in eval_samples], "vote": out_eval}))
        trace.append(_make_step("evaluate", "agent_b", src, tgt, eval_payload, [dict(s) for s in eval_samples], dict(out_eval)))

        if out_eval.get("decision") == "agree" and float(out_eval.get("confidence", 0)) >= policy.min_confidence:
            agreed_tgt = tgt
            reasons = out_eval.get("reasons", "evaluate-accept")
            conf = float(out_eval.get("confidence", 0))
            break

        # COUNTER → RE-PROPOSE (optional)
        counter_iri = out_eval.get("counter_iri")
        if out_eval.get("decision") == "counter" and counter_iri:
            with httpx.Client(timeout=10) as client:
                rct = client.get(f"{AGENT_B_URL}/term", params={"iri": counter_iri})
                if rct.status_code == 200:
                    tgt2 = rct.json()
                    re_payload = _pack(src, tgt2)
                    prop_samples2 = llm.generate_json_n(PROPOSE_PROMPT, re_payload, n=SC_N)
                    out_prop2 = llm.aggregate_votes(prop_samples2)
                    transcript.append(Turn(role="agent_a", content={"samples": [dict(s) for s in prop_samples2], "vote": out_prop2}))
                    trace.append(_make_step("re-propose", "agent_a", src, tgt2, re_payload, [dict(s) for s in prop_samples2], dict(out_prop2), note="counter_iri applied"))

                    if out_prop2.get("decision") == "agree" and float(out_prop2.get("confidence", 0)) >= policy.min_confidence:
                        agreed_tgt = tgt2
                        reasons = out_prop2.get("reasons", "re-propose-accept")
                        conf = float(out_prop2.get("confidence", 0))
                        break

        if turn_idx >= policy.max_turns:
            break

    # MEDIATE (optional)
    if agreed_tgt is None and policy.enable_mediator:
        summary = _summarize_transcript(transcript)
        med_payload = json.dumps({"summary": summary})
        med_samples = llm.generate_json_n(MEDIATE_PROMPT, med_payload, n=SC_N)
        out_med = llm.aggregate_votes(med_samples)
        transcript.append(Turn(role="mediator", content={"samples": [dict(s) for s in med_samples], "vote": out_med}))
        trace.append(_make_step("mediate", "mediator", src, cands[0], med_payload, [dict(s) for s in med_samples], dict(out_med)))

        if out_med.get("decision") == "map":
            agreed_tgt = cands[0]
            conf = float(out_med.get("confidence", 0))
            reasons = out_med.get("reasons", "mediator-map")
        else:
            conf = float(out_med.get("confidence", 0))
            reasons = out_med.get("reasons", "mediator-nomap")

    # FINALIZE
    final_step = TraceStep(
        step="finalize",
        role="mediator",
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": (agreed_tgt or {}).get("iri"), "label": (agreed_tgt or {}).get("label")} if agreed_tgt else {},
        payload={},
        samples=[],
        vote={"decision": "map" if agreed_tgt else "nomap", "confidence": conf, "reasons": reasons},
        note="final result",
    )
    trace.append(final_step)

    # persist
    session = save_session_log(src_iri=src.get("iri"), transcript=[t.model_dump() for t in transcript])

    if agreed_tgt is None:
        mapping = Mapping(src_iri=src.get("iri"), tgt_iri=None, decision="nomap", confidence=conf, reasons=reasons, model=llm.model)
    else:
        mapping = Mapping(src_iri=src.get("iri"), tgt_iri=agreed_tgt.get("iri"), decision="map", confidence=conf, reasons=reasons, model=llm.model)
    mapping = save_mapping(mapping)

    return NegotiationResponse(
        mapping_id=mapping.id,
        decision=mapping.decision,  # type: ignore
        confidence=mapping.confidence,
        reasons=mapping.reasons or "",
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": (agreed_tgt or {}).get("iri"), "label": (agreed_tgt or {}).get("label")},
        session_id=session.id,
        trace=trace,
    )

from pydantic import BaseModel

class PairRequest(BaseModel):
    src_query: str
    tgt_query: str
    policy: Optional[Policy] = None
    match_mode: str = "best"  # "best" or "exact" (case-insensitive exact label)

def _resolve_term(base_url: str, query: str, mode: str = "best") -> Dict[str, Any]:
    """Search an agent and pick a single term by label (exact) or top (best)."""
    with httpx.Client(timeout=15) as client:
        r = client.get(f"{base_url}/search", params={"q": query})
        r.raise_for_status()
        items = r.json().get("items", [])
        if not items:
            raise HTTPException(404, f"No results for '{query}' at {base_url}")
        if mode.lower() == "exact":
            # pick item whose label equals query (case-insensitive)
            q = query.strip().lower()
            exact = [it for it in items if str(it.get("label","")).strip().lower() == q]
            if not exact:
                raise HTTPException(404, f"No exact match for '{query}' at {base_url}")
            chosen = exact[0]
        else:
            chosen = items[0]
        # fetch full term (to include parents/children/comments)
        iri = chosen.get("iri")
        tr = client.get(f"{base_url}/term", params={"iri": iri})
        tr.raise_for_status()
        return tr.json()

@app.post("/negotiate_pair", response_model=NegotiationResponse)
def negotiate_pair(req: PairRequest) -> NegotiationResponse:
    policy = req.policy or Policy()
    transcript: List[Turn] = []
    trace: List[TraceStep] = []

    src = _resolve_term(AGENT_A_URL, req.src_query, mode=req.match_mode)
    tgt = _resolve_term(AGENT_B_URL, req.tgt_query, mode=req.match_mode)

    # ---- NEW: choose reasoning mode ----
    if policy.reasoner == "react":
        result, rtrace = run_react(
            llm, REACT_PROMPT, src, tgt,
            AGENT_A_URL, AGENT_B_URL, max_steps=policy.max_steps
        )
        trace.extend(rtrace)
    elif policy.reasoner == "rewoo":
        result, rtrace = run_rewoo(
            llm, REWOO_PLAN_PROMPT, REWOO_AGG_PROMPT,
            src, tgt, AGENT_A_URL, AGENT_B_URL, max_steps=policy.max_steps
        )
        trace.extend(rtrace)
    else:
        # fallback to your baseline (propose/eval/mediate) on the fixed pair
        payload = _pack(src, tgt)
        prop_samples = llm.generate_json_n(PROPOSE_PROMPT, payload, n=SC_N)
        out_prop = llm.aggregate_votes(prop_samples)
        transcript.append(Turn(role="agent_a", content={"samples": [dict(s) for s in prop_samples], "vote": out_prop}))
        trace.append(_make_step("propose", "agent_a", src, tgt, payload, [dict(s) for s in prop_samples], dict(out_prop)))
        # evaluate / mediate as your current code does...
        # For brevity, keep your existing baseline block here and set `result = {...}` at the end.
        # --- Minimal baseline finalization:
        result = {"decision": "map" if out_prop.get("decision") == "agree" else "nomap",
                  "confidence": float(out_prop.get("confidence", 0.6)),
                  "reasons": out_prop.get("reasons", "baseline")}

    # finalize
    agreed = (result.get("decision") == "map")
    final_step = TraceStep(
        step="finalize", role="mediator",
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": tgt.get("iri"), "label": tgt.get("label")} if agreed else {},
        payload={}, samples=[], vote=result, note="final result"
    )
    trace.append(final_step)

    session = save_session_log(src_iri=src.get("iri"), transcript=[t.model_dump() for t in transcript])
    mapping = save_mapping(Mapping(
        src_iri=src.get("iri"),
        tgt_iri=tgt.get("iri") if agreed else None,
        decision="map" if agreed else "nomap",
        confidence=float(result.get("confidence", 0.5)),
        reasons=result.get("reasons", ""),
        model=llm.model,
    ))

    return NegotiationResponse(
        mapping_id=mapping.id,
        decision=mapping.decision,  # type: ignore
        confidence=mapping.confidence,
        reasons=mapping.reasons or "",
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": tgt.get("iri"), "label": tgt.get("label")} if agreed else {},
        session_id=session.id,
        trace=trace,
    )