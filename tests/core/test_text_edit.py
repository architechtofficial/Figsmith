"""Double-click text editing (`screen.edit_text`): what changes, what is rejected.

    python -m unittest tests/core/test_text_edit.py

The edit is a model-free string replacement and the new text comes from the
browser. Even though the preview is isolated, the render gate runs the same code
on the server: these tests are about keeping something that arrives as text from
turning into code. In every rejected case the source must stay byte-for-byte the
same and no version may be opened. The Turkish characters in the sample text are
deliberate: they exercise non-ASCII handling in the replacement.
"""

from __future__ import annotations

import pathlib
import shutil
import tempfile
import unittest

from core import screen  # noqa: E402

SOURCE = """function Screen() {
  const [step, setStep] = React.useState(0);
  return (
    <Container maxWidth="lg">
      <Typography variant="h5">Loan Application Şablonu</Typography>
      <Typography variant="body2">
        Complete your application in three steps
      </Typography>
      <TextField label="Full Name" />
      <Button href="/help">Help</Button>
      <Button onClick={() => setStep(1)}>Continue</Button>
    </Container>
  );
}
"""


class TextEditing(unittest.TestCase):
    def setUp(self):
        self.screen_dir = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-text-"))
        (self.screen_dir / screen.SCREEN_FILE).write_text(SOURCE, encoding="utf-8")
        screen.assemble(self.screen_dir, "Trial")

    def tearDown(self):
        shutil.rmtree(self.screen_dir, ignore_errors=True)

    def source(self) -> str:
        return (self.screen_dir / screen.SCREEN_FILE).read_text(encoding="utf-8")

    def rejected(self, old: str, new: str, tag: str = "") -> str:
        error = screen.edit_text(self.screen_dir, old, new, tag)
        self.assertIsNotNone(error)
        self.assertEqual(self.source(), SOURCE)
        self.assertEqual(screen.versions(self.screen_dir), [])
        return error

    # ── what changes ────────────────────────────────────────────────

    def test_text_node(self):
        self.assertIsNone(screen.edit_text(self.screen_dir, "Loan Application Şablonu", "Loan Request Çözümü"))
        self.assertIn('<Typography variant="h5">Loan Request Çözümü</Typography>', self.source())
        self.assertEqual(screen.versions(self.screen_dir), [1])

    def test_text_node_broken_across_lines_without_tag(self):
        # No tag name given: the component pattern does not apply, only the text
        # node candidate. Whitespace and line breaks stay where they were.
        self.assertIsNone(screen.edit_text(
            self.screen_dir, "Complete your application in three steps", "Apply in three steps"))
        self.assertIn('<Typography variant="body2">\n        Apply in three steps\n'
                      '      </Typography>', self.source())

    def test_string_literal(self):
        self.assertIsNone(screen.edit_text(self.screen_dir, "Full Name", "Your full name"))
        self.assertIn('label="Your full name"', self.source())

    # ── what is rejected ────────────────────────────────────────────

    def test_code_does_not_count_as_text(self):
        # A raw-text candidate used to accept any string that appeared once in
        # the source: the body of an event handler was changed as code.
        self.rejected("setStep(1)", "alert(document.cookie)")

    def test_curly_and_angle_brackets(self):
        self.rejected("Continue", "{alert(1)}")
        self.rejected("Continue", "<img src=x onerror=alert(1)>")

    def test_javascript_scheme(self):
        error = self.rejected("/help", "JavaScript :alert(1)")
        self.assertIn("javascript:", error)

    def test_escaping_a_quoted_string(self):
        error = self.rejected("Full Name", 'x" onFocus="alert(1)')
        self.assertIn("quote", error)


if __name__ == "__main__":
    unittest.main()
