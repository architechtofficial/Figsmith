"""The studio's HTTP backend.

`.env` is loaded here, before any submodule imports `core`: several core
modules read their settings (`FIGSMITH_DS`, `FIGSMITH_DATA`, `LLM_*`) once, at
import. Real environment variables win over the file.
"""

from core import envfile

envfile.load()
