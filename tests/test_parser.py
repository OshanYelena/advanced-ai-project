from agents.parsers.ontology_parser import OntologyIndex
def test_index_demo():
    idx = OntologyIndex(ontology_path="data/missing.owl")
    assert len(idx.terms) >= 2
