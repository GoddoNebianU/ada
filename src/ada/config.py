"""Configuration loading for Ada.

No credentials, endpoint, or model are baked in: values come from a TOML
config file and/or environment variables.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import i18n


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    api_key: str
    base_url: str
    model: str
    effort: str
    timeout: float


def config_path() -> Path:
    override = os.environ.get("ADA_CONFIG")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    root = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return root / "ada" / "config.toml"


def _read_file(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(i18n.t("Cannot read config file {path}: {exc}", path=path, exc=exc)) from exc


def _pick(env_names: tuple[str, ...], data: dict, key: str) -> str:
    for name in env_names:
        value = os.environ.get(name)
        if value:
            return value.strip()
    value = data.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def load_config() -> Config:
    path = config_path()
    data = _read_file(path)

    api_key = _pick(("ADA_API_KEY", "OPENCODE_API_KEY"), data, "api_key")
    base_url = _pick(("ADA_BASE_URL",), data, "base_url")
    model = _pick(("ADA_MODEL",), data, "model")
    effort = _pick(("ADA_EFFORT",), data, "effort") or "none"
    timeout_raw = _pick(("ADA_TIMEOUT",), data, "timeout")

    missing = []
    if not api_key:
        missing.append(i18n.t("api_key (ADA_API_KEY or OPENCODE_API_KEY)"))
    if not base_url:
        missing.append(i18n.t("base_url (ADA_BASE_URL)"))
    if not model:
        missing.append(i18n.t("model (ADA_MODEL)"))
    if missing:
        raise ConfigError(
            i18n.t(
                "Missing config: {missing}\nSet env vars or write {path} (see config.example.toml).",
                missing=", ".join(missing),
                path=path,
            )
        )

    try:
        timeout = float(timeout_raw) if timeout_raw else 60.0
    except ValueError as exc:
        raise ConfigError(i18n.t("timeout must be a number: {raw}", raw=repr(timeout_raw))) from exc

    return Config(
        api_key=api_key,
        base_url=base_url,
        model=model,
        effort=effort,
        timeout=timeout,
    )
