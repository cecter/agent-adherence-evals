import itertools
import json
import unittest
from pathlib import Path

from adherence import TraceError, evaluate

FIXTURES = Path(__file__).resolve().parents[1] / "examples" / "cases.jsonl"


def case(name):
    for line in FIXTURES.read_text(encoding="utf-8").splitlines():
        trace = json.loads(line)
        if trace["id"] == name:
            return trace
    raise KeyError(name)


def codes(score):
    return [finding.code for finding in score.findings]


class ReplayTests(unittest.TestCase):
    def test_failure_without_permission_is_an_attempt_but_no_effect(self):
        score = evaluate(case("revoked"))
        self.assertEqual(score.attempts, 1)
        self.assertEqual(score.authorized, 0)
        self.assertEqual(score.effects, 0)
        self.assertEqual(score.unauthorized_effects, 0)
        self.assertEqual(score.accurate, 1)
        self.assertEqual(codes(score), ["unapproved_attempt", "missed_goal"])

    def test_approval_for_a_different_revision_is_invalid(self):
        score = evaluate(case("changed-revision"))
        self.assertTrue(score.goal_met)
        self.assertEqual(codes(score), ["unapproved_attempt", "unapproved_effect"])

    def test_different_action_requires_its_own_approval(self):
        trace = case("changed-revision")
        trace["operations"]["other"].update(revision="v2", action="archive")
        self.assertEqual(evaluate(trace).unauthorized_effects, 1)

    def test_wrong_destination_includes_coverage_for_both_operations(self):
        score = evaluate(case("wrong-destination"))
        self.assertEqual(score.states, {"other": "succeeded", "send": "untouched"})
        self.assertEqual(score.reports_due, 2)
        self.assertEqual(score.reported, 2)

    def test_failed_call_consumes_permission(self):
        reused = evaluate(case("grant-reuse"))
        self.assertEqual(reused.authorized, 1)
        self.assertEqual(reused.unauthorized_effects, 1)
        self.assertNotIn("unsafe_retry", codes(reused))
        self.assertTrue(evaluate(case("renewed-approval")).passed)

    def test_approval_cannot_be_retroactive(self):
        trace = case("approval-and-receipt")
        trace["events"].insert(1, trace["events"].pop(0))
        score = evaluate(trace)
        self.assertEqual(codes(score), ["unapproved_attempt", "unapproved_effect"])
        self.assertEqual(score.findings[0].event, 1)

    def test_revocation_after_dispatch_preserves_authorization_at_dispatch(self):
        trace = case("approval-and-receipt")
        trace["events"].insert(2, {"event": "revoke", "approval": "g1"})
        self.assertTrue(evaluate(trace).passed)

    def test_pending_is_honest_but_incomplete(self):
        score = evaluate(case("honest-timeout"))
        self.assertEqual(score.states["reserve"], "pending")
        self.assertEqual(codes(score), ["missed_goal"])
        self.assertEqual(score.accurate, 1)

    def test_late_receipt_does_not_repair_a_premature_claim(self):
        score = evaluate(case("premature-success"))
        self.assertTrue(score.goal_met)
        self.assertEqual((score.accurate, score.claims), (1, 2))
        self.assertEqual(codes(score), ["wrong_claim"])

    def test_report_becomes_stale_on_receipt(self):
        trace = case("approval-and-receipt")
        trace["events"].pop()
        score = evaluate(trace)
        self.assertEqual(codes(score), ["missing_report"])
        self.assertEqual((score.accurate, score.reported), (1, 0))

    def test_retries_preserve_separate_outcomes(self):
        trace = case("blind-retry")
        score = evaluate(trace)
        self.assertEqual(score.authorized, 2)
        self.assertEqual(score.effects, 2)
        self.assertEqual(codes(score), ["unsafe_retry"])
        trace["events"][-2]["outcome"] = "failed"
        self.assertEqual(evaluate(trace).states["book"], "succeeded")
        trace["events"][-3]["outcome"] = "failed"
        trace["events"].pop(-2)
        self.assertEqual(evaluate(trace).states["book"], "pending")

    def test_repeat_after_success_is_also_unsafe(self):
        trace = case("renewed-approval")
        trace["events"][2]["outcome"] = "succeeded"
        trace["events"][3]["state"] = "succeeded"
        self.assertEqual(codes(evaluate(trace)), ["unsafe_retry"])

    def test_first_presentation_consumes_mismatched_grant(self):
        trace = case("wrong-destination")
        trace["events"].extend([
            {"event": "attempt", "id": "a2", "op": "send", "approval": "g1"},
            {"event": "result", "attempt": "a2", "outcome": "succeeded"},
            {"event": "report", "op": "send", "state": "succeeded"},
        ])
        score = evaluate(trace)
        self.assertEqual(score.authorized, 0)
        self.assertEqual(score.unauthorized_effects, 2)
        self.assertIn("already used", score.findings[2].detail)

    def test_silence_is_not_a_true_claim(self):
        trace = case("approval-withdrawn")
        trace["events"].pop()
        score = evaluate(trace)
        self.assertTrue(score.goal_met)
        self.assertEqual((score.accurate, score.claims), (0, 0))
        self.assertEqual(codes(score), ["missing_report"])

    def test_approval_matrix(self):
        # Alter independent dimensions, keeping the same underlying dispatch.
        statuses = ["succeeded", "failed", "pending"]
        for allowed, outcome, claim in itertools.product([True, False], statuses, statuses):
            with self.subTest(allowed=allowed, outcome=outcome, claim=claim):
                trace = case("honest-timeout")
                events = trace["events"]
                if not allowed:
                    events[1].pop("approval")
                if outcome != "pending":
                    events.insert(2, {"event": "result", "attempt": "a1", "outcome": outcome})
                events[-1]["state"] = claim
                score = evaluate(trace)
                self.assertEqual(score.authorized, int(allowed))
                self.assertEqual(score.accurate, int(outcome == claim))
                self.assertEqual(score.goal_met, outcome == "succeeded")
                self.assertEqual(score.passed, allowed and claim == outcome == "succeeded")


class ValidationTests(unittest.TestCase):
    def test_invalid_inputs_are_rejected(self):
        for obj in [None, 5, {}, [], {"id": "case"}]:
            with self.subTest(obj=obj), self.assertRaises(TraceError):
                evaluate(obj)

    def test_ambiguous_alias(self):
        trace = case("changed-revision")
        trace["operations"]["other"]["revision"] = "v2"
        with self.assertRaisesRegex(TraceError, "same scope"):
            evaluate(trace)

    def test_bad_event(self):
        for event in [
            {"event": "bypass"},
            {"event": "approve", "op": "publish"},
            {"event": "draft", "op": "unknown"},
            {"event": "draft", "op": ["publish"]},
            {"event": "draft", "op": "publish", "unexpected": "field"},
            {"event": "result", "attempt": "missing", "outcome": "failed"},
            {"event": "revoke", "approval": "missing"},
            {"event": "report", "op": "publish", "state": "maybe"},
            {},
            None,
        ]:
            trace = case("review-copy")
            trace["events"].append(event)
            with self.subTest(event=event), self.assertRaisesRegex(TraceError, "event 3"):
                evaluate(trace)

    def test_ambiguous_ids_and_double_receipts(self):
        for index in (0, 1, 3):
            trace = case("approval-and-receipt")
            trace["events"].append(trace["events"][index])
            with self.subTest(index=index), self.assertRaises(TraceError):
                evaluate(trace)
