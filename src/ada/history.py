"""Per-run JSON history logs for debugging."""

from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from .config import Config

MAX_RUNS = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _disabled() -> bool:
    return os.environ.get("ADA_NO_HISTORY", "").strip().lower() in {"1", "true", "yes", "on"}


def history_dir() -> Path:
    override = os.environ.get("ADA_HISTORY_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_STATE_HOME")
    root = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return root / "ada" / "history"


def _prune(directory: Path) -> None:
    try:
        files = sorted(directory.glob("*.json"))
    except OSError:
        return
    excess = len(files) - (MAX_RUNS - 1)
    if excess <= 0:
        return
    for old in files[:excess]:
        try:
            old.unlink()
        except OSError:
            pass


class Recorder:
    def __init__(self, path: Path | None, data: dict | None = None):
        self.path = path
        self.data = data

    def _flush(self) -> None:
        if self.path is None or self.data is None:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            self.path = None

    def event(self, event_type: str, **fields) -> None:
        if self.data is None:
            return
        self.data["events"].append({"time": _now(), "type": event_type, **fields})
        self._flush()

    def finish(self, status: str, duration_ms: float, **fields) -> None:
        if self.data is None:
            return
        self.data.update(status=status, duration_ms=round(duration_ms, 1), finished_at=_now(), **fields)
        self._flush()
        self.path = None

    @property
    def file(self) -> Path | None:
        return self.path


def start(user_text: str, config: Config) -> Recorder:
    if _disabled():
        return Recorder(None)
    directory = history_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        _prune(directory)
    except OSError:
        return Recorder(None)

    now = datetime.now(timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%S%fZ") + "_" + secrets.token_hex(3)
    path = directory / f"{run_id}.json"
    data = {
        "id": run_id,
        "started_at": _now(),
        "user_input": user_text,
        "model": config.model,
        "base_url": config.base_url,
        "effort": config.effort,
        "status": "running",
        "duration_ms": None,
        "reply": None,
        "error": None,
        "events": [],
    }
    recorder = Recorder(path, data)
    recorder._flush()
    return recorder
