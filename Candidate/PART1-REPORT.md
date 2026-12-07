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

## Ruled out

- **Adding up the stored areas.** The eight stored areas summed to 2,216.70 sq ft on the starter, exactly what `job_total` returned. The wrong values were already in the page results.
- **Rejection of corrupt sheets.** The same five pages in the 500-page set were rejected before and after the renderer fix (97, 194, 291, 388, and 485). These are the fixture's expected failures.

## Run the regressions

Run from the repository root with `pytest` installed. The cache numbers compare `18f1a46` with `f7dcec7`, before the renderer changed.

```sh
project=Candidate/takeoff-pipeline
check_revision() (
  revision=$1
  shift
  test_file=${1%%::*}
  copy_dir=$(mktemp -d /tmp/takeoff-test.XXXXXXXX) || exit
  git archive "$revision" "$project" | tar -x -C "$copy_dir"
  cp "$project/$test_file" "$copy_dir/$project/$test_file" || exit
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
(cd "$project" && python -B -m pytest -q -p no:cacheprovider)
```

The cache test failed on `18f1a46` and passed on `f7dcec7`. Both renderer tests failed on `f7dcec7`. All three replay and failure tests failed on `3ecb36b`. With the fixes applied, all 34 tests pass.
