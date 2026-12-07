from unittest.mock import patch

import pytest

from takeoff.api.schemas import build_job
from takeoff.cache import memo
from takeoff.core.errors import RenderError, StorageBusy
from takeoff.core.models import Measurement, PageContext
from takeoff.core.retry import RetryPolicy
from takeoff.scheduler import dispatcher
from takeoff.services import limiter, metrics
from takeoff.storage import repo_jobs, repo_pages, repo_results
from takeoff.workers import handler, render
from takeoff.workers.page_worker import process_page


def _ctx(job, page_no, attempt=1, rid="rid-1"):
    return PageContext(job=job, page_no=page_no, attempt=attempt, invocation_id=rid, gate=limiter.local(4))


def test_single_page_produces_a_result(db):
    job = build_job("w-1", 1)
    repo_jobs.create(db, job)
    with patch("takeoff.workers.page_worker.progress.publish"):
        measurement = process_page(db, _ctx(job, 1))
    assert measurement.area_sqft > 0
    assert len(repo_results.rows(db, "w-1")) == 1
    assert repo_jobs.get(db, "w-1")["pages_done"] == 1


def test_corrupt_page_is_rejected(db):
    job = build_job("w-2", 100)
    repo_jobs.create(db, job)
    with pytest.raises(RenderError):
        process_page(db, _ctx(job, 97))


def test_render_is_stable_for_the_same_page():
    job = build_job("w-3", 10)
    assert render.render_page(job, 4).data == render.render_page(job, 4).data


def test_large_set_renders_distinct_pages():
    job = build_job("large-set", 500)
    pages = [
        render.render_page(job, page_no)
        for page_no in range(1, job.total_pages + 1)
        if page_no % render.CORRUPT_EVERY != 0
    ]
    assert len({page.data for page in pages}) == len(pages)


def test_page_count_changes_the_rendered_drawing():
    shorter = build_job("short-set", 199)
    longer = build_job("long-set", 200)
    assert render.render_page(shorter, 1).data != render.render_page(longer, 1).data


def test_receipts_are_unique_per_invocation():
    """Two deliveries of the same page must not collide in the results
    table, otherwise the second delivery is silently dropped."""
    job = build_job("w-4", 10)
    a = _ctx(job, 5, attempt=1, rid="aaa").receipt
    b = _ctx(job, 5, attempt=2, rid="bbb").receipt
    assert a != b
    assert len(a) == 24


def test_replayed_page_keeps_the_first_result(db):
    job = build_job("w-4", 1)
    repo_jobs.create(db, job)
    first = _ctx(job, 1, rid="first")
    replay = _ctx(job, 1, attempt=2, rid="replay")
    assert first.receipt != replay.receipt

    with patch(
        "takeoff.workers.page_worker.vision_client.analyze",
        side_effect=[Measurement(10.0), Measurement(25.0)],
    ) as analyze, patch("takeoff.workers.page_worker.progress.publish") as publish:
        original = process_page(db, first)
        memo.clear()
        returned = process_page(db, replay)

    assert repo_results.rows(db, job.job_id) == [(1, 10.0)]
    assert repo_jobs.get(db, job.job_id)["pages_done"] == 1
    assert returned == original
    assert analyze.call_count == publish.call_count == 1


def test_progress_failure_keeps_the_page_done(db):
    job = build_job("progress-failure", 1)
    repo_jobs.create(db, job)
    policy = RetryPolicy(max_attempts=4, base_s=0.0, cap_s=0.0, jitter=False)

    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch(
        "takeoff.workers.progress.FAILURE_RATE", 1.0
    ):
        ok = dispatcher.run_page(db, job, 1, limiter.local(1), policy)

    assert repo_results.rows(db, job.job_id) == [(1, 10.0)]
    assert ok is True
    row = repo_jobs.get(db, job.job_id)
    assert (row["pages_done"], row["pages_failed"]) == (1, 0)
    assert repo_pages.get(db, job.job_id, 1) == {"page_no": 1, "status": "done", "attempts": 1}
    assert metrics.counter("progress.failed") == 1


def test_result_rolls_back_if_updating_the_job_fails(db):
    job = build_job("counter-write-failure", 1)
    repo_jobs.create(db, job)

    with patch("takeoff.workers.page_worker.vision_client.analyze", return_value=Measurement(10.0)), patch.object(
        repo_jobs, "increment_done", side_effect=StorageBusy("job update unavailable")
    ):
        with pytest.raises(StorageBusy):
            process_page(db, _ctx(job, 1))

    assert repo_results.rows(db, job.job_id) == []
    assert repo_jobs.get(db, job.job_id)["pages_done"] == 0
    assert repo_pages.get(db, job.job_id, 1)["status"] == "pending"


def test_handler_builds_a_context_with_a_request_id(db):
    job = build_job("w-5", 2)
    repo_jobs.create(db, job)
    with patch("takeoff.workers.page_worker.progress.publish"):
        measurement = handler.invoke(db, job, 2, 1, limiter.local(2))
    assert measurement.area_sqft > 0
