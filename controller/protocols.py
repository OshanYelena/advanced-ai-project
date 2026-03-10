from __future__ import annotations
from typing import List, Optional, Literal, Dict, Any
from pydantic import BaseModel, Field

DecisionPropose = Literal["agree", "reject", "uncertain"]
DecisionEvaluate = Literal["agree", "reject", "counter"]
DecisionFinal = Literal["map", "nomap"]
ReasonerKind = Literal["baseline", "react", "rewoo"]  # NEW

class Policy(BaseModel):
    max_turns: int = 5
    min_confidence: float = 0.55
    enable_mediator: bool = True
    candidate_limit: int = 3
    # NEW:
    reasoner: ReasonerKind = "baseline"
    max_steps: int = 6  # for ReAct/ReWOO internal steps

class Turn(BaseModel):
    role: Literal["system", "agent_a", "agent_b", "mediator", "assistant", "user"]
    content: Dict[str, Any]

class NegotiationRequest(BaseModel):
    src_iri: str
    candidate_query: Optional[str] = None
    policy: Policy = Field(default_factory=Policy)

class TraceStep(BaseModel):
    step: Literal["propose", "evaluate", "re-propose", "mediate", "finalize", "react", "rewoo-plan", "rewoo-answer", "rewoo-aggregate"]
    role: Literal["agent_a", "agent_b", "mediator"]
    src: Dict[str, Any]
    tgt: Dict[str, Any]
    payload: Dict[str, Any] = Field(default_factory=dict)
    samples: List[Dict[str, Any]] = Field(default_factory=list)
    vote: Dict[str, Any] = Field(default_factory=dict)
    note: Optional[str] = None

class NegotiationResponse(BaseModel):
    mapping_id: int
    decision: DecisionFinal
    confidence: float
    reasons: str
    src: Dict[str, Any]
    tgt: Dict[str, Any]
    session_id: Optional[int] = None
    trace: List[TraceStep] = Field(default_factory=list)