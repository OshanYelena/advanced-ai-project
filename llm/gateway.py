from __future__ import annotations
from typing import Optional, Dict, Any, List
import json
import os

# Prefer the official Gemini client. If it's not installed, we will fallback.
try:
    import google.generativeai as genai  # pip install google-generativeai
except Exception:  # pragma: no cover
    genai = None  # type: ignore


class LLMResult(dict):
    @property
    def decision(self) -> Optional[str]:
        return self.get("decision")

    @property
    def confidence(self) -> float:
        try:
            return float(self.get("confidence", 0.0))
        except Exception:
            return 0.0


class LLMGateway:
    """
    Gemini-backed gateway with safe fallback and self-consistency helpers.
    - Reads API key from GEMINI_API_KEY (preferred) or GOOGLE_API_KEY.
    - Uses response_mime_type='application/json' so the model returns strict JSON.
    """

    def __init__(self, model: str = "gemini-1.5-flash"):
        self.model_name = model
        self.api_key = "AIzaSyB1WeNm8DKDYiUvHSnZqtsvzUbJNzUY1i4" or os.getenv("GOOGLE_API_KEY")
        self._model = None

        if genai and self.api_key:
            try:
                genai.configure(api_key=self.api_key)
                self._model = genai.GenerativeModel(model_name=self.model_name)
            except Exception:
                self._model = None  # force fallback

    @property
    def model(self) -> str:
        return self.model_name

    @property
    def live(self) -> bool:
        """True if a Gemini client is ready; False means fallback."""
        return self._model is not None

    # -------- core generation --------
    def generate_json(self, system_prompt: str, user_payload_json: str) -> LLMResult:
        """
        Ask Gemini to return structured JSON.
        - system_prompt: high-level instructions
        - user_payload_json: JSON string with context (e.g., src/tgt)
        """
        if not self._model:
            return self._fallback(user_payload_json)

        generation_config = {
            "temperature": 0.2,
            "response_mime_type": "application/json",
        }
        content = [
            (
                "You are an ontology alignment assistant. "
                "Respond ONLY with a strict JSON object with keys appropriate to the instruction.\n\n"
                "SYSTEM:\n" + system_prompt
            ),
            "PAYLOAD:\n" + (user_payload_json or "{}"),
        ]

        try:
            resp = self._model.generate_content(content, generation_config=generation_config)
            txt = getattr(resp, "text", None)
            if not txt:
                try:
                    cand = resp.candidates[0]
                    txt = cand.content.parts[0].text  # type: ignore[attr-defined]
                except Exception:
                    txt = None
            if not txt:
                return self._fallback(user_payload_json)
            try:
                data = json.loads(txt)
            except Exception:
                return LLMResult({"decision": "uncertain", "confidence": 0.2, "reasons": "parse-failed"})
            # minimal defaults
            if "decision" not in data:
                data["decision"] = "uncertain"
            if "confidence" not in data:
                data["confidence"] = 0.2
            if "reasons" not in data:
                data["reasons"] = "model-output"
            return LLMResult(data)
        except Exception:
            # Any API/network/auth error -> fallback
            return self._fallback(user_payload_json)

    # -------- self-consistency helpers --------
    def generate_json_n(self, system_prompt: str, user_payload_json: str, n: int = 3) -> List[LLMResult]:
        """Sample n times and return list of results, each robust to provider errors."""
        n = max(1, int(n or 1))
        outs: List[LLMResult] = []
        for _ in range(n):
            outs.append(self.generate_json(system_prompt, user_payload_json))
        return outs

    @staticmethod
    def aggregate_votes(results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Majority vote on decision; mean confidence; shortest reason."""
        if not results:
            return {"decision": "uncertain", "confidence": 0.3, "reasons": "no-results"}
        from collections import Counter
        votes = Counter([str(r.get("decision", "uncertain")) for r in results])
        decision = votes.most_common(1)[0][0]
        conf = sum(float(r.get("confidence", 0.0)) for r in results) / len(results)
        reasons = min((str(r.get("reasons", "")) for r in results), key=lambda s: len(s or "x")) or "aggregated"
        return {"decision": decision, "confidence": round(conf, 3), "reasons": reasons}

    # -------- fallback heuristic --------
    def _fallback(self, user_payload_json: str) -> LLMResult:
        """Deterministic similarity-based fallback when API is unavailable or errors."""
        agree = 0.0
        try:
            from difflib import SequenceMatcher
            sp = json.loads(user_payload_json) if (user_payload_json or "").strip().startswith("{") else {}
            a = (sp.get("src_label") or "") + " " + (sp.get("src_comment") or "")
            b = (sp.get("tgt_label") or "") + " " + (sp.get("tgt_comment") or "")
            agree = SequenceMatcher(None, a.lower(), b.lower()).ratio()
        except Exception:
            pass
        if agree >= 0.25:
            return LLMResult({"decision": "agree", "confidence": round(agree, 2), "reasons": "fallback-similarity"})
        return LLMResult({"decision": "uncertain", "confidence": 0.2, "reasons": "fallback-default"})