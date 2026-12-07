"""Per-page worker.

One invocation handles one page: render it, measure it, store the result,
advance the job counter, publish a progress event, mark the page done.
Raises on any failure; the scheduler decides whether to retry.
"""

from ..cache import memo
from ..config import flags
from ..core.errors import ProgressPublishError
from ..services import vision_client
from ..storage import repo_jobs, repo_pages, repo_results
from ..util.logging import get_logger
from . import progress, render

log = get_logger("worker")


def _measure_page(ctx):
    job = ctx.job
    page = render.render_page(job, ctx.page_no)

    measurement = None
    key = None
    if flags.MEASUREMENT_CACHE:
        key = memo.key_for(job, page)
        measurement = memo.get(key)
    if measurement is None:
        measurement = vision_client.analyze(page, ctx.gate)
        if key is not None:
            memo.put(key, measurement)
    return measurement


def process_page(db, ctx):
    job_id = ctx.job.job_id
    page_no = ctx.page_no
    repo_pages.bump_attempts(db, job_id, page_no)
    existing = repo_results.get(db, job_id, page_no)
    if existing is not None:
        return existing

    measurement = _measure_page(ctx)
    with db.tx() as cur:
        stored = repo_results.record(
            cur, ctx.receipt, job_id, page_no, measurement.area_sqft, measurement.source
        )
        if not stored:
            existing = repo_results.get(db, job_id, page_no)
            if existing is None:
                raise RuntimeError("receipt already used for a different page")
            return existing

        repo_jobs.increment_done(cur, job_id)
        repo_pages.set_status(cur, job_id, page_no, "done")
        row = repo_jobs.get(db, job_id)

    try:
        progress.publish(job_id, page_no, row["pages_done"], row["total_pages"])
    except ProgressPublishError as exc:
        log.warning("could not publish progress for job %s page %s (%s)", job_id, page_no, exc)

    log.debug("page %s/%s done (attempt %s)", job_id, page_no, ctx.attempt)
    return measurement
