# Part 1 investigation

## Wrong measurements after a scale change

The memo used sheet size, page count, and page number to look up each area. A second upload at a different scale could reuse the earlier areas while they were cached, for up to an hour by default. The job could show as complete even with wrong areas, and larger jobs could carry more of them into the total. The cache tests only checked reuse at the same scale, and the API smoke test used constant measurements. The fix adds scale to the set fingerprint.

On an eight-page `ARCH_D` upload changed from scale 48 to 96, the starter returned **2,216.70 sq ft** with zero vision calls. The fix returned **1,555.33 sq ft** with eight calls, matching a fresh measurement on all eight pages. An identical scale-96 re-upload still made zero calls. Correcting an affected past total requires a new job ID.

## Different drawings sent as the same page

The sheet letter advanced every 100 pages and the number repeated every 99, so the first duplicate appeared at page 199. In a 500-page `ARCH_D` set at scale 48, 495 renderable pages produced only **491 distinct inputs**. Pages 100 and 199 both measured **82.19 sq ft** under `B-01`. Using the quotient and remainder of the same division for the label brought the count to **495 distinct inputs**. The pair now measures **218.54** and **151.43 sq ft** with the renderer fixes.

The renderer also left page count out of the bytes it sent to vision. Page 1 of the 199- and 200-page sets shared an input and both measured **191.30 sq ft** with the same sheet size and scale. With page count in the input, they measured **292.15** and **265.54 sq ft** respectively. The original test rendered one page twice, so it never compared different pages or sets.

## Retries counted the same page more than once

Each delivery had a different receipt. A failed progress publish came after the result and counter were written, so retrying the page could add another row. Larger jobs made more publish calls and had more chances to hit this. The original receipt test checks for different IDs, and the smoke tests mock progress. The replay test checks that two different receipts still store one result.

The worker keeps the first result for each job page and saves the result, page status, and counter in one transaction. It publishes progress after that commit and logs a failed notification. The saved state is available through the job status API. Jobs with existing duplicate rows need a fresh run to recalculate their totals.

| Case | Before | After |
| --- | --- | --- |
| One failed publish on a 10 sq ft page | 2 rows, 20 sq ft | 1 row, 10 sq ft |
| Progress topic unavailable throughout | 4 rows, 40 sq ft, page failed | 1 row, 10 sq ft, page done |
| Replay after clearing the memo | 2 rows, 35 sq ft, 2 vision calls | 1 row, 10 sq ft, 1 vision call |
| Counter write fails after inserting the result | 1 row, 0 pages done | 0 rows, 0 pages done |

## Failed pages kept jobs open

Completion and progress counted only measured pages. Every 97th page is deliberately corrupt, so larger jobs could hit the timeout after every page had finished. The starter tests checked successful jobs and individual failures separately. Both runners now use the same completion check, and progress counts both outcomes.

In a local 100-page job with a fixed 10 sq ft measurement, page 97 failed once. The job went from **stuck at 99% after 20.001 seconds** to **complete at 100% after 0.027 seconds**. The partial total was 990 sq ft across 99 measured pages.

Replaying the same failed page used to count two failures. It now counts one and sends one progress event. If a later delivery succeeds, it replaces the failed outcome. In the one-page retry test, the counters went from one measured and one failed before the fix to one measured and zero failed.

## Overlapping jobs hit the vision limit

The settings file put `shared_gate` under `[vision]`. The dispatcher read `[flags]` and fell back to `false`, giving each job its own gate. The legacy runner also created a gate per job. Both now share a gate within the process by default. The loader accepts the older key with the same file and environment precedence. A configured capacity of 25 now gives ten permits, the service maximum.

I ran two cold-cache 10-page jobs with vision calls held for 25 ms each. The dispatcher went from **21 HTTP 429s and 21 retries in 0.100 s** to **zero of either in 0.075 s**. The legacy runner went from 20 throttles to zero, with about 0.075 s elapsed in both runs. Both jobs completed and the service admitted at most ten calls in both versions, so those numbers alone hid the contention. A single job had zero throttles. The original limiter tests exercised one gate, and the scheduler smoke test mocked vision.

## Exhausted retries added an extra wait

Both runners slept after the last failed attempt. Four forced timeouts with jitter off went from **150 ms to 70 ms** of scheduled backoff. Both runners now record three retries for four attempts.

## Ruled out

- **Adding up the stored areas.** The eight stored areas summed to 2,216.70 sq ft on the starter, exactly what `job_total` returned. The wrong values were already in the page results.
- **Rejection of corrupt sheets.** The same five pages in the 500-page set were rejected before and after the renderer fix (97, 194, 291, 388, and 485). These are the fixture's expected failures.
- **The shared semaphore.** Turning on the flag in the old dispatcher cut 21 throttles to zero in the same two-job test. The default configuration was selecting separate gates.

## Run the regressions

Run from the repository root with `pytest` installed. The cache numbers compare `18f1a46` with `f7dcec7`, before the renderer changed.

```sh
project=Candidate/takeoff-pipeline
check_revision() (
  revision=$1
  shift
  copy_dir=$(mktemp -d /tmp/takeoff-test.XXXXXXXX) || exit
  git archive "$revision" "$project" | tar -x -C "$copy_dir"
  for regression in "$@"; do
    test_file=${regression%%::*}
    cp "$project/$test_file" "$copy_dir/$project/$test_file" || exit
  done
  cd "$copy_dir/$project" || exit
  python -B -m pytest -q -p no:cacheprovider "$@"
)

cache_test=tests/test_cache.py::test_scale_change_matches_a_cold_run
check_revision 18f1a46 "$cache_test"
check_revision f7dcec7 "$cache_test"
check_revision f7dcec7 \
  tests/test_worker.py::test_large_set_renders_distinct_pages \
  tests/test_worker.py::test_page_count_changes_the_rendered_drawing
check_revision 3ecb36b \
  tests/test_worker.py::test_replayed_page_keeps_the_first_result \
  tests/test_worker.py::test_progress_failure_keeps_the_page_done \
  tests/test_worker.py::test_result_rolls_back_if_updating_the_job_fails
check_revision f5b40f7 \
  tests/test_api.py::test_job_finishes_with_a_corrupt_page \
  tests/test_scheduler.py::test_replayed_failure_leaves_the_other_page_pending \
  tests/test_scheduler.py::test_successful_replay_replaces_the_failed_outcome
check_revision 5d026e5 \
  tests/test_config.py::test_shared_gate_setting_follows_config_precedence \
  tests/test_api.py::test_overlapping_jobs_share_the_vision_gate \
  tests/test_scheduler.py::test_vision_gates_cap_settings_at_the_service_limit \
  tests/test_scheduler.py::test_retry_waits_only_between_attempts
(cd "$project" && python -B -m pytest -q -p no:cacheprovider)
```

The cache test failed on `18f1a46` and passed on `f7dcec7`. Both renderer tests failed on `f7dcec7`. The three replay and write cases failed on `3ecb36b`, the four completion cases failed on `f5b40f7`, and the six gate and retry cases failed on `5d026e5`. With the fixes applied, all 44 tests pass.
