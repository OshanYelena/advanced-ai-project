# ONTO‑NEGOTIATE – Multi‑Turn Ontology Negotiation

ONTO‑NEGOTIATE is a micro‑service framework for experimenting with **ontology alignment** via multi‑turn negotiation.  Two simple
ontology agents expose search and lookup APIs over OWL ontologies (Agent A for Ontology A and Agent B for Ontology B), and a
central **Negotiation Hub** orchestrates dialogue between them.  The hub uses a language model (LLM) to propose matches,
evaluate them and, if necessary, mediate disagreements.  A Streamlit front‑end makes it easy to run alignments interactively,
inspect traces and analyse results.

## Contents at a Glance

- **`agents/`** – FastAPI services exposing terms and search over the provided ontologies.  Agent A indexes
  `data/travel_accomodation.owl` while Agent B indexes `data/travel_booking.owl`.
- **`controller/`** – The negotiation hub, responsible for orchestration, policies, LLM integration and reasoners.
- **`llm/`** – A thin gateway around the Gemini API (with a similarity‑based fallback when no API key is set).
- **`data/`** – Sample OWL ontologies used for demonstration and testing.
- **`prompts/`** – Prompt templates used by the LLM for propose/evaluate/mediate steps and the more advanced ReAct/ReWOO reasoners.
- **`store/`** – SQLModel models and helpers for persisting mapping decisions and session transcripts in a SQLite database.
- **`ui/`** – Streamlit application for interactive negotiation.
- **`evaluation/`** – Utility functions for computing basic metrics and evaluating against a gold set.
- **`tests/`** – Pytest suites covering parsers, services and the negotiation hub.

The sample data and prompts focus on the hotel domain, but the architecture is generic: you can replace the OWL files and
prompts to align your own ontologies.

## Quick Start

### Using Docker Compose

The quickest way to bring up the whole stack is with Docker Compose.  From the project root run:

```sh
docker compose up --build
```

This builds two identical agent images and one hub image using the provided `docker/agent.Dockerfile` and
`docker/hub.Dockerfile`.  Agent A will listen on port **8001**, Agent B on **8002** and the negotiation hub on **8010**.

To try the interactive UI (optional) you can run it locally in another terminal:

```sh
pip install -r requirements.txt  # installs streamlit and pandas
streamlit run ui/app.py
```

Then open `http://localhost:8501` in your browser.  In the sidebar you can point the UI at your hub URL (default
`http://localhost:8010`), adjust policy parameters and pick a reasoning mode.

### Local Development

You can also run the services directly from your host machine.  First install the dependencies:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Start Agent A (Ontology A):

```sh
uvicorn agents.agent_a_service:app --reload --port 8001
```

Start Agent B (Ontology B):

```sh
uvicorn agents.agent_b_service:app --reload --port 8002
```

Finally start the negotiation hub:

```sh
uvicorn controller.negotiation_hub:app --reload --port 8010
```

Once running you can point your browser at `/docs` on each service to explore the automatically generated OpenAPI
documentation.

## Services Overview

### Agent A and Agent B

Each agent is a self‑contained FastAPI service with a simple REST interface backed by an ontology index.  The
`OntologyIndex` uses RDFLib to parse the OWL file, extract classes and their labels/comments/synonyms, and provides a
lightweight search mechanism.  Agent A indexes `travel_accomodation.owl` while Agent B indexes `travel_booking.owl`.

Endpoints exposed by both agents:

| Endpoint                 | Method | Description |
|-------------------------|--------|-------------|
| `/health`               | GET    | Returns a status object showing that the service is alive (`"service": "Agent A Service"` for Agent A and likewise for Agent B). |
| `/terms`                | GET    | Returns a paginated list of all terms in the ontology. Optional `limit` and `offset` query parameters control paging. |
| `/term`                 | GET    | Returns the full record for a term given its IRI. 404 if the IRI is not known. |
| `/search`               | GET    | Performs case‑insensitive search across labels, comments and synonyms.  Agent B also supports an optional fuzzy fallback using RapidFuzz. |

The `OntologyIndex` and search implementation can be found in `agents/parsers/ontology_parser.py`.

### Negotiation Hub

The negotiation hub coordinates the multi‑turn dialogue between Agent A and Agent B.  It exposes several REST endpoints
and reads a number of environment variables to locate its agents and configure behaviour.  Defaults are shown below:

| Variable         | Purpose                                           | Default |
|------------------|---------------------------------------------------|---------|
| `AGENT_A_URL`    | Base URL for Agent A                              | `http://localhost:8001` |
| `AGENT_B_URL`    | Base URL for Agent B                              | `http://localhost:8002` |
| `NEGOTIATE_MODEL`| Model name passed to the LLM gateway              | `gemini-1.5-flash` |
| `SC_N`           | Number of self‑consistency samples per call       | `3` |
| `NEGOTIATE_DB_URL`| SQLAlchemy URL for the SQLite database            | `sqlite:///./negotiate.db` |
| `GOLDSET_JSON`   | Path to a JSON file containing gold mappings      | unset |
| `LOG_LEVEL`      | Python logging level for the hub                  | `INFO` |

The hub’s `/health` endpoint returns the current stage, model and self‑consistency count so you can verify your
configuration【814555512604814†L92-L101】.

#### Negotiation API

The core negotiation logic follows a propose→evaluate→(counter→re‑propose)→mediate pipeline【814555512604814†L205-L208】.  Given a
source term IRI (from Ontology A) and a free‑text candidate query (used to search Ontology B), the hub:

1. Resolves the source term from Agent A and retrieves candidate matches from Agent B.
2. Uses the LLM gateway to sample `SC_N` times from the propose prompt.  The results are aggregated to a single
   `{decision, confidence, reasons}` vote.  If the decision is `agree` and the confidence meets the `min_confidence`
   threshold, negotiation ends early.
3. Otherwise, Agent B evaluates the proposal.  It can accept, reject or counter by suggesting another target IRI.  A
   counter triggers a second proposal round.
4. If neither side agrees within `max_turns`, an optional mediator prompt produces a final decision.
5. The final decision (`map` or `nomap`), confidence and reasons are saved to the database, along with a transcript of
   the sampled outputs and an explicit trace of each step.

You can interact with this process via the following endpoints:

| Endpoint                         | Method | Payload & Notes |
|---------------------------------|--------|-----------------|
| `/negotiate_multiturn`          | POST   | Accepts a JSON object with `src_iri`, optional `candidate_query` and a `policy` dict controlling `max_turns`, `min_confidence`, whether to `enable_mediator`, candidate limit and reasoner (`baseline`, `react`, `rewoo`). Returns a `NegotiationResponse` with a `mapping_id`, decision, confidence, reasons, the source and target terms, a `session_id` and a `trace`. |
| `/batch_negotiate_multiturn`    | POST   | Accepts a list of negotiation requests; useful for aligning many source terms at once. |
| `/negotiate_pair`               | POST   | Takes `src_query` and `tgt_query` strings along with a policy.  Unlike `negotiate_multiturn`, this resolves the source and target terms by keyword before negotiating.  It also supports the advanced reasoners. |
| `/mappings`                     | GET    | Lists the most recent mappings recorded in the database. |
| `/sessions`                     | GET    | Lists persisted session transcripts. |
| `/session/{id}`                 | GET    | Retrieves a single session by id, returning the transcript for inspection. |
| `/metrics`                      | GET    | Computes basic statistics (number of maps/nomaps, average confidence) over all stored mappings and, if `GOLDSET_JSON` is set, micro precision/recall/F1 against the provided gold set. |

### Reasoners

The negotiation hub supports three reasoning modes, selectable via the policy parameter and the Streamlit UI:

1. **baseline** – The default propose/evaluate/mediate pipeline described above.
2. **react** – A ReAct‑style agent that can call external tools (parents, children, synonyms and search) during its chain of thought.  It repeatedly returns either a tool call (in strict JSON) or a final `{decision, confidence, reasons}`; the hub executes the tool and feeds the observation back on the next turn.
3. **rewoo** – A ReWOO planner/aggregator.  First a planner prompt decomposes the alignment problem into a sequence of tool calls (e.g. get parents, get synonyms, search).  The hub executes each query in parallel and feeds all answers to an aggregator prompt, which returns the final decision.

The decision, confidence and reasons from each of these reasoners are persisted and treated exactly like the baseline decisions.

## LLM Gateway

The hub’s `LLMGateway` is a wrapper around Google’s Gemini API.  It sets the `response_mime_type` to `application/json` and
parses the model’s output into a Python object.  The API key should be supplied via the `GEMINI_API_KEY` or
`GOOGLE_API_KEY` environment variables (see `.env.example`).  If no key is provided or the API call fails, a deterministic
similarity‑based fallback is used.  When `SC_N` > 1, results are sampled multiple times and aggregated using majority vote
and average confidence.【814555512604814†L26-L33】

## Database and Persistence

Mapping decisions and session transcripts are stored in a SQLite database via SQLModel (`store/dao.py`).  By default the
database is created at `negotiate.db` in the project root.  You can point the hub at another database by setting
`NEGOTIATE_DB_URL` (e.g. to `sqlite:///./mydb.db` or a PostgreSQL URL).  The `store/models.py` file defines two tables:

- `Mapping` – stores the source IRI, target IRI (if any), decision (`map`/`nomap`), confidence, reasons, model name,
  timestamps and optional token cost fields.
- `SessionLog` – stores the source IRI and a JSON‑encoded transcript of the sampled outputs for post‑hoc analysis.

## Streamlit UI

The `ui/app.py` script provides a simple web front‑end.  It lets you:

* Configure policy parameters (max turns, minimum confidence, enable mediator, candidate limit).
* Choose a reasoning mode (`baseline`, `react` or `rewoo`) and limit the number of internal reasoning steps.
* Run a multi‑turn negotiation by providing a source IRI and a candidate query.
* Run a pair negotiation by typing two words; the UI resolves them to terms before negotiating.
* Browse recent mappings and sessions and view a rich, expandable trace of each step in the dialogue.
* Monitor basic and gold‑set metrics from the hub.

The UI expects the hub URL to be supplied via the `HUB_URL` environment variable or via the sidebar text input.

## Evaluation

The `evaluation/metrics.py` module exposes helpers for computing aggregate statistics over recorded mappings.
`compute_basic_metrics` returns the total number of mappings, counts of `map` and `nomap` decisions, the success rate and
average confidence.  If you provide a list of correct pairs (e.g. from `gold.json`) to `evaluate_against_gold`, it will
compute micro precision, recall and F1.  To have the hub include gold evaluation in its `/metrics` endpoint, set
`GOLDSET_JSON` to the path of your gold file.

## Extending the Demo

- **Use your own ontologies** – drop your OWL files into the `data/` directory and adjust the paths passed to
  `OntologyIndex` in `agents/agent_a_service.py` and `agents/agent_b_service.py`.
- **Customise the prompts** – edit the Markdown files in `prompts/` to tweak how the model reasons or calibrates
  confidence.  The fallback strings in the hub are only used if the file cannot be read.
- **Swap out the LLM** – set `NEGOTIATE_MODEL` to another model supported by the Google Generative AI client or
  adapt `LLMGateway` to call a different provider.  Without a key the similarity fallback continues to work.
- **Integrate new tools** – to expose additional ontology operations to the ReAct/ReWOO reasoners, add new helpers in
  `controller/reasoners.py` and list them in your prompts.

## Testing

Basic unit tests are provided under `tests/`.  You can run them after installing the dependencies with:

```sh
pytest -q
```

The tests cover the ontology parser, the agent services and the negotiation hub’s health and basic negotiation logic.

## License

This project is provided for educational purposes.  Please check the individual files for any author attribution or
license notices and respect them accordingly.