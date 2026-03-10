import pytest
from fastapi.testclient import TestClient

from agents.agent_a_service import app as app_a
from agents.agent_b_service import app as app_b
from controller.negotiation_hub import app as hub_app


@pytest.fixture
def client_a():
    return TestClient(app_a)

@pytest.fixture
def client_b():
    return TestClient(app_b)

@pytest.fixture
def client_hub():
    return TestClient(hub_app)


def test_agent_a_health(client_a):
    r = client_a.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "Agent A Service"


def test_agent_b_health(client_b):
    r = client_b.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "Agent B Service"


def test_hub_health(client_hub):
    r = client_hub.get("/health")
    assert r.status_code == 200
    assert "Negotiation Hub" in r.json()["service"]


def test_agent_a_terms(client_a):
    r = client_a.get("/terms")
    assert r.status_code == 200
    data = r.json()
    assert "items" in data
    assert len(data["items"]) > 0


def test_agent_a_search(client_a):
    r = client_a.get("/search?q=Hotel")
    assert r.status_code == 200
    items = r.json()["items"]
    assert any("Hotel" in t["label"] for t in items)
