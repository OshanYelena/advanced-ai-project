import os
import json
import requests
import streamlit as st
import pandas as pd

# ---- Configuration ----
HUB_URL = os.getenv("HUB_URL", "http://localhost:8010")

st.set_page_config(page_title="ONTO-NEGOTIATE", layout="wide")
st.title("ONTO-NEGOTIATE • Multi-turn Ontology Negotiation")

with st.sidebar:
    st.header("Hub Connection")
    hub_url_in = st.text_input("Negotiation Hub URL", HUB_URL)
    if hub_url_in:
        HUB_URL = hub_url_in

    st.divider()
    st.header("Policy")
    max_turns = st.number_input("Max turns", min_value=1, max_value=20, value=5, step=1)
    min_conf = st.slider("Min confidence", 0.0, 1.0, 0.55, 0.01)
    enable_mediator = st.checkbox("Enable mediator", value=True)
    candidate_limit = st.number_input("Candidate limit", min_value=1, max_value=10, value=3, step=1)

    # NEW: Reasoner controls
    reasoner = st.selectbox(
        "Reasoner",
        options=["baseline", "react", "rewoo"],
        index=0,
        help="baseline = propose/evaluate/mediate; react = tool-using chain-of-thought; rewoo = plan → workers → aggregate",
    )
    max_steps = st.number_input("Max reasoning steps", min_value=1, max_value=12, value=6, step=1)

    st.divider()
    st.caption("Tip: Agents must be running at :8001 and :8002; Hub at :8010")

# ---- Helpers ----
def hub_get(path: str, params=None):
    r = requests.get(f"{HUB_URL}{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()

def hub_post(path: str, payload: dict):
    r = requests.post(f"{HUB_URL}{path}", json=payload, timeout=120)
    r.raise_for_status()
    return r.json()

def render_trace(trace: list):
    if not trace:
        st.info("No trace returned.")
        return
    st.write("### Negotiation Trace")
    step_icons = {
        "propose": "🅰️",
        "evaluate": "🅱️",
        "re-propose": "🔁",
        "mediate": "⚖️",
        "finalize": "✅",
        # NEW for ReAct / ReWOO:
        "react": "🧠",
        "rewoo-plan": "🗺️",
        "rewoo-answer": "🛠️",
        "rewoo-aggregate": "📊",
    }
    for i, step in enumerate(trace, start=1):
        icon = step_icons.get(step.get("step"), "•")
        header = f"{icon} **{i}. {step.get('step','?').title()}** — _{step.get('role','?')}_"
        with st.expander(header, expanded=(step.get("step") in {"finalize"})):
            cols = st.columns(2)
            with cols[0]:
                st.markdown("**Source**")
                st.json(step.get("src", {}), expanded=False)
                st.markdown("**Target**")
                st.json(step.get("tgt", {}), expanded=False)
            with cols[1]:
                st.markdown("**Aggregated Decision (vote)**")
                st.json(step.get("vote", {}), expanded=True)
                if step.get("note"):
                    st.caption(f"Note: {step['note']}")
                st.markdown("**Model Payload**")
                st.code(json.dumps(step.get("payload", {}), ensure_ascii=False, indent=2))
            # Samples
            samples = step.get("samples", []) or []
            if samples:
                st.markdown("**Samples**")
                for j, s in enumerate(samples, start=1):
                    with st.expander(f"Sample {j}", expanded=False):
                        st.json(s, expanded=True)

# ---- Tabs ----
tab_run, tab_pair, tab_batch, tab_mappings, tab_sessions, tab_metrics, tab_health = st.tabs(
    ["Run Negotiation", "Pair Match", "Batch", "Mappings", "Sessions", "Metrics", "Health"]
)

# Health
with tab_health:
    st.subheader("Hub Health")
    try:
        info = hub_get("/health")
        st.json(info, expanded=False)
        st.caption(f"Self-consistency samples (SC_N) on server: {info.get('sc_n','?')}")
    except Exception as e:
        st.error(f"Health check failed: {e}")

# Pair Match (uses reasoner)
with tab_pair:
    st.subheader("Pair Match (word → word)")
    st.caption("Choose your reasoner in the sidebar. "
               "• baseline = direct propose/evaluate/mediate • react = tool-using reasoning • rewoo = plan → workers → aggregate")
    col1, col2 = st.columns(2)
    with col1:
        src_query = st.text_input("Word in Ontology A", "Hotel")
    with col2:
        tgt_query = st.text_input("Word in Ontology B", "Accommodation")

    match_mode = st.radio("Matching mode", ["best", "exact"], horizontal=True, index=0)
    run_pair_btn = st.button("Run Pair Match", type="primary")

    if run_pair_btn:
        try:
            payload = {
                "src_query": src_query,
                "tgt_query": tgt_query,
                "match_mode": match_mode,
                "policy": {
                    "max_turns": int(max_turns),
                    "min_confidence": float(min_conf),
                    "enable_mediator": bool(enable_mediator),
                    "candidate_limit": int(candidate_limit),
                    # NEW:
                    "reasoner": reasoner,
                    "max_steps": int(max_steps),
                },
            }
            with st.spinner("Resolving and negotiating…"):
                res = hub_post("/negotiate_pair", payload)
            st.success("Pair negotiation complete")
            st.json(res, expanded=False)

            # Trace timeline
            render_trace(res.get("trace", []))

            # Persisted transcript
            if res.get("session_id"):
                sid = res["session_id"]
                tr = hub_get(f"/session/{sid}")
                st.write("### Transcript")
                for t in tr.get("transcript", []):
                    st.markdown(f"**{t.get('role','?').upper()}**")
                    st.code(json.dumps(t.get('content', {}), ensure_ascii=False, indent=2))
        except requests.HTTPError as e:
            try:
                st.error(f"HTTP {e.response.status_code}: {e.response.json()}")
            except Exception:
                st.error(f"HTTP {e.response.status_code}: {e}")
        except Exception as e:
            st.error(f"Pair negotiation failed: {e}")

# Run Negotiation (multi-turn candidate search, optional reasoner passthrough)
with tab_run:
    st.subheader("Start a Multi-turn Negotiation")
    colL, colR = st.columns([3, 2], gap="large")

    with colL:
        src_iri = st.text_input("Source IRI (Ontology A)", "http://example.org/Hotel")
        candidate_query = st.text_input("Candidate query (Ontology B)", "Accommodation")
        run_btn = st.button("Run negotiation", type="primary")

        if run_btn:
            try:
                payload = {
                    "src_iri": src_iri,
                    "candidate_query": candidate_query,
                    "policy": {
                        "max_turns": int(max_turns),
                        "min_confidence": float(min_conf),
                        "enable_mediator": bool(enable_mediator),
                        "candidate_limit": int(candidate_limit),
                        # Pass through reasoner fields (hub may use baseline for this path if not wired)
                        "reasoner": reasoner,
                        "max_steps": int(max_steps),
                    },
                }
                with st.spinner("Negotiating…"):
                    res = hub_post("/negotiate_multiturn", payload)
                st.success("Negotiation complete")
                st.json(res, expanded=False)

                # Trace timeline
                render_trace(res.get("trace", []))

                # Transcript (persisted)
                if res.get("session_id"):
                    sid = res["session_id"]
                    tr = hub_get(f"/session/{sid}")
                    st.write("### Transcript")
                    transcript = tr.get("transcript", [])
                    for t in transcript:
                        st.markdown(f"**{t.get('role','?').upper()}**")
                        st.code(json.dumps(t.get('content', {}), ensure_ascii=False, indent=2))
            except requests.HTTPError as e:
                try:
                    st.error(f"HTTP {e.response.status_code}: {e.response.json()}")
                except Exception:
                    st.error(f"HTTP {e.response.status_code}: {e}")
            except Exception as e:
                st.error(f"Negotiation failed: {e}")

    with colR:
        st.caption("Recent Mappings")
        try:
            rows = hub_get("/mappings")
            if rows:
                df = pd.DataFrame(rows)
                st.dataframe(df, use_container_width=True, hide_index=True)
            else:
                st.info("No mappings yet.")
        except Exception as e:
            st.error(f"Could not load mappings: {e}")

# Batch
with tab_batch:
    st.subheader("Batch Negotiation")
    st.caption("Enter one src_iri per line. Candidate query is optional; if empty, source label is used.")
    src_block = st.text_area(
        "Source IRIs",
        "http://example.org/Hotel\nhttp://example.org/Accommodation",
        height=120
    )
    cand_query = st.text_input("Candidate query (applied to all; optional)", "")
    if st.button("Run batch", type="primary"):
        items = []
        for line in src_block.splitlines():
            iri = line.strip()
            if not iri:
                continue
            items.append({
                "src_iri": iri,
                "candidate_query": cand_query or None,
                "policy": {
                    "max_turns": int(max_turns),
                    "min_confidence": float(min_conf),
                    "enable_mediator": bool(enable_mediator),
                    "candidate_limit": int(candidate_limit),
                    "reasoner": reasoner,
                    "max_steps": int(max_steps),
                },
            })
        if not items:
            st.warning("No valid src_iri lines.")
        else:
            try:
                with st.spinner(f"Running {len(items)} negotiations…"):
                    res = hub_post("/batch_negotiate_multiturn", items)
                st.success(f"Batch complete: {res.get('count', 0)} items")
                st.json(res, expanded=False)

                # Summary table
                items_res = res.get("items", [])
                if items_res:
                    rows = []
                    for it in items_res:
                        if it.get("error"):
                            rows.append({
                                "src_iri": it.get("src_iri"),
                                "tgt_iri": None,
                                "decision": "ERROR",
                                "confidence": None,
                                "mapping_id": None,
                                "status": it.get("status"),
                            })
                        else:
                            rows.append({
                                "src_iri": (it.get("src") or {}).get("iri"),
                                "tgt_iri": (it.get("tgt") or {}).get("iri"),
                                "decision": it.get("decision"),
                                "confidence": it.get("confidence"),
                                "mapping_id": it.get("mapping_id"),
                                "status": 200,
                            })
                    df = pd.DataFrame(rows)
                    st.dataframe(df, use_container_width=True, hide_index=True)
                    st.download_button("Download Batch CSV", df.to_csv(index=False).encode("utf-8"),
                                       "batch_results.csv", "text/csv")
            except Exception as e:
                st.error(f"Batch failed: {e}")

# Mappings
with tab_mappings:
    st.subheader("All Mappings (latest)")
    try:
        rows = hub_get("/mappings")
        if rows:
            df = pd.DataFrame(rows)
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8"),
                               "mappings.csv", "text/csv")
        else:
            st.info("No mappings found.")
    except Exception as e:
        st.error(f"Error: {e}")

# Sessions
with tab_sessions:
    st.subheader("Session Browser")
    try:
        sess = hub_get("/sessions")
        if not sess:
            st.info("No sessions found.")
        else:
            df = pd.DataFrame(sess)
            pick = st.selectbox("Select a session", options=df["id"].tolist())
            if st.button("Load Transcript"):
                try:
                    tr = hub_get(f"/session/{pick}")
                    st.write(f"**Source IRI:** {tr.get('src_iri')}")
                    st.write("**Transcript:**")
                    for t in tr.get("transcript", []):
                        st.markdown(f"**{t.get('role','?').upper()}**")
                        st.code(json.dumps(t.get('content', {}), ensure_ascii=False, indent=2))
                except Exception as e:
                    st.error(f"Failed to load transcript: {e}")
    except Exception as e:
        st.error(f"Error: {e}")

# Metrics
with tab_metrics:
    st.subheader("Metrics")
    try:
        met = hub_get("/metrics")
        st.write("### Basic")
        st.json(met.get("basic", {}), expanded=False)

        st.write("### Summary")
        cols = st.columns(4)
        basic = met.get("basic", {})
        cols[0].metric("Total", basic.get("total", 0))
        cols[1].metric("Mapped", basic.get("mapped", 0))
        cols[2].metric("No Map", basic.get("nomap", 0))
        cols[3].metric("Success Rate", f"{basic.get('success_rate', 0.0)*100:.1f}%")

        if met.get("gold"):
            st.write("### Gold Evaluation")
            st.json(met["gold"], expanded=False)
        else:
            st.caption("Tip: set GOLDSET_JSON env var to a JSON file with [{'src_iri':..., 'tgt_iri':...}, ...] to see gold metrics.")
    except Exception as e:
        st.error(f"Failed to load metrics: {e}")