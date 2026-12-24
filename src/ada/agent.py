"""Minimal tool-calling agent loop for ncm-cli."""

from __future__ import annotations

import json
import os
import secrets
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, history, ncm
from .config import Config

SYSTEM_PROMPT = """你是 Ada，用来操作网易云音乐命令行工具 ncm-cli 的助手。用户用自然语言提出需求，你通过 run_ncm 调用 ncm-cli，然后用简洁中文回复。

规则：
1. 直接完成用户要求，不要询问确认；不确定参数时先调用 ncm-cli <命令> --help。流程尽量短：通常搜索一次再播放一次即可，找到可播放歌曲后立刻播放并回复，不要反复搜索，也不要连续执行相同命令。
2. 搜索命令是 ncm-cli search song|album|playlist|all|mv|podcast|voice --keyword "xxx"（没有 search artist；找艺人及专辑歌曲用 search all 或 search album）。
3. 结果中 id 是加密 ID，originalId 是明文 ID。visible 为 false 的歌曲不可播放，绝对不要播放或加入队列，也不要谎称已播放。
4. 播放歌曲：ncm-cli play --song --encrypted-id <id> --original-id <originalId>。多首歌时先 play 第一首，其余用 queue add --encrypted-id <id> --original-id <originalId> 加入队列。
5. 播放歌单：ncm-cli play --playlist --encrypted-id <歌单ID> --original-id <歌单ID>（歌单 ID 用数字）。
6. 播控：play / pause / resume / stop / next / prev / seek <秒> / volume <0-100> / state / queue。
7. 用户要求“最新”的歌曲或专辑时：不要依赖搜索结果的默认排序。用 search album 结果中的 publishDate 从新到旧选专辑，再用 ncm-cli album tracks --albumId <专辑加密 id> 查看歌曲（注意参数是专辑的 id，不是 originalId；可先 --help 确认）；若最新专辑里的歌曲 visible=false，说明不可播放，继续找下一张专辑，并在回复中说明最新的不可播。没有日期依据时不要声称“最新”。
8. 其他命令不要自己加 --userInput，程序会自动附加。
9. 回复用户时尽量给可点击链接，链接必须使用明文 ID：
   - 歌曲 https://music.163.com/#/song?id=<originalId>
   - 歌单 https://music.163.com/#/playlist?id=<id>
   - 专辑 https://music.163.com/#/album?id=<id>
   - 艺人 https://music.163.com/#/artist?id=<id>
10. 如果 ncm-cli 返回未登录，告诉用户先运行 ncm-cli login；如果返回“请求总量超限”，直接把原因告诉用户，不要重试。
11. 只根据工具返回的内容回答，不要编造歌曲、ID 或执行结果。
12. 不要调用 ncm-cli 的登录/登出/配置/升级/网盘上传/评论发布/笔记发布/播客发布/AI 写歌等命令。
13. 每次运行不自动继承上一次对话。用户说“上次/刚才错了/重试/改正/为什么失败”时，先用 read_history 查看最近运行记录（默认最近 5 次，不含本次），根据里面的命令和输出修正后再执行。如果返回的记录不够（例如返回了无关的旧记录），可增大 limit 或按 run_id 查看详情；不要因为只看到 1 条就断定没有更早的历史。
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_ncm",
            "description": "执行 ncm-cli 命令并返回退出码和输出",
            "parameters": {
                "type": "object",
                "properties": {
                    "args": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "传给 ncm-cli 的参数列表，例如 [\"next\"] 或 [\"search\",\"song\",\"--keyword\",\"xxx\"]",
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
            "description": "读取 ada 之前的运行历史记录，用于排查错误或按上次结果修正。不传参数返回最近几次运行摘要，传 run_id 返回该次运行详情。",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "返回最近几条运行摘要，默认 5，最大 10",
                    },
                    "run_id": {
                        "type": "string",
                        "description": "指定运行记录的 id，返回该次运行的详细事件",
                    },
                },
            },
        },
    },
]

MAX_STEPS = 12
MAX_TOKENS = 1024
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
                        raise ncm.NcmError("工具参数必须是 JSON 对象")
                    if name == "run_ncm":
                        if "args" not in parsed:
                            raise ncm.NcmError("工具参数必须是 {\"args\": [...]}")
                        key = json.dumps(parsed["args"], ensure_ascii=False, sort_keys=True)
                        seen_calls[key] = seen_calls.get(key, 0) + 1
                        if seen_calls[key] > MAX_REPEATS:
                            raise ncm.NcmError("同一命令已重复执行多次，请停止重试，换一种做法或直接回复用户")
                        command = ncm.build_command(parsed["args"], user_text)
                        result = ncm.run(parsed["args"], user_text, timeout=config.timeout)
                    elif name == "read_history":
                        limit = parsed.get("limit", 5)
                        run_id = parsed.get("run_id")
                        if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool)):
                            raise ncm.NcmError("limit 必须是整数")
                        if run_id is not None and not isinstance(run_id, str):
                            raise ncm.NcmError("run_id 必须是字符串")
                        current_id = recorder.data.get("id") if recorder.data else None
                        result = history.read_history(limit=limit or 5, run_id=run_id, exclude_id=current_id)
                    else:
                        raise ncm.NcmError(f"未知工具: {name}")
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
                except (json.JSONDecodeError, ncm.NcmError) as exc:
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
