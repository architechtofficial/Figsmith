"""Skill generation under concurrent calls and failures.

    python -m unittest tests/core/test_skills_repo.py

Generation uses the real `tools/build_skills.py` but into a temporary target:
the repository's `core/skills` and the design data are left alone. The version
trace test runs in its own temporary git repository.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import unittest

from core import skills_repo as R


class Env(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-skill-"))
        self.saved = {name: getattr(R, name) for name in
                      ("SKILLS_DIR", "MARKER", "DS_ROOT", "busy", "last", "rebuild")}
        R.SKILLS_DIR = self.root / "skills"
        R.MARKER = R.SKILLS_DIR / ".build-state"
        R.busy = lambda: False
        R.last = {}

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(R, name, value)
        shutil.rmtree(self.root, ignore_errors=True)

    def files(self) -> dict[str, bytes]:
        return {str(p.relative_to(R.SKILLS_DIR)): p.read_bytes()
                for p in R.SKILLS_DIR.rglob("*") if p.is_file()}


class Concurrent(Env):
    def test_two_threads_force_at_the_same_time(self):
        R.ensure_fresh(force=True)
        skill = R.SKILLS_DIR / "design-system-core" / "SKILL.md"
        self.assertTrue(skill.read_text(encoding="utf-8"))
        before = self.files()

        stop = threading.Event()
        read_errors: list[str] = []
        reads = [0]

        def read():
            while not stop.is_set():
                try:
                    if not skill.read_text(encoding="utf-8"):
                        read_errors.append("empty")
                except OSError as error:
                    read_errors.append(repr(error))
                reads[0] += 1

        errors: list[BaseException] = []

        def generate():
            try:
                for _ in range(3):
                    R.ensure_fresh(force=True)
            except BaseException as error:  # noqa: BLE001
                errors.append(error)

        reader = threading.Thread(target=read)
        reader.start()
        generators = [threading.Thread(target=generate) for _ in range(2)]
        for t in generators:
            t.start()
        for t in generators:
            t.join(120)
        stop.set()
        reader.join()

        self.assertEqual(errors, [])
        self.assertEqual(read_errors, [])
        self.assertGreater(reads[0], 100)
        self.assertEqual(self.files(), before)
        self.assertEqual(list(self.root.glob("skills.new-*")), [])


class GenerationFailure(Env):
    def test_failure_mid_build_keeps_the_old_skills(self):
        R.ensure_fresh(force=True)
        before = self.files()
        real = subprocess.run

        def half_done(command, *a, **k):
            if "tools.build_skills" not in command:
                return real(command, *a, **k)
            # A generation that writes halfway and then dies.
            target = pathlib.Path(command[command.index("--output") + 1])
            (target / "component-docs").mkdir(parents=True, exist_ok=True)
            (target / "component-docs" / "SKILL.md").write_text("half", encoding="utf-8")
            return subprocess.CompletedProcess(command, 1, "", "Traceback: blew up")

        R.subprocess.run = half_done
        try:
            state = R.ensure_fresh(force=True)
        finally:
            R.subprocess.run = real
        self.assertEqual(state["status"], "could not regenerate")
        self.assertIn("blew up", state["error"])
        self.assertEqual(self.files(), before)
        self.assertEqual(list(self.root.glob("skills.new-*")), [])


class NoGit(Env):
    def test_missing_git_does_not_raise(self):
        R.ensure_fresh(force=True)
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = ""
        try:
            # Without git the pack is treated like any folder outside a
            # repository: versioned by its manifest and a content hash.
            state = R.ensure_fresh()
            self.assertEqual(state["source"], "local")
            self.assertTrue(state["dirty"])
            # Generation does not need git either.
            self.assertNotIn("error", R.ensure_fresh(force=True))
            self.assertEqual(R.status()["source"], "local")
        finally:
            os.environ["PATH"] = old_path


class Postponement(Env):
    def test_generation_is_postponed_while_a_run_is_active(self):
        calls = []
        R.rebuild = lambda: calls.append(1)
        R.busy = lambda: True
        state = R.ensure_fresh(force=True)
        self.assertEqual(calls, [])
        self.assertIn("postponed", state["status"])
        # The build command is not postponed.
        R.ensure_fresh(force=True, strict=True)
        self.assertEqual(calls, [1])

    def test_status_does_not_generate(self):
        R.rebuild = lambda: self.fail("status must not trigger generation")
        self.assertIn("out of date", R.status()["status"])


class ContentTrace(Env):
    """A second edit of the same file also triggers regeneration."""

    def git(self, *command: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *command],
                       cwd=self.repo, check=True, capture_output=True)

    def setUp(self):
        super().setUp()
        self.repo = self.root / "repo"
        (self.repo / "tokens").mkdir(parents=True)
        self.data = self.repo / "tokens" / "color.json"
        self.data.write_text('{"a": 1}', encoding="utf-8")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "first")
        R.DS_ROOT = self.repo
        self.generations = 0

        def count():
            self.generations += 1
            R.SKILLS_DIR.mkdir(parents=True, exist_ok=True)
        R.rebuild = count

    def test_same_file_edited_twice_with_different_content(self):
        R.ensure_fresh()
        self.assertEqual(self.generations, 1)
        R.ensure_fresh()
        self.assertEqual(self.generations, 1)  # nothing changed

        self.data.write_text('{"a": 2}', encoding="utf-8")
        R.ensure_fresh()
        self.assertEqual(self.generations, 2)
        self.data.write_text('{"a": 3}', encoding="utf-8")
        R.ensure_fresh()
        self.assertEqual(self.generations, 3)

        # Staged changes count too.
        self.git("add", "tokens/color.json")
        self.data.write_text('{"a": 4}', encoding="utf-8")
        self.git("add", "tokens/color.json")
        R.ensure_fresh()
        self.assertEqual(self.generations, 4)

        # And so does the content of an untracked file.
        new = self.repo / "tokens" / "new.json"
        new.write_text("1", encoding="utf-8")
        R.ensure_fresh()
        new.write_text("2", encoding="utf-8")
        R.ensure_fresh()
        self.assertEqual(self.generations, 6)


if __name__ == "__main__":
    unittest.main()
