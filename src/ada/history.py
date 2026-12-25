"""Per-run JSON history logs for debugging."""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from . import i18n
from .config import Config

MAX_RUNS = 200
MAX_READ_OUTPUT = 12000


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


def _short(text, limit: int) -> str:
    if not isinstance(text, str):
        return "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + i18n.t("… ({count} characters truncated)", count=len(text) - limit)


def _summarize(data: dict) -> dict:
    steps = []
    for ev in data.get("events") or []:
        if ev.get("type") != "tool_call":
            continue
        item = {"tool": ev.get("tool", "run_music")}
        if ev.get("command") is not None:
            item["command"] = ev["command"]
        elif ev.get("args") is not None:
            item["args"] = ev["args"]
        if ev.get("error"):
            item["error"] = ev["error"]
        if ev.get("output"):
            item["output"] = _short(ev["output"], 800)
        if ev.get("duration_ms") is not None:
            item["duration_ms"] = ev["duration_ms"]
        steps.append(item)
    return {
        "id": data.get("id"),
        "started_at": data.get("started_at"),
        "status": data.get("status"),
        "user_input": data.get("user_input"),
        "reply": _short(data.get("reply"), 1000) if data.get("reply") else None,
        "error": data.get("error"),
        "duration_ms": data.get("duration_ms"),
        "steps": steps,
    }


def _detail(data: dict) -> dict:
    events = []
    for ev in data.get("events") or []:
        kind = ev.get("type")
        if kind == "model_request":
            continue
        item = {"type": kind, "step": ev.get("step")}
        if kind == "tool_call":
            item["tool"] = ev.get("tool", "run_music")
            if ev.get("command") is not None:
                item["command"] = ev["command"]
            elif ev.get("args") is not None:
                item["args"] = ev["args"]
            if ev.get("error"):
                item["error"] = ev["error"]
            if ev.get("output"):
                item["output"] = _short(ev["output"], 1500)
        elif kind == "model_response":
            response = ev.get("response") or {}
            choices = response.get("choices") or []
            if choices and isinstance(choices[0], dict):
                message = choices[0].get("message") or {}
                item["content"] = _short(message.get("content"), 1500)
                calls = message.get("tool_calls") or []
                item["tool_calls"] = [
                    {
                        "name": (c.get("function") or {}).get("name"),
                        "arguments": _short((c.get("function") or {}).get("arguments"), 800),
                    }
                    for c in calls
                    if isinstance(c, dict)
                ]
        if ev.get("duration_ms") is not None:
            item["duration_ms"] = ev["duration_ms"]
        events.append(item)
    return {
        "id": data.get("id"),
        "started_at": data.get("started_at"),
        "status": data.get("status"),
        "user_input": data.get("user_input"),
        "reply": data.get("reply"),
        "error": data.get("error"),
        "traceback": _short(data.get("traceback"), 2000) if data.get("traceback") else None,
        "duration_ms": data.get("duration_ms"),
        "events": events,
    }


def read_history(limit: int = 3, run_id: str | None = None, exclude_id: str | None = None) -> str:
    if _disabled():
        return json.dumps({"error": i18n.t("History is disabled via ADA_NO_HISTORY")}, ensure_ascii=False)
    directory = history_dir()
    try:
        files = sorted(directory.glob("*.json"), reverse=True)
    except OSError:
        files = []

    if run_id is not None:
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
            return json.dumps({"error": i18n.t("Invalid run_id")}, ensure_ascii=False)
        matches = [f for f in files if f.stem == run_id]
        if not matches:
            matches = [f for f in files if f.stem.startswith(run_id)]
        if not matches:
            return json.dumps({"error": i18n.t("Run not found: {run_id}", run_id=run_id)}, ensure_ascii=False)
        try:
            data = json.loads(matches[0].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return json.dumps({"error": i18n.t("Cannot read run record: {exc}", exc=exc)}, ensure_ascii=False)
        result = {"run": _detail(data)}
    else:
        if not isinstance(limit, int) or isinstance(limit, bool):
            limit = 3
        limit = max(1, min(10, limit))
        runs = []
        for path in files:
            if exclude_id and path.stem == exclude_id:
                continue
            if len(runs) >= limit:
                break
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            runs.append(_summarize(data))
        result = {"runs": runs}

    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_READ_OUTPUT:
        text = text[:MAX_READ_OUTPUT] + i18n.t(
            "… (history output too long; {count} characters truncated)",
            count=len(text) - MAX_READ_OUTPUT,
        )
    return text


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
