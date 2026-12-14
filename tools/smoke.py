"""Smoke test — checks the model connection before the first real run.

    python -m tools.smoke                   # the engine the studio would use
    python -m tools.smoke --engine copilot
    python -m tools.smoke --engine maf --timeout 20

copilot: lists the models your Copilot login (or COPILOT_GITHUB_TOKEN) can
use. Costs nothing; fails when you are not signed in.
maf: sends one tiny chat request to LLM_BASE_URL with LLM_API_KEY / LLM_MODEL.
Costs a handful of tokens.

Exit codes:
    0  ok
    2  a setting is missing (maf)
    3  the service rejected the request (login, key, model name, permission)
    5  timeout or network error
"""

from __future__ import annotations

import argparse
import asyncio
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
from core import envfile
envfile.load()  # before anything reads LLM_* / FIGSMITH_ENGINE at import
from core import engines  # noqa: E402


async def ping_maf(timeout: float) -> str:
    from engines.maf import generate as maf
    from agent_framework import Content, Message
    settings = maf.config()
    client = maf.client_from_env()
    response = await asyncio.wait_for(
        client.get_response([Message("user", [Content.from_text("Reply with: ok")])]),
        timeout=timeout)
    where = settings["base_url"] or "OpenAI (default endpoint)"
    return f"{where} · {settings['model']} answered: {(getattr(response, 'text', '') or '').strip()[:60]!r}"


async def ping_copilot(timeout: float) -> str:
    from copilot import CopilotClient  # noqa: E402
    token = os.environ.get("COPILOT_GITHUB_TOKEN", "").strip()
    client = CopilotClient(github_token=token) if token else CopilotClient()
    async with client:
        models = await asyncio.wait_for(client.list_models(), timeout=timeout)
    names = [getattr(m, "id", None) or str(m) for m in models]
    how = "COPILOT_GITHUB_TOKEN" if token else "Copilot CLI login"
    return f"Copilot via {how}: {len(names)} models ({', '.join(names[:6])}{', …' if len(names) > 6 else ''})"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", choices=("copilot", "maf"), default=engines.DEFAULT)
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    try:
        line = asyncio.run((ping_copilot if args.engine == "copilot" else ping_maf)(args.timeout))
    except RuntimeError as error:
        if "settings missing" in str(error):
            print(f"✗ {error}")
            raise SystemExit(2)
        print(f"✗ {args.engine}: {error}")
        raise SystemExit(3)
    except (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError) as error:
        print(f"✗ {args.engine}: no answer — {type(error).__name__}: {error}")
        raise SystemExit(5)
    except Exception as error:  # noqa: BLE001 — each provider raises its own types
        hint = (" — sign in with: python -m tools.copilot_login"
                if args.engine == "copilot" else "")
        print(f"✗ {args.engine} rejected the request — {type(error).__name__}: {error}{hint}")
        raise SystemExit(3)
    print(f"✓ {line}")


if __name__ == "__main__":
    main()
