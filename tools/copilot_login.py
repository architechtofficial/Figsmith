"""Sign in to GitHub Copilot once, so the Copilot engine runs on your own subscription.

    python -m tools.copilot_login

The Copilot engine talks to GitHub Copilot through the Copilot CLI, which the
Copilot SDK downloads by itself. Signing in is the CLI's own `copilot login`:
it opens your browser to authorize (a device code on headless machines) and
keeps the login under your home folder. Every run of the studio on this
machine then uses that account's Copilot plan and models. Nothing is stored in
this repository.

Already signed in to the Copilot CLI, or to the GitHub CLI (`gh auth login`)?
Then you do not need this: the Copilot CLI picks up either login.
Prefer a token (CI, containers)? Set COPILOT_GITHUB_TOKEN to a fine-grained
personal access token with the "Copilot Requests" permission instead.
"""

from __future__ import annotations

import subprocess
import sys


def cli_path() -> str:
    """The Copilot CLI the SDK uses — downloaded on first use."""
    try:
        # The SDK keeps its CLI in a per-version cache; these helpers are the
        # same ones it uses before starting a session.
        from copilot._cli_download import download_cli, get_cached_cli_path
    except ImportError:
        raise SystemExit("the Copilot SDK is not installed — "
                         "python -m pip install -r requirements.txt")
    return get_cached_cli_path() or download_cli()


def main() -> None:
    path = cli_path()
    print(f"Copilot CLI: {path}\n")
    # Interactive on purpose: the CLI prints the link or device code and waits.
    code = subprocess.call([path, "login", *sys.argv[1:]])
    if code == 0:
        print("\nSigned in. Start the studio; it will run on this Copilot account.")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
