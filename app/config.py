"""Loads config.yaml (thresholds, limits) and .env (secrets). No secrets are logged."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

try:  # .env is optional; python-dotenv is in requirements
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"


@lru_cache(maxsize=1)
def get_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def config_version() -> int:
    return int(get_config()["config_version"])


def limits() -> tuple[int, int]:
    """(max upload bytes, max data rows)."""
    cfg = get_config()["limits"]
    return int(cfg["max_upload_mb"]) * 1024 * 1024, int(cfg["max_rows"])


def cas_limit_bytes() -> int:
    return int(get_config()["limits"]["max_cas_mb"]) * 1024 * 1024
