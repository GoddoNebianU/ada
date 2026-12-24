"""Minimal tool-calling agent loop for ncm-cli."""

from __future__ import annotations

import json
import os
import secrets
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, ncm
from .config import Config

SYSTEM_PROMPT = """你是 Ada，用来操作网易云音乐命令行工具 ncm-cli 的助手。用户用自然语言提出需求，你通过 run_ncm 调用 ncm-cli，然后用简洁中文回复。

规则：
1. 直接完成用户要求，不要询问确认；不确定参数时先调用 ncm-cli <命令> --help。
2. 搜索歌曲：ncm-cli search song --keyword "xxx"。结果中 id 是加密 ID，originalId 是明文 ID。visible 为 false 的歌曲不可播放，绝对不要播放或加入队列。
3. 播放歌曲：ncm-cli play --song --encrypted-id <id> --original-id <originalId>。多首歌时先 play 第一首，其余用 queue add --encrypted-id <id> --original-id <originalId> 加入队列。
4. 播放歌单：ncm-cli play --playlist --encrypted-id <歌单ID> --original-id <歌单ID>（歌单 ID 用数字）。
5. 播控：play / pause / resume / stop / next / prev / seek <秒> / volume <0-100> / state / queue。
6. 其他命令不要自己加 --userInput，程序会自动附加。
7. 回复用户时尽量给可点击链接，链接必须使用明文 ID：
   - 歌曲 https://music.163.com/#/song?id=<originalId>
   - 歌单 https://music.163.com/#/playlist?id=<id>
   - 专辑 https://music.163.com/#/album?id=<id>
   - 艺人 https://music.163.com/#/artist?id=<id>
8. 如果 ncm-cli 返回未登录，告诉用户先运行 ncm-cli login；如果返回“请求总量超限”，直接把原因告诉用户，不要重试。
9. 只根据工具返回的内容回答，不要编造歌曲、ID 或执行结果。
10. 不要调用 ncm-cli 的登录/登出/配置/升级/网盘上传/评论发布/笔记发布/播客发布/AI 写歌等命令。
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
    }
]

MAX_STEPS = 8
MAX_TOKENS = 1024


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


def run_agent(config: Config, user_text: str) -> str:
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]

    for _ in range(MAX_STEPS):
        data = chat(config, messages)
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
            content = (message.get("content") or "").strip()
            return content or "（模型没有返回内容）"

        for call in tool_calls:
            call_id = call.get("id", "")
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict) or "args" not in args:
                    raise ncm.NcmError("工具参数必须是 {\"args\": [...]}")
                result = ncm.run(args["args"], user_text, timeout=config.timeout)
            except (json.JSONDecodeError, ncm.NcmError) as exc:
                result = f"error: {exc}"
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": result,
                }
            )

    raise AgentError(f"超过最大步数（{MAX_STEPS}），任务未完成")
