from __future__ import annotations
from typing import Optional
from datetime import datetime
from sqlmodel import SQLModel, Field


class Mapping(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    src_iri: str
    tgt_iri: Optional[str] = None
    decision: str
    confidence: float = 0.0
    reasons: Optional[str] = None
    model: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    cost_input_tokens: Optional[int] = None
    cost_output_tokens: Optional[int] = None


class SessionLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    src_iri: str
    transcript: str  # JSON or JSONL string of turns
    created_at: datetime = Field(default_factory=datetime.utcnow)
