"""The numbers the event summary measures — the simulation of a run with a finding left, as a test.

    python -m unittest tests/core/test_events.py

The sequence is built in the order an engine really emits it today. In the old
sequence the judge's start and summary were also `gate.start`; a run ending in
"1 finding left" gave `passed=True`, `first_pass_findings=0` and
`findings_by_round=[0, 0, 5, 0, 0, 1]`. These numbers feed budget and quality
decisions; counting them wrong is a silent error.
"""

from __future__ import annotations

import unittest

from core import events as E


def ev(kind: str, text: str = "", **data) -> E.Event:
    return E.Event(kind, text, data)


USAGE = {
    "main": {"calls": 9, "input_tokens": 90_000, "output_tokens": 12_000, "tokens": 102_000},
    "judge": {"calls": 4, "input_tokens": 40_000, "output_tokens": 2_000, "tokens": 42_000},
    "total": {"calls": 13, "input_tokens": 130_000, "output_tokens": 14_000, "tokens": 144_000},
}


def round_events(n: int, judge_findings: int) -> list[E.Event]:
    """One verification round: static clean, the judge is asked, its findings arrive."""
    return [
        ev(E.GATE_START, f"round {n}", round=n),
        ev(E.GATE_PASS, "static and render clean", gate="static"),
        ev(E.JUDGE_START, "rule round · 159 rules", blocking=39, report=120),
        ev(E.JUDGE_DONE, f"159 rules asked · {judge_findings} findings · 1 report note"),
        # A non-blocking note: visible, but not counted in the round's findings.
        ev(E.GATE_FINDING, "report note: the title should be short", rule="report", gate="judge"),
        *[ev(E.GATE_FINDING, f"judge finding {i}", gate="judge")
          for i in range(judge_findings)],
    ]


class RunWithFindingLeftSimulation(unittest.TestCase):
    def test_a_run_with_one_finding_left_does_not_pass(self):
        seq = [
            ev(E.RUN_START, "loan application summary"),
            *round_events(1, 5),
            ev(E.REPAIR_ROUND, "round 1", findings=5),
            *round_events(2, 1),
            ev(E.RUN_DONE, "1 finding left", screen="out/x/index.html",
               findings=["judge finding 0"], usage=USAGE),
        ]
        summary = E.summarise(seq)
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["first_pass_findings"], 5)
        self.assertEqual(summary["findings_by_round"], [5, 1])
        self.assertEqual(summary["repair_rounds"], 1)
        self.assertEqual(summary["remaining_findings"], 1)
        self.assertEqual(summary["judge_findings"], 6)
        self.assertEqual(summary["judge_notes"], 2)
        self.assertEqual(summary["static_findings"], 0)
        self.assertFalse(summary["skill_gate"])
        self.assertEqual(summary["tokens"], 144_000)
        self.assertEqual(summary["usage"]["judge"]["tokens"], 42_000)

    def test_a_clean_run_passes(self):
        seq = [
            ev(E.RUN_START, "account transactions"),
            # The skill gate comes before the rounds: not a round's finding, but in the summary.
            ev(E.GATE_FINDING, "unread skill: screen-patterns",
               rule="skill-read", gate="skill"),
            ev(E.GATE_START, "round 1", round=1),
            ev(E.GATE_FINDING, "line 12: hard-coded color", gate="static"),
            ev(E.REPAIR_ROUND, "round 1", findings=1),
            *round_events(2, 0),
            ev(E.RUN_DONE, "clean", screen="out/x/index.html", findings=[],
               usage=USAGE),
        ]
        summary = E.summarise(seq)
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["findings_by_round"], [1, 0])
        self.assertEqual(summary["first_pass_findings"], 1)
        self.assertEqual(summary["remaining_findings"], 0)
        self.assertTrue(summary["skill_gate"])
        self.assertEqual(summary["static_findings"], 1)
        self.assertEqual(summary["judge_findings"], 0)

    def test_an_inherited_finding_does_not_count_in_the_first_round(self):
        seq = [
            ev(E.RUN_START, "move the card to the right"),
            ev(E.GATE_START, "round 1", round=1),
            ev(E.GATE_FINDING, "carried over: line 3: x",
               rule="inherited", gate="static"),
            ev(E.GATE_PASS, "static and render clean", gate="static"),
            ev(E.RUN_DONE, "clean", screen="out/x/index.html", findings=[]),
        ]
        summary = E.summarise(seq)
        self.assertEqual(summary["findings_by_round"], [0])
        self.assertEqual(summary["static_findings"], 0)
        self.assertTrue(summary["passed"])
        self.assertIsNone(summary["tokens"])

    def test_a_run_that_produced_no_screen_or_crashed_does_not_pass(self):
        # The server's cancel/crash path emits RUN_DONE without data.
        for done in (ev(E.RUN_DONE, "ended with an error"),
                     ev(E.RUN_DONE, "screen.jsx was not produced", agent_note="already done")):
            seq = [ev(E.RUN_START, "x"), ev(E.RUN_ERROR, "TimeoutError"), done]
            summary = E.summarise(seq)
            self.assertFalse(summary["passed"])
            self.assertIsNone(summary["remaining_findings"])
            self.assertEqual(summary["findings_by_round"], [])

    def test_flat_usage_is_accepted(self):
        # maf gives the main session's numbers as a flat dict.
        seq = [ev(E.RUN_START, "x"),
               ev(E.RUN_DONE, "clean", screen="s", findings=[],
                  usage={"input_tokens": 1000, "output_tokens": 200})]
        summary = E.summarise(seq)
        self.assertEqual(summary["tokens"], 1200)
        self.assertEqual(summary["usage"]["main"]["input_tokens"], 1000)


if __name__ == "__main__":
    unittest.main()
