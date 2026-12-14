"""Where screens and state go: `FIGSMITH_DATA`, `FIGSMITH_OUT` and the defaults.

    python -m unittest tests/core/test_paths.py

`core/paths.py` reads the environment once, at import, so each case imports it
in a fresh child process with its own environment.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ("import json; from core import paths; "
          "print(json.dumps({'out': str(paths.OUT), 'state': str(paths.STATE), "
          "'brief': paths.BRIEF.is_file(), 'shell': paths.DEFAULT_SHELL.is_file(), "
          "'rule_checks': paths.RULE_CHECKS.is_file(), "
          "'writing': [paths.engine_writing(e).is_file() for e in ('copilot', 'maf')]}))")


def resolved(**env: str) -> dict:
    clean = {k: v for k, v in os.environ.items()
             if k not in ("FIGSMITH_DATA", "FIGSMITH_OUT")}
    result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, env={**clean, **env},
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


class DataFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-paths-")).resolve()

    def test_defaults_are_in_the_repository(self):
        found = resolved()
        self.assertEqual(found["out"], str(ROOT / "out"))
        self.assertEqual(found["state"], str(ROOT / "studio"))

    def test_data_root_holds_screens_and_state(self):
        found = resolved(FIGSMITH_DATA=str(self.tmp))
        self.assertEqual(found["out"], str(self.tmp / "out"))
        self.assertEqual(found["state"], str(self.tmp))

    def test_out_moves_only_the_screens(self):
        screens = self.tmp / "screens"
        found = resolved(FIGSMITH_OUT=str(screens))
        self.assertEqual(found["out"], str(screens))
        self.assertEqual(found["state"], str(ROOT / "studio"))

    def test_out_wins_over_data_root_for_screens(self):
        screens, data = self.tmp / "screens", self.tmp / "data"
        found = resolved(FIGSMITH_OUT=str(screens), FIGSMITH_DATA=str(data))
        self.assertEqual(found["out"], str(screens))
        self.assertEqual(found["state"], str(data))


class ConfigFiles(unittest.TestCase):
    def test_every_config_file_exists(self):
        found = resolved()
        self.assertTrue(found["brief"])
        self.assertTrue(found["shell"])
        self.assertTrue(found["rule_checks"])
        self.assertEqual(found["writing"], [True, True])


if __name__ == "__main__":
    unittest.main()
