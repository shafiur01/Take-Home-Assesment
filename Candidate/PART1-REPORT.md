# Part 1 investigation

## Findings ranked by customer impact

Wrong areas can change an estimate, so accuracy comes first. The highest-ranked case could affect every sheet in a job that looked complete. False stalls come next, followed by extra wait time on jobs that can still finish.

### 1. Wrong measurements after a scale change

The memo used sheet size, page count, and page number to look up each area. A second upload with the same sheet size and page count could reuse the earlier areas at a different scale while they were cached, for up to an hour by default. The job could show as complete even with wrong areas, and larger jobs could carry more of them into the total. The cache tests only checked reuse at the same scale, and the API smoke test used constant measurements. The fix adds scale to the set fingerprint.

On an eight-page `ARCH_D` upload changed from scale 48 to 96, the starter returned **2,216.70 sq ft** with zero vision calls. The fix returned **1,555.33 sq ft** with eight calls, matching a fresh measurement on all eight pages. An identical scale-96 re-upload still made zero calls. Correcting an affected past total requires a new job ID.

### 2. Retries counted the same page more than once

Each delivery had a different receipt. A failed progress publish came after the result and counter were written, so retrying the page could add another row. Larger jobs made more publish calls and had more chances to hit this. The original receipt test checks for different IDs, and the smoke tests mock progress. The replay test checks that two different receipts still store one result.

The worker keeps the first result for each job page and saves the result, page status, and counter in one transaction. It publishes progress after that commit and logs a failed notification. The saved state is available through the job status API. Jobs with existing duplicate rows need a fresh run to recalculate their totals.

| Case | Before | After |
| --- | --- | --- |
| One failed publish on a 10 sq ft page | 2 rows, 20 sq ft | 1 row, 10 sq ft |
| Progress topic unavailable throughout | 4 rows, 40 sq ft, page failed | 1 row, 10 sq ft, page done |
| Replay after clearing the memo | 2 rows, 35 sq ft, 2 vision calls | 1 row, 10 sq ft, 1 vision call |
| Counter write fails after inserting the result | 1 row, 0 pages done | 0 rows, 0 pages done |

### 3. Different drawings sent as the same page

The sheet letter advanced every 100 pages and the number repeated every 99, so the first duplicate appeared at page 199. In a 500-page `ARCH_D` set at scale 48, 495 renderable pages produced only **491 distinct inputs**. Pages 100 and 199 both measured **82.19 sq ft** under `B-01`. Using the quotient and remainder of the same division for the label brought the count to **495 distinct inputs**. The pair now measures **218.54** and **151.43 sq ft** with the renderer fixes.

The renderer also left page count out of the bytes it sent to vision. Page 1 of the 199- and 200-page sets shared an input and both measured **191.30 sq ft** with the same sheet size and scale. With page count in the input, they measured **292.15** and **265.54 sq ft** respectively. The original test rendered one page twice, so it never compared different pages or sets.

### 4. Failed pages kept jobs open

Completion and progress counted only measured pages. Every 97th page is deliberately corrupt, so larger jobs could hit the timeout after every page had finished. The starter tests checked successful jobs and individual failures separately. Both runners now use the same completion check, and progress counts both outcomes.

In a local 100-page job with a fixed 10 sq ft measurement, page 97 failed once. The job went from **stuck at 99% after 20.001 seconds** to **complete at 100% after 0.027 seconds**. The partial total was 990 sq ft across 99 measured pages.

Replaying the same failed page used to count two failures. It now counts one and sends one progress event. If a later delivery succeeds, it replaces the failed outcome. In the one-page retry test, the counters went from one measured and one failed before the fix to one measured and zero failed.

### 5. Overlapping jobs hit the vision limit

The settings file put `shared_gate` under `[vision]`. The dispatcher read `[flags]` and fell back to `false`, giving each job its own gate. The legacy runner also created a gate per job. Both now share a gate within the process by default. The loader accepts the older key with the same file and environment precedence. A configured capacity of 25 now gives ten permits, the service maximum.

I ran two cold-cache 10-page jobs with vision calls held for 25 ms each. The dispatcher went from **21 HTTP 429s and 21 retries in 0.100 s** to **zero of either in 0.075 s**. The legacy runner went from 20 throttles to zero, with about 0.075 s elapsed in both runs. Both jobs completed and the service admitted at most ten calls in both versions, so those numbers alone hid the contention. A single job had zero throttles. The original limiter tests exercised one gate, and the scheduler smoke test mocked vision.

### 6. Exhausted retries added an extra wait

Both runners slept after the last failed attempt. This affected pages that exhausted their retry budget. The starter tested the delay formula and a retry that eventually succeeded. Four forced timeouts with jitter off went from **150 ms to 70 ms** of scheduled backoff. Both runners now record three retries for four attempts.

## Ruled out

- **Adding up the stored areas.** The eight stored areas summed to 2,216.70 sq ft on the starter, exactly what `job_total` returned. The wrong values were already in the page results.
- **Rejection of corrupt sheets.** The same five pages in the 500-page set were rejected before and after the renderer fix (97, 194, 291, 388, and 485). These are the fixture's expected failures.
- **The shared semaphore.** Turning on the flag in the old dispatcher cut 21 throttles to zero in the same two-job test. The default configuration was selecting separate gates.

## Run the regressions

Run from the repository root with `pytest` installed. The first run uses the original suite. The second copies in the final tests and runs them against the starter implementation. The third tests the fixed code. The measurements above were taken as each fix landed. The cache numbers compare `18f1a46` with `f7dcec7`, before the renderer changed.

```sh
project=Candidate/takeoff-pipeline
starter_dir=$(mktemp -d /tmp/takeoff-starter.XXXXXXXX)
git archive 18f1a46 "$project" | tar -x -C "$starter_dir"

(cd "$starter_dir/$project" && python -B -m pytest -q -p no:cacheprovider)
cp "$project"/tests/test_*.py "$starter_dir/$project/tests/"
(cd "$starter_dir/$project" && python -B -m pytest -q -p no:cacheprovider) || test "$?" -eq 1
(cd "$project" && python -B -m pytest -q -p no:cacheprovider)
```

The original suite passed all 28 tests. With the new tests added, 16 failed and 28 passed. The fixed tree passed all 44.

## How this would work on AWS

I would route all callers that share the vision account through one service with access to the vision credentials. A DynamoDB table in one Region would hold ten slots for that vision account, shared by every job and environment. Claim a free slot with a conditional write before calling vision, and release it with a condition on the owner ID. Queue work when slots are full. If a call times out, reclaim its slot after confirming it has ended or after a known service-side time limit has passed from the last possible send. A `Map` concurrency cap applies within its own run. [AWS distributed semaphore example](https://aws.amazon.com/blogs/compute/controlling-concurrency-in-distributed-systems-using-aws-step-functions/) · [Step Functions Map concurrency](https://docs.aws.amazon.com/step-functions/latest/dg/state-map-distributed.html)

- **Memo.** Use a shared store keyed by rendered content, scale, and measurement version. Check expiry on reads because DynamoDB TTL deletion can lag. [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html)
- **Results and job state.** Use a conditional DynamoDB transaction to record each `(job_id, page_no)` outcome and update the job counters together. Only a page state transition changes the counters. Settle the job when measured plus failed equals the requested count. [DynamoDB transactions](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis.html)
- **Progress events.** Publish from committed job updates through DynamoDB Streams. Retry delivery separately and use a job version so duplicate or late events cannot move progress backward. [DynamoDB Streams with Lambda](https://docs.aws.amazon.com/lambda/latest/dg/with-ddb.html)

## Customer Success note

Thanks for flagging the change in your takeoffs. In testing, we found cases where a changed drawing reused an earlier measurement, where the same sheet was counted twice, and where a job looked stuck after it had finished processing. Once the update is available, start a fresh takeoff for any affected plan. Check the drawing scale and the number of sheets measured before using the total. If a sheet couldn’t be measured, the total covers the sheets we could read.

## Confidence and next check

I’m confident in the local reproductions. Without affected job IDs or production timings, I can’t tell which defects those accounts hit or whether there are other causes. I suspect the dashboards may have emphasized completed jobs and missed delays between attempts. I’d compare a slow window with a quiet one using per-page 429s, retries, gate wait, and the time between the last page outcome and job completion. If slow jobs show zero 429s, negligible gate wait and retry time, and prompt completion after the last page, I’d shift the latency investigation to rendering, storage, or the API.
