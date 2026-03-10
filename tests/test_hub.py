from fastapi.testclient import TestClient
from controller.negotiation_hub import app

def test_hub_health():
    c = TestClient(app)
    r = c.get("/health")
    assert r.status_code == 200
    assert r.json()["stage"] == "week2"
