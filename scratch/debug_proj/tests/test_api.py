from fastapi.testclient import TestClient
from backend.main import app
client = TestClient(app)

def test_health():
    res = client.get("/health")
    assert res.json()["status"] == "healthy"
