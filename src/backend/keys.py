"""Load the secrets held in `var/keys.json` into environment variables.

Why a file rather than user environment variables: the three keys travel with the
project — carried along when the machine changes or the project is backed up — instead of
being scattered through the registry. The file lives under `var/`, and `var/` is excluded
from the repository (`.gitignore` line 8), so it never follows the code and cannot be
committed by mistake.

Precedence: process environment > file. Tests and CI override through environment
variables; a missing file does not block startup — features that need a key degrade on
their own (`websearch` silently returns nothing, `weather` answers "not configured").

Only the three names in NAMES are recognised. The file is edited by hand, so a
misspelled name must not silently become an environment variable.
"""

from __future__ import annotations

import json
import logging
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_KEYS_FILE = ROOT / "var" / "keys.json"

NAMES = ("ARIA_TAVILY_KEY", "ARIA_OPENWEATHER_KEY", "ARIA_GROQ_KEY")

log = logging.getLogger("uvicorn.error")

_loaded = False


def keys_file() -> pathlib.Path:
    """`ARIA_KEYS_FILE` overrides the path; tests point it at a temp file to avoid real secrets."""
    raw = os.environ.get("ARIA_KEYS_FILE", "").strip()
    return pathlib.Path(raw) if raw else DEFAULT_KEYS_FILE


def load_keys(force: bool = False) -> list[str]:
    """Copy secrets present in the file but absent from the environment into os.environ.

    Returns the names added. Idempotent: by default it runs once, so weather and websearch
    calling it separately do not read the file twice. A missing file, invalid JSON, a
    non-object top level, or a value that is not a non-empty string raise no exception —
    startup must not fail over an optional config file; logging the problem is enough.
    """
    global _loaded
    if _loaded and not force:
        return []

    path = keys_file()
    _loaded = True
    if not path.exists():
        return []

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        log.warning("密钥文件读不了，忽略 %s（%s）", path, error)
        return []
    if not isinstance(data, dict):
        log.warning("密钥文件顶层必须是对象，忽略 %s", path)
        return []

    loaded: list[str] = []
    for name in NAMES:
        value = data.get(name)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value or os.environ.get(name):
            continue
        os.environ[name] = value
        loaded.append(name)
    if loaded:
        log.info("密钥已从 %s 载入：%s", path, ", ".join(loaded))
    return loaded
