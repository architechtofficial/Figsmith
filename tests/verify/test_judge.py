"""Reading the judge's answer: the forms the model decorates it with, and Turkish capitals.

    python -m unittest tests/verify/test_judge.py

An unreadable answer used to drop a violation: if the line does not start with
`<id> |` zero answers come out and the run ended "clean". What is measured
here is that the same answer is read the same way in every form.
"""

from __future__ import annotations

import unittest

from core.verify import judge


def rule(no: int, scope: str = "layout") -> dict:
    return {"id": f"{no:010x}", "scope": scope, "topic": "", "section": "", "viewport": "",
            "source": f"layout/x.md:{no}", "rule": f"rule {no}", "status": "judge"}


RULES = [rule(1), rule(2), rule(3)]
A, B, C = (r["id"] for r in RULES)


class Forms(unittest.TestCase):
    def read(self, text: str) -> list[tuple[str, str]]:
        return [(c["rule"]["id"], c["status"]) for c in judge.parse(text, RULES)]

    EXPECTED = [(A, "applied"), (B, "violated"), (C, "not_applicable")]

    def test_plain(self):
        self.assertEqual(self.read(
            f"{A} | applied | line 4\n{B} | violated | line 7\n{C} | not_applicable | unrelated"),
            self.EXPECTED)

    def test_backticks(self):
        # The example in the prompt looks like this; the model imitates it.
        self.assertEqual(self.read(
            f"`{A} | applied | line 4`\n`{B} | violated | line 7`\n"
            f"`{C} | not_applicable | unrelated`"), self.EXPECTED)

    def test_bullets(self):
        self.assertEqual(self.read(
            f"- {A} | applied | line 4\n* {B} | violated | line 7\n"
            f"• {C} | not_applicable | unrelated"), self.EXPECTED)

    def test_table(self):
        self.assertEqual(self.read(
            "| id | status | evidence |\n|---|---|---|\n"
            f"| {A} | applied | line 4 |\n| {B} | violated | line 7 |\n"
            f"| {C} | not_applicable | unrelated |"), self.EXPECTED)

    def test_bold(self):
        self.assertEqual(self.read(
            f"**{A}** | applied | line 4\n**{B}** | **violated** | line 7\n"
            f"**{C}** | not_applicable | unrelated"), self.EXPECTED)

    def test_dot_separator(self):
        self.assertEqual(self.read(
            f"{A} · applied · line 4\n{B} · violated · line 7\n{C} · not_applicable · unrelated"),
            self.EXPECTED)

    def test_turkish_words_still_read(self):
        self.assertEqual(self.read(
            f"{A} | uygulandı | satır 4\n{B} | uygulanmadı | satır 7\n{C} | gecersiz | ilgisiz"),
            self.EXPECTED)

    def test_violation_without_evidence_is_dropped_but_was_read(self):
        text = f"{A} | violated | the title is not short"
        self.assertEqual(self.read(text), [])
        # Counted as read for the coverage calculation: the group is not asked again.
        self.assertEqual(judge.answered(text, RULES), {A})

    def test_unasked_and_repeated_id(self):
        text = (f"{A} | applied | line 4\n{A} | violated | line 9\n"
                "ffffffffff | violated | line 2")
        self.assertEqual(self.read(text), [(A, "applied")])


class Capitals(unittest.TestCase):
    def test_uppercase_statuses(self):
        text = (f"{A} | VIOLATED | line 3\n{B} | Violated | line 5\n"
                f"{C} | NOT_APPLICABLE | unrelated")
        read = judge.parse(text, RULES)
        self.assertEqual([c["status"] for c in read], ["violated", "violated", "not_applicable"])
        self.assertEqual(len(judge.result(read)["findings"]), 2)

    def test_turkish_capitals_and_ascii_spellings(self):
        for raw, expected in (("UYGULANMADI", "violated"), ("Uygulanmadı", "violated"),
                              ("uygulanmadi", "violated"), ("UYGULANDI", "applied"),
                              ("GECERSIZ", "not_applicable"), ("GEÇERSİZ", "not_applicable"),
                              ("geçersiz", "not_applicable"), ("APPLIED", "applied")):
            self.assertEqual(judge.read_status(raw), expected, raw)

    def test_unknown_status_is_not_read(self):
        self.assertEqual(judge.parse(f"{A} | maybe | line 3", RULES), [])


if __name__ == "__main__":
    unittest.main()
