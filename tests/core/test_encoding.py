"""File I/O on Windows with a non-UTF-8 locale: the encoding is always UTF-8.

    python -m unittest tests/core/test_encoding.py

On Windows, Python uses the system code page for every `open`/`read_text`/
`write_text` call that is not given an `encoding`; on a Turkish install that is
cp1254. The template and the shell are UTF-8: read as cp1254, non-ASCII text is
garbled or raises `UnicodeDecodeError`, and "→" cannot be written to cp1254 at
all. The Turkish characters in this test are deliberate for that reason.

The test builds that environment on every operating system: in a child process
`io.open` (which pathlib also uses) opens as cp1254 when no encoding is given.
Nothing is written into the repository's files; the shell and the screen live
in a temporary data root.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHELL_SEED = ROOT / "config" / "shell.json"

SCRIPT = r"""
import builtins, io, json, pathlib, sys

real = io.open

def cp1254(file, mode="r", buffering=-1, encoding=None, *a, **k):
    # A Turkish Windows install: with no encoding given, the system code page.
    if "b" not in mode and encoding in (None, "locale"):
        encoding = "cp1254"
    return real(file, mode, buffering, encoding, *a, **k)

io.open = builtins.open = cp1254
from core import screen

target = pathlib.Path(sys.argv[1])
result = {}
data = screen.shell_data()
result["shell_read"] = dict(data)
data["trial"] = "Şube → Hesaplarım · İşlem Geçmişi"
screen.write_shell(data)
screen.assemble(target, "Loan Application")
result["text"] = screen.edit_text(target, "Complete your application in three steps",
                                  "Üç adımda → başvurun")
print(json.dumps(result))
"""

SCREEN = """function Screen() {
  return (
    <Container maxWidth="lg">
      <Typography variant="h5">Loan Application — İşlem Özeti</Typography>
      <Typography>Complete your application in three steps</Typography>
    </Container>
  );
}
"""


class InCp1254Environment(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-encoding-"))
        # The shell sits in the data root: the seed from the repo is copied byte for byte.
        shutil.copyfile(SHELL_SEED, self.root / "shell.json")
        self.screen_dir = self.root / "out" / "encoding-screen"
        self.screen_dir.mkdir(parents=True)
        (self.screen_dir / "screen.jsx").write_bytes(SCREEN.encode("utf-8"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_non_ascii_characters_are_preserved(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        env.update(FIGSMITH_DATA=str(self.root), PYTHONUTF8="0")
        output = subprocess.run([sys.executable, "-c", SCRIPT, str(self.screen_dir)],
                                cwd=ROOT, capture_output=True, env=env)
        self.assertEqual(output.returncode, 0, output.stderr.decode("utf-8", "replace")[-2000:])
        result = json.loads(output.stdout)

        # The shell was read and written with its characters intact.
        seed = json.loads(SHELL_SEED.read_bytes().decode("utf-8"))
        self.assertEqual(result["shell_read"], seed)
        # Studio edits land in the state folder, one file per design-system pack.
        written, = self.root.glob("shell.*.json")
        shell = json.loads(written.read_bytes().decode("utf-8"))
        self.assertEqual(shell["trial"], "Şube → Hesaplarım · İşlem Geçmişi")

        # The page: the template's and the screen's non-ASCII text, uncorrupted.
        page = (self.screen_dir / "index.html").read_bytes().decode("utf-8")
        self.assertIn("Material Symbols Rounded — the icon family", page)
        self.assertIn("Loan Application — İşlem Özeti", page)

        # Text editing: "→" is not in cp1254, yet it was written.
        self.assertIsNone(result["text"])
        source = (self.screen_dir / "screen.jsx").read_bytes().decode("utf-8")
        self.assertIn("Üç adımda → başvurun", source)
        self.assertIn("Üç adımda → başvurun",
                      (self.screen_dir / "index.html").read_bytes().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
