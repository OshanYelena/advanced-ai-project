from __future__ import annotations
from typing import Dict, Any, List, Tuple
import json, httpx, os

from controller.protocols import TraceStep
from llm.gateway import LLMGateway

# Tool execution helpers (the hub acts as the tool runner)
def _term(base_url: str, iri: str) -> Dict[str, Any]:
    with httpx.Client(timeout=10) as c:
        r = c.get(f"{base_url}/term", params={"iri": iri})
        r.raise_for_status()
        return r.json()

def _search(base_url: str, q: str) -> List[Dict[str, Any]]:
    with httpx.Client(timeout=10) as c:
        r = c.get(f"{base_url}/search", params={"q": q})
        r.raise_for_status()
        return r.json().get("items", [])

def _parents(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"iri": p, "label": p.rsplit("#",1)[-1].rsplit("/",1)[-1]} for p in item.get("parents", [])]

def _children(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"iri": c, "label": c.rsplit("#",1)[-1].rsplit("/",1)[-1]} for c in item.get("children", [])]

def _synonyms(item: Dict[str, Any]) -> List[str]:
    return list(item.get("synonyms", []))

# Map side -> agent URL
def _side_url(side: str, A_URL: str, B_URL: str) -> str:
    return A_URL if side.upper() == "A" else B_URL

# ------------------ ReAct Reasoner ------------------
def run_react(
    llm: LLMGateway,
    propose_prompt: str,  # path not needed; pass prompt text
    src: Dict[str, Any],
    tgt: Dict[str, Any],
    A_URL: str,
    B_URL: str,
    max_steps: int = 6,
) -> Tuple[Dict[str, Any], List[TraceStep]]:
    trace: List[TraceStep] = []
    # seed payload for the model
    ctx = {"src": src, "tgt": tgt, "tools": ["get_parents","get_children","get_synonyms","search"]}
    history: List[Dict[str, Any]] = []
    for step_idx in range(max_steps):
        user_payload = json.dumps({"context": ctx, "history": history})
        out = llm.generate_json(propose_prompt, user_payload)

        # tool call?
        action = out.get("action")
        final = out.get("final")
        if action:
            tool = action
            args = out.get("args", {})
            obs = {"ok": True, "result": None}
            try:
                if tool == "get_parents":
                    side, iri = args.get("side"), args.get("iri")
                    item = _term(_side_url(side, A_URL, B_URL), iri)
                    obs["result"] = _parents(item)
                elif tool == "get_children":
                    side, iri = args.get("side"), args.get("iri")
                    item = _term(_side_url(side, A_URL, B_URL), iri)
                    obs["result"] = _children(item)
                elif tool == "get_synonyms":
                    side, iri = args.get("side"), args.get("iri")
                    item = _term(_side_url(side, A_URL, B_URL), iri)
                    obs["result"] = _synonyms(item)
                elif tool == "search":
                    side, q = args.get("side"), args.get("query", "")
                    obs["result"] = _search(_side_url(side, A_URL, B_URL), q)
                else:
                    obs = {"ok": False, "error": f"unknown tool {tool}"}
            except Exception as e:
                obs = {"ok": False, "error": str(e)}

            # log step
            trace.append(TraceStep(
                step="react", role="mediator",
                src={"iri": src.get("iri"), "label": src.get("label")},
                tgt={"iri": tgt.get("iri"), "label": tgt.get("label")},
                payload={"request": out}, samples=[], vote={"observation": obs}, note=f"step {step_idx+1}"
            ))
            # add to history for next turn
            history.append({"action": action, "args": args, "observation": obs})
            continue

        # final decision
        if final:
            decision = final.get("decision", "uncertain")
            conf = float(final.get("confidence", 0.5))
            reasons = final.get("reasons", "react-final")
            return ({"decision": decision, "confidence": conf, "reasons": reasons}, trace)

        # safety break if model returned neither
        break

    # if loop exhausted without final
    return ({"decision":"uncertain","confidence":0.4,"reasons":"react-max-steps"}, trace)

# ------------------ ReWOO Reasoner ------------------
def run_rewoo(
    llm: LLMGateway,
    planner_prompt: str,
    aggregator_prompt: str,
    src: Dict[str, Any],
    tgt: Dict[str, Any],
    A_URL: str,
    B_URL: str,
    max_steps: int = 6,
) -> Tuple[Dict[str, Any], List[TraceStep]]:
    trace: List[TraceStep] = []
    # 1) Plan
    plan_in = json.dumps({"src": src, "tgt": tgt, "max_steps": max_steps})
    plan = llm.generate_json(planner_prompt, plan_in)
    steps = plan.get("plan", [])[:max_steps]
    trace.append(TraceStep(
        step="rewoo-plan", role="mediator",
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": tgt.get("iri"), "label": tgt.get("label")},
        payload={"request": json.loads(plan_in)}, samples=[dict(plan)], vote={"plan_len": len(steps)}, note="planner"
    ))

    # 2) Execute workers
    answers: List[Dict[str, Any]] = []
    for q in steps:
        qid = q.get("qid", "?")
        tool = q.get("tool", "")
        args = q.get("args", {})
        obs = {"qid": qid, "ok": True, "result": None}
        try:
            if tool == "get_parents":
                side, iri = args.get("side"), args.get("iri")
                item = _term(_side_url(side, A_URL, B_URL), iri)
                obs["result"] = _parents(item)
            elif tool == "get_children":
                side, iri = args.get("side"), args.get("iri")
                item = _term(_side_url(side, A_URL, B_URL), iri)
                obs["result"] = _children(item)
            elif tool == "get_synonyms":
                side, iri = args.get("side"), args.get("iri")
                item = _term(_side_url(side, A_URL, B_URL), iri)
                obs["result"] = _synonyms(item)
            elif tool == "search":
                side, qy = args.get("side"), args.get("query", "")
                obs["result"] = _search(_side_url(side, A_URL, B_URL), qy)
            else:
                obs = {"qid": qid, "ok": False, "error": f"unknown tool {tool}"}
        except Exception as e:
            obs = {"qid": qid, "ok": False, "error": str(e)}
        answers.append(obs)
        trace.append(TraceStep(
            step="rewoo-answer", role="mediator",
            src={"iri": src.get("iri"), "label": src.get("label")},
            tgt={"iri": tgt.get("iri"), "label": tgt.get("label")},
            payload={"qid": qid, "tool": tool, "args": args}, samples=[], vote={"observation": obs}, note="worker"
        ))

    # 3) Aggregate
    agg_in = json.dumps({"src": src, "tgt": tgt, "answers": answers})
    agg = llm.generate_json(aggregator_prompt, agg_in)
    trace.append(TraceStep(
        step="rewoo-aggregate", role="mediator",
        src={"iri": src.get("iri"), "label": src.get("label")},
        tgt={"iri": tgt.get("iri"), "label": tgt.get("label")},
        payload={"request": json.loads(agg_in)}, samples=[dict(agg)], vote={}, note="aggregator"
    ))
    decision = agg.get("decision", "uncertain")
    conf = float(agg.get("confidence", 0.5))
    reasons = agg.get("reasons", "rewoo-final")
    return ({"decision": decision, "confidence": conf, "reasons": reasons}, trace)