"""Fetch the Figma file once and cache the raw REST payload on disk.

The document is large (~200k nodes for a large design system) and the request
takes minutes, so every other tool reads the cache rather than the API.

    FIGSMITH_DS=path/to/my-pack python3 -m tools.fetch_file

The cache goes into the pack (`figma-file.json.gz`); `tools/build_pack.py`
turns it into the pack's contract and tokens.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import pathlib

from tools import figma_rest

ROOT = pathlib.Path(__file__).resolve().parent.parent
from core import envfile
envfile.load()  # FIGMA_TOKEN, FIGMA_FILE_KEY, FIGSMITH_DS — before paths
from core import paths  # noqa: E402


def cache_path() -> pathlib.Path:
    return paths.FIGMA_CACHE


def read_cached() -> dict:
    with gzip.open(cache_path(), "rt", encoding="utf-8") as handle:
        return json.load(handle)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file-key", help="default: FIGMA_FILE_KEY from .env")
    args = parser.parse_args()

    file_key = args.file_key or os.environ.get("FIGMA_FILE_KEY")
    if not file_key:
        raise SystemExit("FIGMA_FILE_KEY not set and --file-key not given")

    print(f"fetching {file_key} …", flush=True)
    payload = figma_rest.fetch_file(file_key)

    destination = cache_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Write beside it first, then move into place: if compression is
    # interrupted the cache must not be left as a truncated file (see
    # `core/fileio.py`).
    tmp = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    try:
        with gzip.open(tmp, "wt", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)

    tree = figma_rest.to_tree(payload["document"])
    nodes = list(tree.walk())
    print(f"cached  : {destination}  ({destination.stat().st_size / 1e6:.1f} MB gz)")
    print(f"document: {payload.get('name')}")
    print(f"nodes   : {len(nodes)}")
    print(f"pages   : {sum(1 for n in nodes if n.tag == 'canvas')}")


if __name__ == "__main__":
    main()
