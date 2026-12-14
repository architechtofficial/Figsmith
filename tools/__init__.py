"""Command-line helpers, run from the repository root as `python -m tools.<name>`.

`.env` is loaded here, before a tool imports `core`, so `FIGSMITH_DS`,
`FIGMA_TOKEN` and the model settings in `.env` reach every tool the same way
they reach the studio. Real environment variables win over the file.
"""

from core import envfile

envfile.load()
