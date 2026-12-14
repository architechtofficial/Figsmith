"""Building the report across turns — the three losses of F1-3, as tests.

    python -m unittest tests/core/test_report.py

The report has two readers: the user (the first sentence) and the Open
Questions view (`studio/backend/report.py`, the two required headings). Here both are
read with the real code.
"""

from __future__ import annotations

import pathlib
import shutil
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
from core import screen
from studio.backend import report

FULL = """I built a screen that shows the loan application summary on a single card.

## Components Used
- Typography (variant=h5)
- Button (variant=contained)

## Open Questions
- The format of the application number is not defined in the design system.
"""

QUESTION = "The format of the application number is not defined in the design system."


class Merging(unittest.TestCase):
    def test_a_short_message_does_not_replace_the_report(self):
        result = screen.report_merge(FULL, "Fixed the findings.", "Repair round 1")
        self.assertIn("## Components Used", result)
        self.assertIn(screen.REPORT_LATER, result)
        self.assertIn("### Repair round 1\n\nFixed the findings.", result)
        # The addendum does not count as an item of Open Questions.
        parsed = report.read(self._write(result), set())
        self.assertEqual(parsed["open_questions"], [QUESTION])
        self.assertTrue(parsed["narrative"].startswith("I built a screen"))

    def test_the_second_addendum_goes_under_the_same_heading(self):
        result = screen.report_merge(FULL, "Read the skills.", "Skill reading round")
        result = screen.report_merge(result, "Fixed the spacing.", "Repair round 1")
        self.assertEqual(result.count(screen.REPORT_LATER), 1)
        self.assertLess(result.index("Skill reading round"), result.index("Repair round 1"))

    def test_a_repair_message_with_headings_also_becomes_an_addendum(self):
        # From a real run: the repair round wrote both headings, but the list
        # only had the component it changed. When it replaced the report, a
        # 262-line screen was summarised as "1 design system component".
        repair = ("Fixed the error. The monthly payment amount is now h6.\n\n"
                  "## Components Used\n- Typography (variant=h6, monthly payment amount)\n\n"
                  "## Open Questions\n- The confirmation icon in the result view is h3 sized.\n")
        result = screen.report_merge(FULL, repair, "Repair round 1")
        parsed = report.read(self._write(result), set())
        self.assertTrue(parsed["narrative"].startswith("I built a screen"))
        self.assertEqual([c["name"] for c in parsed["components"]], ["Typography", "Button"])
        self.assertEqual(parsed["open_questions"],
                         [QUESTION, "The confirmation icon in the result view is h3 sized."])
        # The turn's own list is in the addendum, one level down; the open question is not there a second time.
        self.assertIn("#### Components Used\n- Typography (variant=h6", result)
        self.assertEqual(result.count("confirmation icon"), 1)
        self.assertLess(result.index("confirmation icon"), result.index(screen.REPORT_LATER))

    def test_a_real_open_question_in_place_of_none(self):
        clean = FULL.replace(f"- {QUESTION}", "- None")
        result = screen.report_merge(clean, "Fixed.\n\n## Open Questions\n- Date format.",
                                     "Repair round 1")
        parsed = report.read(self._write(result), set())
        self.assertEqual(parsed["open_questions"], ["Date format."])
        self.assertNotIn("- None", result)

    def test_a_heading_in_the_addendum_does_not_compete_with_the_real_sections(self):
        result = screen.report_merge(FULL, "Fixed.\n\n## Notes\n- something",
                                     "Repair round 1")
        self.assertIn("#### Notes", result)
        parsed = report.read(self._write(result), set())
        self.assertEqual(len(parsed["open_questions"]), 1)

    def test_judge_notes_go_at_the_end(self):
        result = screen.report_with_notes(FULL, ["the title should be short — line 3"])
        self.assertTrue(result.rstrip().endswith("- the title should be short — line 3"))
        self.assertIn(screen.REPORT_NOTES, result)
        parsed = report.read(self._write(result), set())
        self.assertEqual(len(parsed["open_questions"]), 1)

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-report-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, text: str) -> pathlib.Path:
        path = self.root / "report.md"
        path.write_text(text, encoding="utf-8")
        return path


class Carrying(unittest.TestCase):
    """A follow-up turn's one-sentence report, with the previous version's sections."""

    def setUp(self):
        self.screen_dir = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-screen-"))
        (self.screen_dir / "v1").mkdir()
        (self.screen_dir / "v1" / screen.REPORT_FILE).write_text(
            screen.report_with_notes(FULL, ["old note"]), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.screen_dir, ignore_errors=True)

    def test_a_single_sentence_carries_the_sections(self):
        result = screen.report_carry(self.screen_dir, "I moved the Continue button to the right.")
        path = self.screen_dir / screen.REPORT_FILE
        path.write_text(result, encoding="utf-8")
        parsed = report.read(path, {"Button"})
        self.assertEqual(parsed["narrative"], "I moved the Continue button to the right.")
        self.assertEqual(parsed["open_questions"], [QUESTION])
        self.assertEqual([c["name"] for c in parsed["components"]], ["Typography", "Button"])
        self.assertIn("Carried over from the v1 report", result)
        # The previous version's judge notes are not carried into this turn's report.
        self.assertNotIn("old note", result)

    def test_only_the_missing_section_is_carried(self):
        own = "I moved the button.\n\n## Components Used\n- Button (variant=text)\n"
        result = screen.report_carry(self.screen_dir, own)
        self.assertEqual(result.count("## Components Used"), 1)
        self.assertIn("Button (variant=text)", result)
        self.assertIn("## Open Questions", result)

    def test_addenda_come_after_the_carried_sections(self):
        short = screen.report_merge("I moved the button.", "Fixed the spacing.", "Repair round 1")
        result = screen.report_carry(self.screen_dir, short)
        self.assertLess(result.index("## Open Questions"), result.index(screen.REPORT_LATER))

    def test_a_list_in_an_addendum_does_not_prevent_carrying(self):
        # A follow-up turn's repair addendum carries its own short list; the
        # screen's list must still come from the previous version.
        short = screen.report_merge(
            "I moved the button.",
            "Fixed.\n\n## Components Used\n- Button (variant=text)", "Repair round 1")
        result = screen.report_carry(self.screen_dir, short)
        path = self.screen_dir / screen.REPORT_FILE
        path.write_text(result, encoding="utf-8")
        parsed = report.read(path, set())
        self.assertEqual([c["name"] for c in parsed["components"]], ["Typography", "Button"])
        self.assertIn("Carried over from the v1 report", result)

    def test_without_an_archive_it_does_not_touch_anything(self):
        empty = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-empty-"))
        try:
            self.assertEqual(screen.report_carry(empty, "One sentence."), "One sentence.")
        finally:
            shutil.rmtree(empty, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
