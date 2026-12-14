"""The maf engine end to end, without a model: a scripted agent and judge.

    python -m unittest tests/engines/test_maf.py

`generate()` runs as it is; only the agent's stream, the judge's answers and
the gates are scripted. What is measured is the engine itself: which events it
emits in which order, how it counts usage, how it ends a run.
"""

from __future__ import annotations

import asyncio
import pathlib
import shutil
import tempfile
import types
import unittest

from core import screen
from engines.maf import generate as G

SCREEN = """function Screen() {
  return (
    <Container maxWidth="lg">
      <Typography variant="h5">Order summary</Typography>
      <Button variant="contained">Continue</Button>
    </Container>
  );
}
"""

REPORT = """Built an order summary screen.

## Components Used
- Typography (variant=h5)
- Button (variant=contained)

## Open Questions
- The order number format is not defined by the design system.
"""


def rule(no: int, scope: str, topic: str = "") -> dict:
    return {"id": f"{no:010x}", "scope": scope, "topic": topic, "section": "",
            "viewport": "", "source": f"layout/x.md:{no}",
            "rule": f"rule {no}", "status": "judge"}


# Five blocking (layout) rules and one report rule (`button` is on screen).
RULES = [*(rule(n, "layout") for n in range(1, 6)), rule(6, "component", "button")]


def usage(inp: int, out: int):
    return types.SimpleNamespace(input_token_count=inp, output_token_count=out)


def text(t: str):
    return types.SimpleNamespace(type="text", text=t)


def used(inp: int, out: int):
    return types.SimpleNamespace(type="usage", usage_details=usage(inp, out))


class FakeJudge:
    """Answers judge calls. `violations[n]`: blocking rules broken in round n."""

    def __init__(self, violations: list[int], fail: bool = False):
        self.violations, self.fail = violations, fail
        self.round = 0
        self.calls = 0

    async def get_response(self, messages):
        self.calls += 1
        if self.fail:
            raise RuntimeError("judge endpoint down")
        question = messages[-1].text
        if "0000000001 ·" in question:
            self.round += 1
        broken = self.violations[min(self.round, len(self.violations)) - 1]
        lines = [f"{r['id']} | "
                 f"{'violated' if r['scope'] == 'component' or int(r['id'], 16) <= broken else 'applied'}"
                 " | line 3"
                 for r in RULES if f"{r['id']} ·" in question]
        return types.SimpleNamespace(text="\n".join(lines), usage_details=usage(1000, 50))


class FakeAgent:
    """Stands in for `agent_framework.Agent`; runs `script(target, message, n)`."""

    script = None
    target: pathlib.Path | None = None
    messages: list = []

    def __init__(self, client, **_):
        pass

    async def run(self, message, stream=True, session=None):
        FakeAgent.messages.append(message)
        for update in FakeAgent.script(FakeAgent.target, message, len(FakeAgent.messages)):
            yield types.SimpleNamespace(contents=[update])


def first_turn(target: pathlib.Path, message, n: int):
    """Writes the screen on the first message, a small change on repairs."""
    if n == 1:
        (target / screen.SCREEN_FILE).write_text(SCREEN, encoding="utf-8")
        yield used(20_000, 3_000)
        yield text(REPORT)
    else:
        source = (target / screen.SCREEN_FILE).read_text(encoding="utf-8")
        (target / screen.SCREEN_FILE).write_text(source.replace("lg", f"lg{n}"), encoding="utf-8")
        yield used(5_000, 400)
        yield text("Fixed the findings.")


class Base(unittest.TestCase):
    """Each test in its own temporary `out/`; real files stay where they are."""

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-maf-"))
        self.patches: list[tuple[object, str, object]] = []
        self.judge = FakeJudge([0])
        self.patch(G, "config", lambda: {"model": "test-model", "api_key": "x", "base_url": None})
        self.patch(G, "client_from_env", lambda model=None: self.judge)
        self.patch(G, "Agent", FakeAgent)
        self.patch(G, "AgentSession", lambda: None)
        self.patch(G, "SkillsProvider", lambda *a, **k: None)
        self.patch(G, "FileSkillsSource", lambda *a, **k: None)
        self.patch(G, "prepare", self.prepare)
        self.patch(G, "assemble", lambda target, title:
                   (target / "index.html").write_text("<html/>", encoding="utf-8"))
        self.patch(G, "inherited_findings", lambda target, previous: [])
        self.patch(G.check, "missing_data", lambda: [])
        self.patch(G.judge, "load", lambda: RULES)
        self.patch(G.skills_repo, "describe", lambda: {"version": "test"})
        self.patch(G.skills_repo, "headline", lambda state: "test")
        self.patch(G.skills_repo, "last", {"version": "test"})
        self.gates: list[list[str]] = []

        async def verify(target, previous=None):
            return self.gates.pop(0) if self.gates else []
        self.patch(G, "verify_async", verify)
        FakeAgent.messages = []
        FakeAgent.script = first_turn

    def tearDown(self):
        for obj, name, old in reversed(self.patches):
            setattr(obj, name, old)
        shutil.rmtree(self.root, ignore_errors=True)

    def patch(self, obj, name, new):
        self.patches.append((obj, name, getattr(obj, name)))
        setattr(obj, name, new)

    def prepare(self, prompt, parent=None):
        target = self.root / (parent or screen.slugify(prompt))
        target.mkdir(parents=True, exist_ok=True)
        FakeAgent.target = target
        return target

    def run_engine(self, prompt: str = "Order summary screen"):
        recorder = G.events.Recorder()
        code = asyncio.run(G.generate(prompt, emit=recorder))
        return code, recorder


class Measurement(Base):
    def test_repaired_run(self):
        self.judge = FakeJudge([5, 1])
        code, rec = self.run_engine()
        summary = rec.summary()
        self.assertEqual(code, 1)
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["findings_by_round"], [5, 1])
        self.assertEqual(summary["repair_rounds"], 1)
        self.assertEqual(summary["remaining_findings"], 1)
        self.assertEqual(summary["judge_findings"], 6)
        self.assertEqual(summary["judge_notes"], 2)
        self.assertFalse(summary["errored"])
        u = summary["usage"]
        self.assertEqual((u["main"]["calls"], u["main"]["tokens"]), (2, 23_000 + 5_400))
        self.assertEqual((u["judge"]["calls"], u["judge"]["tokens"]), (4, 4 * 1_050))
        self.assertEqual(summary["tokens"], 28_400 + 4_200)
        report = (self.root / "order-summary-screen" / screen.REPORT_FILE).read_text(encoding="utf-8")
        self.assertIn("Fixed the findings.", report)

    def test_static_finding_then_clean(self):
        self.gates = [["line 4: hard-coded colour", "line 5: hard-coded colour"], []]
        code, rec = self.run_engine()
        summary = rec.summary()
        self.assertEqual(code, 0)
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["static_findings"], 2)
        self.assertEqual(summary["findings_by_round"], [2, 0])
        self.assertEqual(rec.of_kind(G.events.RUN_DONE)[-1].text, "clean")

    def test_failed_run_keeps_usage(self):
        def broken(target, message, n):
            yield used(7_000, 100)
            raise TimeoutError("model did not answer")
        FakeAgent.script = broken
        code, rec = self.run_engine()
        summary = rec.summary()
        self.assertEqual(code, 1)
        self.assertTrue(summary["errored"])
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["tokens"], 7_100)
        self.assertIn("TimeoutError", rec.of_kind(G.events.RUN_DONE)[-1].data["error"])

    def test_network_finding_opens_no_repair(self):
        network = f"browser error: {G.NETWORK_FINDING}: unpkg.com/react.js (net::ERR_NAME_NOT_RESOLVED)"
        self.gates = [[network]]
        code, rec = self.run_engine()
        summary = rec.summary()
        self.assertEqual(code, 1)
        self.assertEqual(rec.of_kind(G.events.REPAIR_ROUND), [])
        self.assertEqual(rec.of_kind(G.events.JUDGE_START), [])
        self.assertEqual(len(FakeAgent.messages), 1)
        self.assertTrue(summary["network_failed"])


class JudgeFailure(Base):
    def test_every_group_fails(self):
        self.judge = FakeJudge([0], fail=True)
        code, rec = self.run_engine()
        done = rec.of_kind(G.events.RUN_DONE)[-1]
        self.assertNotEqual(code, 0)
        self.assertFalse(rec.summary()["passed"])
        self.assertEqual(done.text, "not clean: 2 groups could not be asked (6 rules)")
        self.assertTrue(done.data["screen"])
        self.assertEqual(self.judge.calls, 4)  # two groups, each asked twice

    def test_missing_data_files(self):
        self.patch(G.judge, "load", lambda: None)
        self.patch(G.check, "missing_data", lambda: [G.check.NO_ICON_LIST])
        code, rec = self.run_engine()
        errors = [e.text for e in rec.of_kind(G.events.RUN_ERROR)]
        self.assertIn(G.check.NO_ICON_LIST, errors)
        self.assertIn(G.judge.NO_LEDGER, errors)
        self.assertTrue(rec.of_kind(G.events.RUN_DONE)[-1].text.startswith("not clean"))
        self.assertNotEqual(code, 0)


class Settings(Base):
    def test_missing_settings_stop_before_disk(self):
        for obj, name, old in self.patches:
            if name in ("config", "client_from_env"):
                setattr(obj, name, old)
        env = {k: G.os.environ.pop(k, None) for k in ("LLM_API_KEY", "LLM_MODEL")}
        try:
            with self.assertRaisesRegex(RuntimeError, "LLM_API_KEY, LLM_MODEL"):
                asyncio.run(G.generate("Order summary screen", emit=G.events.Recorder()))
        finally:
            for k, v in env.items():
                if v is not None:
                    G.os.environ[k] = v
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
