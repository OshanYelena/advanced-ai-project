from __future__ import annotations
from typing import List, Optional
from sqlmodel import SQLModel, create_engine, Session, select
from .models import Mapping, SessionLog
import os, json

DB_URL = os.getenv("NEGOTIATE_DB_URL", "sqlite:///./negotiate.db")
engine = create_engine(DB_URL, echo=False)

def init_db() -> None:
    SQLModel.metadata.create_all(engine)

def save_mapping(m: Mapping) -> Mapping:
    with Session(engine) as s:
        s.add(m)
        s.commit()
        s.refresh(m)
        return m

def save_session_log(src_iri: str, transcript: list) -> SessionLog:
    with Session(engine) as s:
        row = SessionLog(src_iri=src_iri, transcript=json.dumps(transcript))
        s.add(row)
        s.commit()
        s.refresh(row)
        return row

def list_mappings(limit: int = 50) -> List[Mapping]:
    with Session(engine) as s:
        stmt = select(Mapping).order_by(Mapping.created_at.desc()).limit(limit)
        return list(s.exec(stmt))

def list_sessions(limit: int = 20) -> List[SessionLog]:
    with Session(engine) as s:
        stmt = select(SessionLog).order_by(SessionLog.created_at.desc()).limit(limit)
        return list(s.exec(stmt))

def get_session(session_id: int) -> Optional[SessionLog]:
    with Session(engine) as s:
        row = s.get(SessionLog, session_id)
        return row

def list_all_mappings() -> List[Mapping]:
    with Session(engine) as s:
        stmt = select(Mapping).order_by(Mapping.created_at.desc())
        return list(s.exec(stmt))
