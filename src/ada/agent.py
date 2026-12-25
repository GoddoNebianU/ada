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

from . import __version__, history, music
from .config import Config

SYSTEM_PROMPT = """你是 Ada，内置网易云音乐播放器助手。通过 run_music 执行命令，用简短中文回复。

常用命令（ID 均为数字）：
search song|album|playlist|artist|all --keyword "x"
play --song --original-id <id>；play --playlist --original-id <id>
pause|resume|stop|next|prev|state|seek <秒>|volume <0-100>
queue [add --original-id <id> [--next]|clear]
其他命令先执行 run_music(["help"])。

规则：
- 直接执行，不确认；流程最短：搜索一次后立刻播放可播放结果并回复，不重复命令。
- visible=false 不可播放，别播放或谎称播放；优先艺人、歌名都匹配的结果，不拿翻唱冒充原曲。
- 多首歌：先 play 第一首，其余 queue add。找“最新”按专辑 publishDate 从新到旧，用 album tracks --albumId <id> 查歌并检查 visible；不可播就换下一张并说明。
- 回复给链接（数字 ID）：歌曲 https://music.163.com/#/song?id=<id> ，歌单 .../playlist?id=<id> ，专辑 .../album?id=<id> ，艺人 .../artist?id=<id>
- 未登录或大量 visible=false 时提示运行 `ada --login`；网络/风控报错直接说明，不重试。
- 不编造；不调用 login/logout/config/upgrade/upload/comment/note/podcast/AI写歌。
- 用户提到上次/刚才出错、重试或改正时，先用 read_history 查最近记录再处理。
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_music",
            "description": "执行 Ada 内置音乐命令，返回退出码和输出",
            "parameters": {
                "type": "object",
                "properties": {
                    "args": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "参数列表，如 [\"next\"] 或 [\"search\",\"song\",\"--keyword\",\"xxx\"]",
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
            "description": "读取 Ada 之前的运行记录，用于排查错误或修正上次结果；limit 返回摘要，run_id 返回详情",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "最近几条摘要，默认 5，最大 10"},
                    "run_id": {"type": "string", "description": "运行记录 id，返回详情"},
                },
            },
        },
    },
]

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
        raise AgentError(f"API 请求失败（HTTP {exc.code}）: {detail}") from exc
    except urllib.error.URLError as exc:
        raise AgentError(f"无法连接模型接口: {exc.reason}") from exc
    except TimeoutError as exc:
        raise AgentError(f"模型接口超时（{config.timeout:g}s）") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AgentError(f"模型返回了非 JSON 内容: {raw[:300]}") from exc
    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        message = err.get("message") if isinstance(err, dict) else str(err)
        raise AgentError(f"API 返回错误: {message}")
    return data


def chat(config: Config, messages: list[dict]) -> dict:
    payload = {
        "model": config.model,
        "messages": messages,
        "tools": TOOLS,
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
        {"role": "system", "content": SYSTEM_PROMPT},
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
                raise AgentError("模型没有返回 choices")
            message = choices[0].get("message") or {}
            tool_calls = message.get("tool_calls") or []

            assistant_msg: dict = {"role": "assistant", "content": message.get("content") or ""}
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            messages.append(assistant_msg)

            if not tool_calls:
                content = (message.get("content") or "").strip() or "（模型没有返回内容）"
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
                        raise music.MusicError("工具参数必须是 JSON 对象")
                    if name == "run_music":
                        if "args" not in parsed:
                            raise music.MusicError("工具参数必须是 {\"args\": [...]}")
                        key = json.dumps(parsed["args"], ensure_ascii=False, sort_keys=True)
                        seen_calls[key] = seen_calls.get(key, 0) + 1
                        if seen_calls[key] > MAX_REPEATS:
                            raise music.MusicError("同一命令已重复执行多次，请停止重试，换一种做法或直接回复用户")
                        command = music.display_command(parsed["args"])
                        result = music.run_command(parsed["args"], user_text, timeout=config.timeout)
                    elif name == "read_history":
                        limit = parsed.get("limit", 5)
                        run_id = parsed.get("run_id")
                        if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool)):
                            raise music.MusicError("limit 必须是整数")
                        if run_id is not None and not isinstance(run_id, str):
                            raise music.MusicError("run_id 必须是字符串")
                        current_id = recorder.data.get("id") if recorder.data else None
                        result = history.read_history(limit=limit or 5, run_id=run_id, exclude_id=current_id)
                    else:
                        raise music.MusicError(f"未知工具: {name}")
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

        raise AgentError(f"超过最大步数（{MAX_STEPS}），任务未完成")
    except BaseException as exc:
        recorder.finish(
            "error",
            time.monotonic() - started,
            error=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc(),
            transcript=messages,
        )
        raise
