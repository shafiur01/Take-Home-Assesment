"""Progress events. The dashboard subscribes to a topic (SNS in
production) and moves the bar on every event."""

import random

from ..config import flags
from ..core.errors import ProgressPublishError
from ..services import metrics
from ..storage import repo_jobs
from ..util.logging import get_logger

FAILURE_RATE = 0.04
log = get_logger("progress")


def publish(job_id, page_no, pages_done, total_pages):
    if not flags.PROGRESS_EVENTS:
        return
    if random.random() < FAILURE_RATE:
        metrics.incr("progress.failed")
        raise ProgressPublishError("progress topic unavailable")
    metrics.incr("progress.published")


def publish_for_page(row, page_no):
    job_id = row["job_id"]
    try:
        publish(job_id, page_no, repo_jobs.pages_finished(row), row["total_pages"])
    except ProgressPublishError as exc:
        log.warning("could not publish progress for job %s page %s (%s)", job_id, page_no, exc)
