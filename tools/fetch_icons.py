"""Bring the Material Symbols Rounded icon names into the repo.

    python3 -m tools.fetch_icons

The design system names its icon family and weight but not the icons: a screen
can say `Material Symbols Rounded` and still ask for `transfer_money`, which
does not exist. A font cannot report that — it renders nothing and the literal
word `transfer_money` shows up on the screen instead of a symbol. Visible in the
screenshot, invisible to the static gate.

So the list is fetched once and checked against. `wght 300` is a font axis and
irrelevant here: the axis varies the drawing, not which icons exist.

Source: google/material-design-icons, the codepoints file that ships with the
variable font — the same list Google Fonts serves from, Apache-2.0.
"""

from __future__ import annotations

import urllib.request

from core import paths

URL = (
    "https://raw.githubusercontent.com/google/material-design-icons/master/"
    "variablefont/MaterialSymbolsRounded%5BFILL%2CGRAD%2Copsz%2Cwght%5D.codepoints"
)


def fetch() -> list[str]:
    with urllib.request.urlopen(URL, timeout=60) as response:
        body = response.read().decode()
    # `name codepoint` per line; only the name matters.
    names = sorted({line.split()[0] for line in body.splitlines() if line.strip()})
    if len(names) < 1000:
        raise SystemExit(f"unexpected list size: {len(names)} — the download is corrupt")
    return names


def main() -> None:
    names = fetch()
    paths.ICON_NAMES.parent.mkdir(parents=True, exist_ok=True)
    paths.ICON_NAMES.write_text(
        "# Material Symbols Rounded icon names — downloaded by tools/fetch_icons.py.\n"
        "# Source: google/material-design-icons (Apache-2.0). DO NOT EDIT BY HAND.\n"
        + "\n".join(names)
        + "\n", encoding="utf-8"
    )
    print(f"wrote {len(names)} icon names: {paths.ICON_NAMES}")


if __name__ == "__main__":
    main()
