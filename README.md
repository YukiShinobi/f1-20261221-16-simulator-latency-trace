> **Portfolio review — 28 December 2026:** The review adds frame-inclusive input age, rollback evidence and a regression gate that fails when pairs or baseline inputs are missing. Run the branch examples to see why a fast submission can still lead to a stale image. Implementation review: [#1](https://github.com/YukiShinobi/f1-20261221-16-simulator-latency-trace/pull/1). GitHub Actions passed for the reviewed heads at the time of this documentation update. Review changes are not part of the default branch until integrated.

# Simulator latency trace

Two steering inputs both take **22 ms** to reach the screen. For B the additional 10 ms comes entirely after submission. For C the same regression splits into 8 ms before submission and 2 ms afterwards.

![The first matching frame for input B takes 12 ms in the baseline and 22 ms in the candidate](trace.svg)

## Replay the synthetic comparison

Run with Python 3.10+ and the standard library.

```sh
python latency.py inputs.csv frames.csv --period-us 10000 --budget-us 12000 --baseline inputs.csv baseline.csv
python -m unittest -v
```

Look at `comparison.deltas_us` for the two regressions. Input D disappears in the candidate and F returns. Only the four inputs visible in both runs contribute to the paired statistics. Omit `--baseline` to inspect a single run.

## Capture contract

Use permitted, local UTF-8 CSV exports from the same microsecond clock. The bundled files are invented. Keep other recordings in the ignored `local/` folder. The JSON output includes SHA-256 input hashes.

| CSV | Required fields in order |
| --- | --- |
| Inputs | Unique `input_id`, nondecreasing `steer_us`, signed integer wheel angle `angle_mdeg` in thousandths of a degree |
| Frames | Unique `frame_id`, exact `input_id` carried through the pipeline, `physics_us`, `submit_us`, `present_us` |

Timestamps are nonnegative integer microseconds. Frame presentation must strictly increase. The stages describe recorded timestamps from input sampling through simulation, render submission and presentation. Physical panel response is outside this model.

- Each input uses its first matching presentation. Later frames carrying the same ID still contribute to frame cadence. Unmatched inputs have no measured latency.
- `summary` reports nearest-rank p50 and p95 by stage. `over_budget` groups consecutive inputs above budget. An unknown result breaks the run.
- `frame_gaps` rounds each presentation interval to the nearest number of nominal periods, rounding halves up. A 20 ms gap at 100 Hz suggests one missed slot. Variable refresh or missing instrumentation can change this interpretation.
- The baseline requires the same ordered IDs, angles and relative input times. Positive deltas mean a slower candidate. The worst delta is the largest signed change, even if every input improved.

[Explore the portfolio's synthetic lap replay](https://yuki-motorsport-lab.vercel.app/). This trace runs separately on your machine.
