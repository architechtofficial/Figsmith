"""Build the skills once, loudly — the single command an image build runs.

    python -m tools.prepare_skills

At runtime `ensure_fresh()` swallows errors, so that a skill-build problem never
stops a screen from being generated. A build needs the opposite: if an image
comes out green with broken data, the failure only shows up on the first screen
generation, in production. This command runs the build in `strict` mode and
checks that the outputs are really there; if any is missing it exits non-zero.

`FIGSMITH_DS_VERSION` must be set before this command in the build: in an
image without `.git` the marker key is derived from it, and the running app
expects the same key.
"""

from __future__ import annotations

import sys

from core import paths, skills_repo


def _missing() -> list[str]:
    skills = paths.SKILLS
    expected = [
        skills / "design-system-core" / "SKILL.md",
        skills / "screen-patterns" / "SKILL.md",
        skills / "component-docs" / "SKILL.md",
        skills / "component-docs" / "references" / "component-index.md",
        skills / "component-docs" / "references" / "icons.md",
    ]
    problems = [
        f"{path.relative_to(paths.ROOT)} is missing or empty"
        for path in expected
        if not path.is_file() or path.stat().st_size == 0
    ]
    components = skills / "component-docs" / "references" / "components"
    docs = [p for p in components.glob("*.md") if p.stat().st_size] if components.is_dir() else []
    # Every component doc in the pack should come out as a reference. The
    # number is read from the pack rather than fixed here: a fixed lower bound
    # (it was 20) failed on the 16-component sample, and would let a larger
    # pack lose half its docs unnoticed.
    expected_docs = len(list(paths.COMPONENTS.glob("*.md"))) if paths.COMPONENTS.is_dir() else 0
    if not docs or len(docs) < expected_docs:
        problems.append(
            f"{components.relative_to(paths.ROOT)} holds {len(docs)} component "
            f"docs, the pack has {expected_docs}"
        )
    return problems


def main() -> int:
    try:
        state = skills_repo.ensure_fresh(force=True, strict=True)
    except Exception as error:  # noqa: BLE001
        print(f"ERROR: skill build failed.\n{error}", file=sys.stderr)
        return 1
    if problems := _missing():
        print("ERROR: skill build finished but outputs are missing:", file=sys.stderr)
        for line in problems:
            print(f"  - {line}", file=sys.stderr)
        return 1
    components = paths.SKILLS / "component-docs" / "references" / "components"
    print(f"skills ready: {skills_repo.summary(state)}")
    print(f"  {len(list(components.glob('*.md')))} component docs · {paths.SKILLS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
