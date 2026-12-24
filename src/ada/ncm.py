"""Validation and execution of ncm-cli commands."""

from __future__ import annotations

import json
import subprocess

# Commands that publish content, spend AI credits, upload files, or change
# account/config state are blocked. Everything else in ncm-cli is allowed.
BLOCKED_TOP = {
    "login",
    "logout",
    "configure",
    "upgrade",
    "config",
    "cloudupload",
    "cloud",
    "diag",
    "aisong",
}

BLOCKED_SUBCOMMANDS = {
    ("comment", "post"),
    ("comment", "reply"),
    ("note", "publish"),
    ("note", "delete"),
    ("podcast", "voiceUpload"),
    ("podcast", "voicelistCreate"),
    ("podcast", "voicelistEdit"),
    ("podcast", "voiceUpdate"),
}

# Playback control commands do not take --userInput; everything else does.
PLAYBACK_COMMANDS = {
    "play",
    "pause",
    "resume",
    "stop",
    "next",
    "prev",
    "seek",
    "volume",
    "state",
    "queue",
}

MAX_OUTPUT_CHARS = 12000
MAX_SEARCH_RECORDS = 15


class NcmError(Exception):
    pass


def validate(args: list[str]) -> list[str]:
    if not isinstance(args, list) or not args:
        raise NcmError("args 必须是非空字符串数组")
    if not all(isinstance(arg, str) for arg in args):
        raise NcmError("args 的每一项都必须是字符串")
    top = args[0]
    if not top or top.startswith("-"):
        raise NcmError(f"非法命令: {top!r}")
    if top in BLOCKED_TOP:
        raise NcmError(f"出于安全考虑，ada 不允许执行 ncm-cli {top}")
    if len(args) > 1 and (top, args[1]) in BLOCKED_SUBCOMMANDS:
        raise NcmError(f"出于安全考虑，ada 不允许执行 ncm-cli {top} {args[1]}")
    return args


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + f"\n...（输出过长，已截断 {len(text) - MAX_OUTPUT_CHARS} 字符）"


def _slim_record(record: dict) -> dict:
    album = record.get("album")
    item = {
        "originalId": record.get("originalId"),
        "id": record.get("id"),
        "name": record.get("name"),
        "artists": [a.get("name") for a in (record.get("artists") or []) if isinstance(a, dict)],
        "album": album.get("name") if isinstance(album, dict) else None,
        "durationSec": round((record.get("duration") or 0) / 1000),
        "visible": record.get("visible"),
    }
    if record.get("vipFlag"):
        item["vip"] = True
    return item


def _condense(payload):
    data = payload.get("data") if isinstance(payload, dict) else None
    records = data.get("records") if isinstance(data, dict) else None
    if isinstance(records, list) and records and isinstance(records[0], dict) and (
        "originalId" in records[0] or "visible" in records[0] or "artists" in records[0]
    ):
        return {
            "code": payload.get("code"),
            "recordCount": data.get("recordCount"),
            "records": [_slim_record(r) for r in records[:MAX_SEARCH_RECORDS] if isinstance(r, dict)],
        }
    return payload


def _compact_json(text: str) -> str:
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return text
    try:
        payload = _condense(json.loads(stripped))
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except (json.JSONDecodeError, ValueError):
        return text


def run(args: list[str], user_text: str, timeout: float = 60.0, binary: str = "ncm-cli") -> str:
    cmd = validate(args)
    if cmd[0] not in PLAYBACK_COMMANDS and "--userInput" not in cmd:
        cmd = [*cmd, "--userInput", user_text]

    try:
        proc = subprocess.run(
            [binary, *cmd],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise NcmError("找不到 ncm-cli，请先安装并登录 ncm-cli") from exc
    except subprocess.TimeoutExpired as exc:
        raise NcmError(f"ncm-cli 执行超时（{timeout:g}s）") from exc

    output = (proc.stdout or "").strip()
    error = (proc.stderr or "").strip()
    body = _compact_json(output) if output else ""
    if error:
        body = f"{body}\n[stderr] {error}" if body else f"[stderr] {error}"
    if not body:
        body = "(无输出)"
    return _truncate(f"exit={proc.returncode}\n{body}")
