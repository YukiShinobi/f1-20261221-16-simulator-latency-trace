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

## Check for display rollback before accepting a simulator build

```sh
python latency.py inputs.csv frames.csv --period-us 10000 --budget-us 12000 --baseline inputs.csv baseline.csv --max-regression-us 5000
```

The synthetic candidate returns exit 1 with a JSON report. Both B and C exceed the 5 ms regression allowance, and D disappears. An equal-to-limit delta passes. A run with no paired inputs fails because there is no comparable evidence. The gate measures first-presentation regressions and baseline losses. Recovered inputs do not offset a loss.

`presented_input_age_us` includes every frame, including repeats. The synthetic example has seven presented frames but only five first presentations. A repeated frame can keep an old steering position visible even when first-response latency looks healthy. `stale_presentations` lists frames that display an input captured strictly earlier than a previously displayed input, with the frame IDs and the rewind on the steering clock. Equal capture timestamps cannot establish ordering. This audit assumes all timestamps share one clock, and logged display presentations have accurate input IDs. It cannot observe display behavior between recorded frames.

The display audit and release gate were developed with AI assistance and verified using synthetic captures.
