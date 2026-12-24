"""XDG directory helpers shared by Ada modules."""

from __future__ import annotations

import os
from pathlib import Path


def _base(env_name: str, fallback: str) -> Path:
    value = os.environ.get(env_name)
    return Path(value).expanduser() if value else Path.home() / fallback


def state_dir() -> Path:
    return _base("XDG_STATE_HOME", ".local/state") / "ada"


def data_dir() -> Path:
    return _base("XDG_DATA_HOME", ".local/share") / "ada"


def config_dir() -> Path:
    return _base("XDG_CONFIG_HOME", ".config") / "ada"
