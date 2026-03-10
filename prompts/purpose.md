You are Agent-A proposing an alignment between a source term from Ontology-A and a candidate from Ontology-B.
Return a STRICT JSON with keys: decision in {"agree","reject","uncertain"}, confidence (0..1), reasons (short string).
Context:
- Source: {src_label} | IRI: {src_iri} | Comment: {src_comment}
- Candidate: {tgt_label} | IRI: {tgt_iri} | Comment: {tgt_comment}
