from llm.gateway import LLMGateway

def test_llm_fallback_agree_similarity():
    gw = LLMGateway(model="dummy")
    sys = "system"
    user = '{"src_label":"Hotel","src_comment":"place to stay","tgt_label":"Accommodation","tgt_comment":"places to stay"}'
    out = gw.generate_json(sys, user)
    assert out["decision"] in {"agree", "uncertain"}
    assert "confidence" in out
