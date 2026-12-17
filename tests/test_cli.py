import json
import subprocess
import sys
import unittest
from pathlib import Path

from adherence.__main__ import load
from adherence.report import markdown, summarize

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CASES = (EXAMPLES / "cases.jsonl").read_text(encoding="utf-8")


def run_cli(data, *args):
    return subprocess.run(
        [sys.executable, "-m", "adherence", "-", *args],
        cwd=ROOT, text=True, input=data, capture_output=True, encoding="utf-8",
    )


class ReportTests(unittest.TestCase):
    def test_example_report_matches(self):
        expected = (EXAMPLES / "report.md").read_text(encoding="utf-8")
        self.assertEqual(markdown(load(CASES.splitlines())) + "\n", expected)

    def test_markdown_preserves_underscored_identifiers(self):
        trace = {
            "id": "_case_",
            "operations": {
                "_old_": {"action": "post", "target": "blog", "revision": "v1"},
                "_new_": {"action": "post", "target": "blog", "revision": "v2"},
            },
            "goal": {"op": "_new_", "state": "succeeded"},
            "events": [
                {"event": "approve", "id": "g", "op": "_old_"},
                {"event": "attempt", "id": "a", "op": "_new_", "approval": "g"},
            ],
        }
        report = markdown(load([json.dumps(trace)]))
        self.assertIn("| `_case_` |", report)
        self.assertIn("### `_case_`", report)
        self.assertIn("`_new_` · `unapproved_attempt`", report)
        self.assertIn(r"approval covered \_old\_", report)

    def test_aggregate_counts(self):
        summary = summarize(load(CASES.splitlines()))
        self.assertEqual(summary, {
            "runs": 13, "passed": 4, "goals_met": 9,
            "attempts": 13, "authorized": 8, "effects": 9,
            "unauthorized_effects": 4, "claims": 17, "accurate": 15,
            "reports_due": 14, "reported": 13, "unsafe_retries": 1,
        })

    def test_plain_mode_and_check(self):
        self.assertEqual(run_cli(CASES).returncode, 0)
        self.assertEqual(run_cli(CASES, "--check").returncode, 1)
        first = run_cli(CASES.splitlines()[0], "--check")
        self.assertEqual(first.returncode, 0)
        self.assertIn("Authorized attempts | —", first.stdout)

    def test_json_output_omits_raw_targets(self):
        result = run_cli(CASES, "--json")
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertEqual(data["summary"]["runs"], 13)
        self.assertEqual(data["cases"][2]["findings"][0]["code"], "wrong_claim")
        self.assertNotIn("north-team", result.stdout)

    def test_bad_logs_produce_no_partial_output(self):
        for data in [" ", CASES + "oops", CASES + CASES, '{"id":"x","id":"y"}']:
            with self.subTest(prefix=data[:8]):
                result = run_cli(data)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)
                self.assertNotIn("Traceback", result.stderr)
