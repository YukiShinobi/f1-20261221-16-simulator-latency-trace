"""Trace steering inputs to the first displayed frame carrying their exact ID."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path


def rows(path, fields, hashes):
    data = path.read_bytes()
    hashes[str(path)] = hashlib.sha256(data).hexdigest()
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(reader, None) != fields.split():
        raise ValueError(f"{path}: expected {fields.replace(' ', ',')}")
    for row in reader:
        if len(row) != len(fields.split()) or any(not s or s != s.strip() for s in row):
            raise ValueError(f"{path}:{reader.line_num}: malformed or missing field")
        yield row


def number(s):
    if not s.isascii() or not s.isdecimal():
        raise ValueError(f"expected unsigned integer, got {s!r}")
    return int(s)


STAGES = ("physics_us", "render_us", "display_us", "total_us")


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return None
    n = len(ordered)
    return {"count": n, "p50": ordered[(n-1)//2], "p95": ordered[(95*n-1)//100],
            "max": ordered[-1]}


def trace(inputs, frames, budget_us, period_us):
    if budget_us < 0 or period_us <= 0:
        raise ValueError("need a nonnegative budget and a positive frame period")
    hashes = {}
    steering = {}
    previous = -1
    for key, timestamp, angle in rows(inputs, "input_id steer_us angle_mdeg", hashes):
        time = number(timestamp)
        if key in steering or time < previous:
            raise ValueError("inputs must have unique IDs in time order")
        degrees = number(angle.removeprefix("-")) * (-1 if angle.startswith("-") else 1)
        steering[key] = dict(input_id=key, steer_us=time, angle_mdeg=degrees, repeats=0)
        previous = time
    if not steering:
        raise ValueError("no steering events")

    frame_ids, stalls = set(), []
    last = None
    latest_visible = None
    stale_presentations = []
    displayed_age = []
    for frame, key, physics, submit, present in rows(
            frames, "frame_id input_id physics_us submit_us present_us", hashes):
        if key not in steering or frame in frame_ids:
            raise ValueError("unknown input or duplicate frame ID")
        frame_ids.add(frame)
        event = steering[key]
        start = event["steer_us"]
        p, s, end = map(number, (physics, submit, present))
        if not start <= p <= s <= end or (last and end <= last[1]):
            raise ValueError(f"{frame}: invalid stage or presentation order")
        if last:
            gap = end - last[1]
            # A gap of 1.5 periods rounds to two display slots.
            skipped = (2 * gap + period_us) // (2 * period_us) - 1
            if skipped > 0:
                stalls.append(dict(after=last[0], before=frame, interval_us=gap,
                                   estimated_skipped_slots=skipped))
        last = frame, end
        age = end - start
        displayed_age.append(age)
        if latest_visible is not None and start < latest_visible["steer_us"]:
            stale_presentations.append(dict(frame_id=frame, input_id=key,
                                            newer_input_id=latest_visible["input_id"],
                                            newer_frame_id=latest_visible["frame_id"],
                                            input_rewind_us=latest_visible["steer_us"] - start))
        else:
            latest_visible = dict(input_id=key, frame_id=frame, steer_us=start)
        if "frame_id" in event:
            event["repeats"] += 1
            continue
        event.update(frame_id=frame, physics_us=p-start, render_us=s-p,
                     display_us=end-s, total_us=end-start,
                     status="over" if end-start > budget_us else "within")

    bursts, missing = [], []
    current = None
    for key, event in steering.items():
        if "frame_id" not in event:
            event.update(status="unmatched")
            missing.append(key)
        if event["status"] != "over":
            current = None
            continue
        if current is None:
            current = dict(first=key, count=0, peak_us=0)
            bursts.append(current)
        current.update(last=key, count=current["count"] + 1,
                       peak_us=max(current["peak_us"], event["total_us"]))
    return dict(input_sha256=hashes, budget_us=budget_us, period_us=period_us,
                events=list(steering.values()), unmatched=missing, over_budget=bursts,
                frame_gaps=stalls, stale_presentations=stale_presentations,
                presented_input_age_us=distribution(displayed_age), summary={stage: distribution(
                    [e[stage] for e in steering.values() if stage in e]) for stage in STAGES})


def compare(baseline, candidate):
    """Use the same replay script for both runs, even if some frames disappeared."""
    def signature(report):
        first = report["events"][0]["steer_us"]
        return [(e["input_id"], e["angle_mdeg"], e["steer_us"] - first)
                for e in report["events"]]

    if signature(baseline) != signature(candidate):
        raise ValueError("input replay scripts differ")
    deltas, lost, recovered = [], [], []
    for a, b in zip(baseline["events"], candidate["events"]):
        key = a["input_id"]
        if "total_us" in a and "total_us" in b:
            deltas.append(dict(input_id=key, **{k: b[k] - a[k] for k in STAGES}))
        elif "total_us" in a:
            lost.append(key)
        elif "total_us" in b:
            recovered.append(key)
    return dict(baseline_sha256=baseline["input_sha256"], lost=lost, recovered=recovered,
                deltas_us=deltas, worst_delta=max(deltas, key=lambda d: d["total_us"], default=None),
                total_delta_us=distribution([d["total_us"] for d in deltas]))


def regression_gate(comparison, max_delta_us):
    """Require paired evidence, no input losses, and bounded per-input regression."""
    if max_delta_us < 0:
        raise ValueError("max regression must be nonnegative")
    paired = comparison["deltas_us"]
    regressions = [d["input_id"] for d in paired if d["total_us"] > max_delta_us]
    lost = comparison["lost"]
    return dict(passed=bool(paired) and not lost and not regressions,
                paired_count=len(paired), lost=lost, over_limit=regressions,
                max_delta_us=max_delta_us)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("frames", type=Path)
    parser.add_argument("--budget-us", type=int, required=True)
    parser.add_argument("--period-us", type=int, required=True)
    parser.add_argument("--baseline", type=Path, nargs=2, metavar=("INPUTS", "FRAMES"))
    parser.add_argument("--max-regression-us", type=int,
                        help="with --baseline, fail if paired delays exceed this limit or an input disappears")
    args = parser.parse_args()
    if args.max_regression_us is not None and args.baseline is None:
        parser.error("--max-regression-us requires --baseline")
    try:
        report = trace(args.inputs, args.frames, args.budget_us, args.period_us)
        if args.baseline:
            ref = trace(*args.baseline, args.budget_us, args.period_us)
            report["comparison"] = compare(ref, report)
        if args.max_regression_us is not None:
            report["gate"] = regression_gate(report["comparison"], args.max_regression_us)
        print(json.dumps(report, indent=2))
        return int("gate" in report and not report["gate"]["passed"])
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
