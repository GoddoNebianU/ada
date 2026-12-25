"""Minimal tool-calling agent loop for Ada's built-in music commands."""

from __future__ import annotations

import json
import os
import secrets
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, history, i18n, music
from .config import Config

SYSTEM_PROMPT_EN = """You are Ada, a NetEase Cloud Music assistant. Use run_music for commands and reply briefly.

Commands (numeric IDs):
search song|album|playlist|artist|all --keyword "x"
play --song --original-id <id> | play --playlist --original-id <id>
pause|resume|stop|next|prev|state|seek <sec>|volume <0-100>
queue [add --original-id <id> [--next]|clear]
Other commands: run_music(["help"])

Rules:
- Act directly without confirmation; search once, play a playable result, then reply. Do not repeat commands.
- visible=false is unplayable; never play it or claim it played. Match artist and title; do not present covers as the original.
- Multiple songs: play the first, queue the rest. For "latest", sort albums by publishDate descending and check visible with album tracks.
- Include numeric-ID links: music.163.com/#/song|playlist|album|artist?id=<id>.
- If not logged in or many visible=false, tell the user to run `ada --login`. Report network/rate-limit errors without retrying.
- Do not invent results. Do not call login/logout/config/upgrade/upload/comment/note/podcast/AI-songwriting.
- If the user refers to a past error, retry, or correction, call read_history first.
"""

SYSTEM_PROMPT_ZH = """你是 Ada，网易云音乐助手。用 run_music 执行命令，回复简短。

命令（ID 为数字）：
search song|album|playlist|artist|all --keyword "x"
play --song --original-id <id> | play --playlist --original-id <id>
pause|resume|stop|next|prev|state|seek <秒>|volume <0-100>
queue [add --original-id <id> [--next]|clear]
其他：run_music(["help"])

规则：
- 直接执行，不确认；搜索后立刻播放可播放结果并回复，不重复命令。
- visible=false 不可播放；选艺人、歌名匹配的结果，不拿翻唱冒充；多首先播第一首，其余 queue add。
- 找“最新”按专辑 publishDate 倒序，album tracks 检查 visible。
- 回复带数字 ID 链接（music.163.com/#/song|playlist|album|artist?id=<id>）。
- 未登录或大量 visible=false 提示 `ada --login`；网络/风控报错直接说明，不重试。
- 不编造；不调用 login/logout/config/upgrade/upload/comment/note/podcast/AI写歌。
- 提到上次出错/重试/改正时先 read_history。
"""


def system_prompt() -> str:
    return i18n.pick(SYSTEM_PROMPT_EN, SYSTEM_PROMPT_ZH)


def build_tools() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "run_music",
                "description": i18n.pick(
                    "Run Ada built-in music commands; returns exit code and output",
                    "执行 Ada 内置音乐命令，返回退出码和输出",
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "args": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": i18n.pick(
                                'Argument list, e.g. ["next"] or ["search","song","--keyword","xxx"]',
                                '参数列表，如 ["next"] 或 ["search","song","--keyword","xxx"]',
                            ),
                        }
                    },
                    "required": ["args"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_history",
                "description": i18n.pick(
                    "Read earlier Ada runs to debug errors or correct a previous result; limit for summaries, run_id for details",
                    "读取 Ada 之前的运行记录，用于排查错误或修正上次结果；limit 返回摘要，run_id 返回详情",
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "description": i18n.pick(
                                "Number of recent summaries, default 5, max 10",
                                "最近几条摘要，默认 5，最大 10",
                            ),
                        },
                        "run_id": {
                            "type": "string",
                            "description": i18n.pick(
                                "Run record id; returns details",
                                "运行记录 id，返回详情",
                            ),
                        },
                    },
                },
            },
        },
    ]


SYSTEM_PROMPT = SYSTEM_PROMPT_EN
TOOLS = build_tools()

MAX_STEPS = 12
MAX_TOKENS = 512
MAX_REPEATS = 2


class AgentError(Exception):
    pass


def session_id() -> str:
    xdg = os.environ.get("XDG_STATE_HOME")
    root = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    path = root / "ada" / "session"
    try:
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    sid = "ses_" + secrets.token_hex(12)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sid + "\n", encoding="utf-8")
    except OSError:
        pass
    return sid


def endpoint(base_url: str) -> str:
    url = base_url.rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def _request(config: Config, payload: dict) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint(config.base_url),
        data=body,
        headers={
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
            "User-Agent": f"ada/{__version__}",
            "x-opencode-session": session_id(),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:800]
        raise AgentError(i18n.t("API request failed (HTTP {code}): {detail}", code=exc.code, detail=detail)) from exc
    except urllib.error.URLError as exc:
        raise AgentError(i18n.t("Cannot connect to model endpoint: {reason}", reason=exc.reason)) from exc
    except TimeoutError as exc:
        raise AgentError(i18n.t("Model endpoint timed out ({timeout}s)", timeout=f"{config.timeout:g}")) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AgentError(i18n.t("Model returned non-JSON content: {raw}", raw=raw[:300])) from exc
    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        message = err.get("message") if isinstance(err, dict) else str(err)
        raise AgentError(i18n.t("API returned error: {message}", message=message))
    return data


def chat(config: Config, messages: list[dict]) -> dict:
    payload = {
        "model": config.model,
        "messages": messages,
        "tools": build_tools(),
        "tool_choice": "auto",
        "max_tokens": MAX_TOKENS,
        "stream": False,
    }
    if config.effort:
        payload["reasoning_effort"] = config.effort
    return _request(config, payload)


def _snapshot(messages: list[dict]) -> list[dict]:
    return json.loads(json.dumps(messages, ensure_ascii=False))


def run_agent(config: Config, user_text: str) -> str:
    messages: list[dict] = [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": user_text},
    ]
    recorder = history.start(user_text, config)
    started = time.monotonic()
    seen_calls: dict[str, int] = {}

    try:
        for step in range(MAX_STEPS):
            recorder.event("model_request", step=step, messages=_snapshot(messages))
            call_started = time.monotonic()
            data = chat(config, messages)
            recorder.event(
                "model_response",
                step=step,
                duration_ms=round((time.monotonic() - call_started) * 1000, 1),
                response=data,
            )

            choices = data.get("choices") or []
            if not choices:
                raise AgentError(i18n.t("Model returned no choices"))
            message = choices[0].get("message") or {}
            tool_calls = message.get("tool_calls") or []

            assistant_msg: dict = {"role": "assistant", "content": message.get("content") or ""}
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            messages.append(assistant_msg)

            if not tool_calls:
                content = (message.get("content") or "").strip() or i18n.t("(model returned no content)")
                recorder.finish("ok", time.monotonic() - started, reply=content, transcript=messages)
                return content

            for call in tool_calls:
                call_id = call.get("id", "")
                fn = call.get("function") or {}
                name = fn.get("name") or ""
                raw_args = fn.get("arguments")
                tool_started = time.monotonic()
                parsed = None
                command = None
                try:
                    parsed = json.loads(raw_args or "{}")
                    if not isinstance(parsed, dict):
                        raise music.MusicError(i18n.t("Tool arguments must be a JSON object"))
                    if name == "run_music":
                        if "args" not in parsed:
                            raise music.MusicError(i18n.t('Tool arguments must be {"args": [...]}'))
                        key = json.dumps(parsed["args"], ensure_ascii=False, sort_keys=True)
                        seen_calls[key] = seen_calls.get(key, 0) + 1
                        if seen_calls[key] > MAX_REPEATS:
                            raise music.MusicError(
                                i18n.t("Same command repeated too many times; stop retrying and answer the user")
                            )
                        command = music.display_command(parsed["args"])
                        result = music.run_command(parsed["args"], user_text, timeout=config.timeout)
                    elif name == "read_history":
                        limit = parsed.get("limit", 5)
                        run_id = parsed.get("run_id")
                        if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool)):
                            raise music.MusicError(i18n.t("limit must be an integer"))
                        if run_id is not None and not isinstance(run_id, str):
                            raise music.MusicError(i18n.t("run_id must be a string"))
                        current_id = recorder.data.get("id") if recorder.data else None
                        result = history.read_history(limit=limit or 5, run_id=run_id, exclude_id=current_id)
                    else:
                        raise music.MusicError(i18n.t("Unknown tool: {name}", name=name))
                    event = {
                        "step": step,
                        "call_id": call_id,
                        "tool": name,
                        "raw_arguments": raw_args,
                        "args": parsed,
                        "duration_ms": round((time.monotonic() - tool_started) * 1000, 1),
                        "output": result,
                    }
                    if command is not None:
                        event["command"] = command
                    recorder.event("tool_call", **event)
                except (json.JSONDecodeError, music.MusicError) as exc:
                    recorder.event(
                        "tool_call",
                        step=step,
                        call_id=call_id,
                        tool=name,
                        raw_arguments=raw_args,
                        args=parsed,
                        command=command,
                        duration_ms=round((time.monotonic() - tool_started) * 1000, 1),
                        error=str(exc),
                    )
                    result = f"error: {exc}"
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": result,
                    }
                )

        raise AgentError(i18n.t("Exceeded maximum steps ({steps}); task incomplete", steps=MAX_STEPS))
    except BaseException as exc:
        recorder.finish(
            "error",
            time.monotonic() - started,
            error=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc(),
            transcript=messages,
        )
        raise
