# Part 1 investigation

## Wrong measurements after a scale change

The memo used sheet size, page count, and page number to look up each area. A second upload at a different scale could reuse the earlier areas while they were cached, for up to an hour by default. The job could show as complete even with wrong areas, and larger jobs could carry more of them into the total. The cache tests only checked reuse at the same scale, and the API smoke test used constant measurements. The fix adds scale to the set fingerprint.

On an eight-page `ARCH_D` upload changed from scale 48 to 96, the starter returned **2,216.70 sq ft** with zero vision calls. The fix returned **1,555.33 sq ft** with eight calls, matching a fresh measurement on all eight pages. An identical scale-96 re-upload still made zero calls. Correcting an affected past total requires a new job ID.

## Ruled out

- **Adding up the stored areas.** The eight stored areas summed to 2,216.70 sq ft on the starter, exactly what `job_total` returned. The wrong values were already in the page results.

## Run the regression

From the repository root, with `pytest` installed, run the same test against a starter copy and the working tree.

```sh
project=Candidate/takeoff-pipeline
regression=tests/test_cache.py::test_scale_change_matches_a_cold_run
test_file=${regression%%::*}
starter_dir=$(mktemp -d /tmp/takeoff-before.XXXXXXXX)
git archive 18f1a46 "$project" | tar -x -C "$starter_dir"
cp "$project/$test_file" "$starter_dir/$project/$test_file"

(cd "$starter_dir/$project" && python -B -m pytest -q -p no:cacheprovider "$regression")
(cd "$project" && python -B -m pytest -q -p no:cacheprovider "$regression")
(cd "$project" && python -B -m pytest -q -p no:cacheprovider)
```

The starter failed the regression at the total comparison. The fix passed it and all 29 tests in the suite.
