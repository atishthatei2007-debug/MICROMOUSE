from __future__ import annotations

from fastapi.testclient import TestClient
from app.main import app


def test_rest_api_workflow():
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200

    presets = client.get("/api/mazes/presets").json()
    assert len(presets) >= 4
    m8 = presets[0]

    # Export .map and re-upload via upload-native
    exp = client.post("/api/mazes/export?fmt=map", json=m8).json()
    up = client.post(
        "/api/mazes/upload-native",
        files={"file": (exp["filename"], exp["content"].encode("utf-8"), "text/plain")},
    )
    assert up.status_code == 200
    assert up.json()["validation"]["valid"] is True

    # Firmware projects & compile
    projs = client.get("/api/firmware/projects").json()
    assert any(p["id"] == "usi-27-default" for p in projs)

    comp = client.post("/api/firmware/compile", json={"project_id": "usi-27-default", "maze_size": 8}).json()
    assert comp["success"] is True

    # Batch simulation API
    sim = client.post(
        "/api/simulation/run-batch",
        json={
            "maze": m8,
            "project_id": "usi-27-default",
            "maze_size_profile": 8,
            "exploration_rounds": 1,
            "speed": 100,
        },
    )
    assert sim.status_code == 200
    body = sim.json()
    assert body["status"] == "COMPLETED"
    assert body["state"]["stats"]["solved"] is True
    assert len(body["move_history"]) > 0
