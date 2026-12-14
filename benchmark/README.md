# benchmark/

Compares engines and models on the same work. Every prompt in
`prompts.json` is run through each engine, and each run is scored by the
gates: findings, repair rounds, time and tokens.

```bash
python -m benchmark.run                    # everything, 3 repeats
python -m benchmark.run --repeats 1        # quick pass
python -m benchmark.run --engine maf       # one engine
python -m benchmark.run --report-only      # rewrite the table without running
```

| File | What it is |
|---|---|
| `run.py` | The runner. |
| `prompts.json` | The prompt set. Each prompt tests one specific ability (form, list, missing component, vague request…). |
| `ledger.jsonl` | Written by the runner, one line per run, append-only. Not committed. |
| `report.md` | The comparison table built from the ledger. Not committed; the latest results are copied below. |
| `out/` | The screens the benchmark produced. Not committed. |

Every run uses your model account, so a full benchmark costs real requests or
tokens.

## Results

### 2026-12-08 · quick pass · GitHub Copilot

`python -m benchmark.run --engine copilot --repeats 1`: every prompt once, on
the `copilot` engine with the default model (`COPILOT_MODEL=auto`), the sample
design system, macOS. One repeat per prompt, so treat it as a smoke reading,
not a measurement: the full benchmark runs three.

| Prompt | Result | First-round findings | Left after repair | Repair rounds | Time (s) | Tokens |
|---|---|---|---|---|---|---|
| `form-basic` | clean | 2 | 0 | 1 | 236 | 349 k |
| `list-basic` | not clean | 2 | 1 | 1 | 160 | 294 k |
| `dashboard` | not clean | 2 | 1 | 1 | 216 | 405 k |
| `ambiguous` | clean | 2 | 0 | 1 | 234 | 404 k |
| `missing-component` | not clean | 1 | 3 | 1 | 191 | 394 k |
| `follow-up-edit` | not clean | 1 | 1 | 1 | 183 | 427 k |
| **All 6** | **2 / 6 clean** | **1.7** avg | **1.0** avg | 1.0 | **203** avg | **379 k** avg |

What it shows:

- Every run produced a screen with the required report headings, and no tool
  was denied. The first answer arrived in about 9 s.
- No screen passed all three gates on the first try (1–2 findings each). After
  one repair round, 2 of 6 were clean; the other 4 still had 1–3 findings, so
  the studio would have marked them *not clean*.
- Most findings came from the judge (rule-by-rule review); the code check
  found something in 3 of the 6 runs.
- About 80 % of the tokens go to the agent's own session and 20 % to the judge.

`report.md` averages its "Overall" row over clean runs only; the table above
counts all six.
