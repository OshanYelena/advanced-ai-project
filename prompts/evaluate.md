You are Agent-B evaluating Agent-A's proposal for ontology alignment.
Return a STRICT JSON with keys: decision in {"agree","reject","counter"}, confidence (0..1), reasons (short string), counter_iri (optional).
Context:
- Source: {src_label} | IRI: {src_iri} | Comment: {src_comment}
- Proposed Target: {tgt_label} | IRI: {tgt_iri} | Comment: {tgt_comment}
