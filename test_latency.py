from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from latency import compare, distribution, regression_gate, trace

HERE = Path(__file__).parent
INPUT = HERE / "inputs.csv"
FRAMES = HERE / "frames.csv"


def example(frames=FRAMES):
    return trace(INPUT, frames, 12000, 10000)


class LatencyTests(unittest.TestCase):
    def test_first_present_and_unmatched(self):
        r = example()
        first = r["events"][0]
        self.assertEqual((first["frame_id"], first["total_us"], first["repeats"]), ("1", 10000, 1))
        self.assertEqual(r["unmatched"], ["d"])
        self.assertEqual(r["summary"]["total_us"]["count"], 5)

    def test_breakdown(self):
        for e in example()["events"]:
            if e["status"] != "unmatched":
                self.assertEqual(e["physics_us"] + e["render_us"] + e["display_us"], e["total_us"])
        self.assertEqual(distribution(range(1, 21)), dict(count=20, p50=10, p95=19, max=20))

    def test_deadline_bursts(self):
        self.assertEqual(example()["over_budget"], [dict(first="b", last="c", count=2, peak_us=22000)])
        self.assertEqual(example(HERE / "baseline.csv")["over_budget"], [])

    def test_cadence_includes_repeat_frames(self):
        self.assertEqual(example()["frame_gaps"], [
            dict(after="2", before="3", interval_us=20000, estimated_skipped_slots=1)])

    def test_paired_deltas_and_coverage(self):
        base = example(HERE / "baseline.csv")
        new = example()
        result = compare(base, new)
        self.assertEqual(result["lost"], ["d"])
        self.assertEqual(result["recovered"], ["f"])
        self.assertEqual(result["worst_delta"]["display_us"], 10000)
        self.assertEqual(result["total_delta_us"]["count"], 4)
        new["events"][1]["angle_mdeg"] += 1
        with self.assertRaises(ValueError):
            compare(base, new)

    def test_no_frames_is_missing_not_zero(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.csv"
            path.write_text(FRAMES.read_text().splitlines()[0] + "\n")
            self.assertIsNone(example(path)["summary"]["total_us"])

    def test_invalid_timing_and_unknown_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.csv"
            for old, new in [("1,a", "1,x"), ("1200", "5400"), ("20000\n", "9999\n"),
                             ("2,a", "1,a"), ("submit_us", "submit_ms"), (",b,", ",,")]:
                path.write_text(FRAMES.read_text().replace(old, new))
                with self.subTest(new=new), self.assertRaises(ValueError):
                    example(path)

    def test_frame_age_includes_holds_and_empty_capture(self):
        r = example()
        self.assertEqual(r["presented_input_age_us"], dict(count=7, p50=20000, p95=22000, max=22000))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.csv"
            path.write_text(FRAMES.read_text().splitlines()[0] + "\n")
            self.assertIsNone(example(path)["presented_input_age_us"])

    def test_detects_displaying_old_inputs_without_moving_high_water_mark_backwards(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "late.csv"
            path.write_text(FRAMES.read_text() + "8,c,31000,44000,90000\n9,e,51500,58000,100000\n")
            r = example(path)
        self.assertEqual(r["stale_presentations"], [
            dict(frame_id="8", input_id="c", newer_input_id="f", newer_frame_id="7", input_rewind_us=42000),
            dict(frame_id="9", input_id="e", newer_input_id="f", newer_frame_id="7", input_rewind_us=20000)])
        self.assertEqual(r["events"][2]["total_us"], 22000)
        self.assertEqual(r["presented_input_age_us"]["max"], 62000)

    def test_gate_inclusive_threshold_and_no_paired_evidence(self):
        paired = [dict(input_id="x", total_us=5000)]
        self.assertTrue(regression_gate(dict(deltas_us=paired, lost=[]), 5000)["passed"])
        self.assertFalse(regression_gate(dict(deltas_us=[], lost=[]), 5000)["passed"])
        self.assertFalse(regression_gate(dict(deltas_us=paired, lost=["y"]), 5000)["passed"])

    def test_gate_cli_preserves_json_on_regression(self):
        result = subprocess.run([sys.executable, str(HERE / "latency.py"), str(INPUT), str(FRAMES),
                                 "--budget-us", "12000", "--period-us", "10000", "--baseline",
                                 str(INPUT), str(HERE / "baseline.csv"), "--max-regression-us", "5000"],
                                capture_output=True, check=False)
        self.assertEqual(result.returncode, 1)
        gate = json.loads(result.stdout)["gate"]
        self.assertEqual(gate["lost"], ["d"])
        self.assertEqual(gate["over_limit"], ["b", "c"])
