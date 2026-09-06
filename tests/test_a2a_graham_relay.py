from __future__ import annotations

import asyncio

from server import senior_api as api


def test_a2a_to_graham_uses_remote_queue(monkeypatch):
    captured = {}

    def fake_enqueue(job_id, envelope):
        captured["job_id"] = job_id
        captured["envelope"] = envelope
        return api.JobOut(job_id=job_id, status="queued", location=f"/status/{job_id}")

    monkeypatch.setattr(api, "_enqueue_graham_job", fake_enqueue)
    payload = api.A2AIn.model_validate({
        "id": "g1",
        "from": "senior",
        "to": "graham",
        "intent": "consult",
        "payload": {"question": "GGAL"},
    })
    job = asyncio.run(api.crear_a2a(payload))
    assert job.status == "queued"
    assert captured["envelope"].to_agent == "graham"


def test_run_graham_job_waits_for_remote_result(monkeypatch):
    calls = []

    def fake_request_json(method, url, payload=None, timeout=15):
        calls.append((method, url))
        if method == "POST":
            return {"job_id": "remote-1"}
        return {"job_id": "remote-1", "status": "done", "result": {"success": True, "response": "ok"}}

    monkeypatch.setattr(api, "_request_json", fake_request_json)
    monkeypatch.setattr(api, "_semaphore", __import__("threading").Semaphore(1))
    api._jobs["local-1"] = {"job_id": "local-1", "status": "queued", "created_at": 0}
    payload = api.A2AIn.model_validate({
        "id": "g2",
        "from": "senior",
        "to": "graham",
        "intent": "consult",
        "payload": {"question": "GGAL"},
    })
    api._run_graham_job("local-1", payload)
    assert api._jobs["local-1"]["status"] == "done"
    assert api._jobs["local-1"]["result"]["response"] == "ok"
    assert calls[0][0] == "POST"
    assert calls[1][0] == "GET"
