import time
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from takeoff.api import app
from takeoff.config import flags
from takeoff.config.loader import load
from takeoff.core.errors import NotFound, ValidationError
from takeoff.core.models import Measurement
from takeoff.scheduler import legacy_runner, orchestrator
from takeoff.services import limiter, vision


def test_submit_then_poll_to_completion(db):
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(12.5)), patch(
        "takeoff.workers.page_worker.progress.publish"
    ):
        body = app.submit_job(db, {"job_id": "api-1", "total_pages": 6})
        assert body["status"] == "running"
        assert body["created_at"].endswith("Z")
        final = app.wait(db, "api-1")
    assert final["status"] == "complete"
    assert final["progress_pct"] == 100.0
    totals = app.get_totals(db, "api-1")
    assert totals["measured_pages"] == 6
    assert totals["total"] == pytest.approx(75.0)


@pytest.mark.parametrize("use_legacy_runner", [False, True], ids=["dispatcher", "legacy"])
def test_job_finishes_with_a_corrupt_page(db, monkeypatch, use_legacy_runner):
    settings = load(environ={"TAKEOFF_SCHEDULER__COMPLETION_TIMEOUT_S": "0.5"})
    monkeypatch.setattr(flags, "LEGACY_RUNNER", use_legacy_runner)
    monkeypatch.setattr(orchestrator, "settings", settings)
    monkeypatch.setattr(legacy_runner, "settings", settings)
    monkeypatch.setattr("random.random", lambda: 0.5)

    job_id = f"mixed-job-{use_legacy_runner}"
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)):
        app.submit_job(db, {"job_id": job_id, "total_pages": 100})
        final = app.wait(db, job_id, timeout_s=2)

    assert final["status"] == "complete", final
    assert (final["pages_done"], final["pages_failed"], final["progress_pct"]) == (99, 1, 100.0)
    totals = app.get_totals(db, job_id)
    assert (totals["measured_pages"], totals["failed_pages"], totals["total"]) == (99, 1, 990.0)


@pytest.mark.parametrize("use_legacy_runner", [False, True], ids=["dispatcher", "legacy"])
def test_overlapping_jobs_share_the_vision_gate(db, monkeypatch, use_legacy_runner):
    first_call = Event()

    def hold_call(_):
        first_call.set()
        time.sleep(0.04)

    monkeypatch.setattr(flags, "LEGACY_RUNNER", use_legacy_runner)
    monkeypatch.setattr(limiter, "_registry", {})
    monkeypatch.setattr(vision, "time", SimpleNamespace(sleep=hold_call))
    monkeypatch.setattr("random.random", lambda: 0.5)

    first = f"overlap-first-{use_legacy_runner}"
    second = f"overlap-second-{use_legacy_runner}"
    app.submit_job(db, {"job_id": first, "total_pages": 10, "scale": 48})
    assert first_call.wait(timeout=2)
    app.submit_job(db, {"job_id": second, "total_pages": 10, "scale": 96})
    jobs = [app.wait(db, job_id, timeout_s=3) for job_id in (first, second)]

    assert vision.SERVICE.throttled_count == 0
    assert [(job["status"], job["pages_done"]) for job in jobs] == [("complete", 10)] * 2


def test_submit_is_idempotent_per_job_id(db):
    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(1.0)), patch(
        "takeoff.workers.page_worker.progress.publish"
    ):
        first = app.submit_job(db, {"job_id": "api-2", "total_pages": 3})
        second = app.submit_job(db, {"job_id": "api-2", "total_pages": 3})
        app.wait(db, "api-2")
    assert first["job_id"] == second["job_id"]


def test_unknown_job_is_not_found(db):
    with pytest.raises(NotFound):
        app.get_job(db, "nope")


def test_bad_scale_is_rejected(db):
    with pytest.raises(ValidationError):
        app.submit_job(db, {"job_id": "api-3", "total_pages": 3, "scale": 50})
