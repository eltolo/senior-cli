from __future__ import annotations

import asyncio

from server import senior_api as api


def test_a2a_consult_maps_to_ask(monkeypatch):
    captured = {}

    def fake_enqueue(job_id, cmd, extra=None):
        captured["job_id"] = job_id
        captured["cmd"] = cmd
        captured["extra"] = extra
        return api.JobOut(job_id=job_id, status="queued", location=f"/status/{job_id}")

    monkeypatch.setattr(api, "_enqueue_job", fake_enqueue)
    payload = api.A2AIn.model_validate({
        "id": "msg-1",
        "from": "graham",
        "to": "senior",
        "intent": "consult",
        "payload": {"question": "qué familias?", "project": "Graham", "session": "s1"},
    })

    job = asyncio.run(api.crear_a2a(payload))
    assert job.status == "queued"
    assert captured["cmd"][1] == "ask"
    assert captured["cmd"][2] == "qué familias?"
    assert captured["extra"]["a2a"]["intent"] == "consult"


def test_a2a_request_review_maps_to_review(monkeypatch):
    captured = {}

    def fake_enqueue(job_id, cmd, extra=None):
        captured["cmd"] = cmd
        return api.JobOut(job_id=job_id, status="queued", location=f"/status/{job_id}")

    monkeypatch.setattr(api, "_enqueue_job", fake_enqueue)
    payload = api.A2AIn.model_validate({
        "id": "msg-2",
        "from": "graham",
        "to": "senior",
        "intent": "request_review",
        "payload": {"file_path": "foo.py"},
    })

    job = asyncio.run(api.crear_a2a(payload))
    assert job.status == "queued"
    assert captured["cmd"][1] == "review"
    assert captured["cmd"][2] == "foo.py"
