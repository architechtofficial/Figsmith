"""Check a design-system pack before pointing the studio at it.

    python -m tools.ds_validate                      # the pack FIGSMITH_DS selects
    python -m tools.ds_validate path/to/my-pack
    python -m tools.ds_validate path/to/my-pack --build

Prints one line per check — ✓ fine, ! works but something is off (a gate will
run with less to go on), ✗ the studio cannot use the pack — and exits 1 when
there is any ✗. `--build` also generates the skills into a temporary folder,
the step every run does first, so a broken doc shows up here rather than in
the middle of a run.

The pack layout is described in docs/design-system-pack.md.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent

MUI_TYPOGRAPHY = {"h1", "h2", "h3", "h4", "h5", "h6", "subtitle1", "subtitle2",
                  "body1", "body2", "button", "caption", "overline"}


class Report:
    def __init__(self) -> None:
        self.errors = 0
        self.warnings = 0

    def ok(self, text: str) -> None:
        print(f"  ✓ {text}")

    def warn(self, text: str) -> None:
        self.warnings += 1
        print(f"  ! {text}")

    def error(self, text: str) -> None:
        self.errors += 1
        print(f"  ✗ {text}")


def read_json(path: pathlib.Path, report: Report, required: bool):
    if not path.exists():
        (report.error if required else report.warn)(f"{path.name} missing")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        report.error(f"{path.name} is not valid JSON: {error}")
        return None


def check_manifest(paths, report: Report) -> None:
    print("manifest")
    data = read_json(paths.MANIFEST, report, required=True)
    if not isinstance(data, dict):
        if data is not None:
            report.error("design-system.json must be an object")
        return
    if not str(data.get("name") or "").strip():
        report.error("`name` is required")
    else:
        report.ok(f"{data['name']} {data.get('version') or '(no version)'}")
    checks = data.get("checks", {})
    if not isinstance(checks, dict):
        report.error("`checks` must be an object")
        return
    width = checks.get("content_max_width")
    if width is not None and not (isinstance(width, int) and width > 0):
        report.error("`checks.content_max_width` must be a positive integer or absent")
    banned = checks.get("forbidden_typography", [])
    if not isinstance(banned, list) or not all(isinstance(v, str) for v in banned):
        report.error("`checks.forbidden_typography` must be a list of variant names")
    elif unknown := sorted(set(banned) - MUI_TYPOGRAPHY):
        report.warn(f"`checks.forbidden_typography` has unknown variants: {', '.join(unknown)}")
    if checks.get("hand_border_radius", "error") not in ("error", "allow"):
        report.error('`checks.hand_border_radius` must be "error" or "allow"')
    for entry in checks.get("forbidden", []) or []:
        if not isinstance(entry, dict) or not entry.get("pattern"):
            report.error("each `checks.forbidden` entry needs a `pattern`")
            continue
        try:
            re.compile(str(entry["pattern"]))
        except re.error as error:
            report.error(f"`checks.forbidden` pattern {entry['pattern']!r} is invalid: {error}")


def check_theme_and_shell(paths, report: Report, icons: set[str]) -> None:
    print("theme and shell")
    theme = read_json(paths.THEME, report, required=False)
    if theme is not None and not isinstance(theme, dict):
        report.error("theme.json must be an object of MUI theme options")
    elif theme is not None:
        report.ok(f"theme.json ({', '.join(sorted(theme)) or 'empty — MUI defaults'})")
    shell_path = paths.DS_ROOT / "shell.json"
    if not shell_path.exists():
        report.ok("no shell.json — the neutral default shell is used")
        return
    shell = read_json(shell_path, report, required=False)
    if not isinstance(shell, dict):
        report.error("shell.json must be an object")
        return
    items = [*shell.get("primary", []), *shell.get("top_actions", []), *shell.get("menu", [])]
    if tab := shell.get("menu_tab"):
        items.append(tab)
    bad = [i for i in items if not isinstance(i, dict) or not i.get("name")]
    if bad:
        report.error(f"shell.json: {len(bad)} item(s) without a `name`")
    if icons:
        unknown = sorted({str(i.get("icon")) for i in items
                          if isinstance(i, dict) and i.get("icon") and i["icon"] not in icons})
        if unknown:
            report.warn(f"shell.json icons not in icon-names.txt: {', '.join(unknown)}")
    report.ok(f"shell.json: {shell.get('title') or '(no title)'}, {len(items)} items")


def check_contract(paths, report: Report) -> set[str]:
    print("contract")
    data = read_json(paths.CONTRACT, report, required=True)
    if not isinstance(data, dict) or not isinstance(data.get("components"), list):
        if data is not None:
            report.error("contract.json needs a `components` list")
        return set()
    from core.verify import check  # after FIGSMITH_DS is set
    renderable = check.shell_components(check.TEMPLATE)
    names: set[str] = set()
    for i, component in enumerate(data["components"]):
        if not isinstance(component, dict) or not component.get("codeNames"):
            report.error(f"component #{i + 1} has no `codeNames`")
            continue
        names.update(component["codeNames"])
        if not isinstance(component.get("properties", []), list):
            report.error(f"{component.get('component')}: `properties` must be a list")
    off = sorted(n for n in names if n not in renderable)
    if off:
        report.warn("not renderable in the preview (the gate will flag them if used): "
                    + ", ".join(off))
    report.ok(f"{len(data['components'])} components, {len(names)} code names")
    return names


def kebab(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


def check_docs(paths, report: Report, contract: list[dict]) -> None:
    print("docs and skills")
    docs = {p.stem for p in paths.COMPONENTS.rglob("*.md")} if paths.COMPONENTS.is_dir() else set()
    if not docs:
        report.error("components/ has no docs — the agent would have nothing to read")
    main = {kebab(c["component"]) for c in contract if isinstance(c, dict) and c.get("component")}
    if missing := sorted(main - docs):
        report.warn(f"contract components without a doc: {', '.join(missing)}")
    for folder in (paths.PATTERNS, paths.LAYOUT):
        if not folder.is_dir() or not any(folder.rglob("*.md")):
            report.warn(f"{folder.name}/ is empty")
    skills = sorted(paths.WRITTEN_SKILLS.glob("*/SKILL.md")) if paths.WRITTEN_SKILLS.is_dir() else []
    for skill in skills:
        head = skill.read_text(encoding="utf-8").split("---")
        if len(head) < 3 or "name:" not in head[1] or "description:" not in head[1]:
            report.error(f"{skill.relative_to(paths.DS_ROOT)}: frontmatter needs name and description")
    report.ok(f"{len(docs)} component docs, {len(skills)} hand-written skill(s)")


def check_derived(paths, report: Report) -> set[str]:
    print("derived files")
    icons: set[str] = set()
    if paths.ICON_NAMES.exists():
        icons = {line.strip() for line in paths.ICON_NAMES.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")}
        report.ok(f"icon-names.txt: {len(icons)} names")
    else:
        report.warn("icon-names.txt missing — invented icon names are not caught "
                    "(python -m tools.fetch_icons)")
    if paths.RULES.exists():
        count, broken = 0, 0
        for line in paths.RULES.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rule = json.loads(line)
                count += all(k in rule for k in ("id", "scope", "rule", "status"))
            except ValueError:
                broken += 1
        if broken:
            report.error(f"rules.jsonl: {broken} line(s) are not JSON")
        report.ok(f"rules.jsonl: {count} rules")
    else:
        report.warn("rules.jsonl missing — the judge cannot run and every run ends "
                    "'not clean' (python -m tools.build_rules)")
    return icons


def build(report: Report) -> None:
    print("skill build")
    with tempfile.TemporaryDirectory(prefix="figsmith-ds-") as out:
        result = subprocess.run([sys.executable, "-m", "tools.build_skills",
                                 "--output", out], cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", env=os.environ.copy())
        if result.returncode != 0:
            tail = "\n".join(result.stderr.strip().splitlines()[-4:])
            report.error(f"tools/build_skills.py failed:\n{tail}")
            return
        built = sorted(p.parent.name for p in pathlib.Path(out).glob("*/SKILL.md"))
        report.ok(f"skills built: {', '.join(built)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", nargs="?", help="pack folder (default: FIGSMITH_DS or the sample)")
    parser.add_argument("--build", action="store_true", help="also build the skills")
    args = parser.parse_args()
    if args.pack:
        os.environ["FIGSMITH_DS"] = str(pathlib.Path(args.pack).expanduser().resolve())
    from core import paths  # reads FIGSMITH_DS at import

    print(f"pack: {paths.DS_ROOT}")
    report = Report()
    if not paths.DS_ROOT.is_dir():
        report.error("folder does not exist")
        raise SystemExit(1)
    check_manifest(paths, report)
    icons = check_derived(paths, report)
    check_theme_and_shell(paths, report, icons)
    names = check_contract(paths, report)
    contract = []
    if names:
        contract = json.loads(paths.CONTRACT.read_text(encoding="utf-8"))["components"]
    check_docs(paths, report, contract)
    if args.build and not report.errors:
        build(report)
    print(f"\n{report.errors} error(s), {report.warnings} warning(s)")
    raise SystemExit(1 if report.errors else 0)


if __name__ == "__main__":
    main()
