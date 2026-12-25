"""Command line entry point for Ada."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time

from . import history, music
from .agent import AgentError, run_agent
from .config import ConfigError, config_path, load_config

USAGE = """用法:
  ada "<自然语言>"                         让 AI 操作网易云音乐
  ada music <命令...>                      直接执行音乐命令（同 run_music）
  ada history [--limit N] [--run-id ID]    查看运行历史（同 read_history）
  ada tools                                列出 AI 工具
  ada music help                           音乐命令列表
  ada --login | --logout                   扫码登录 / 退出

工具别名: ada run_music ... / ada read_history ...

配置（环境变量或 ~/.config/ada/config.toml）:
  ADA_API_KEY 或 OPENCODE_API_KEY, ADA_BASE_URL, ADA_MODEL 必需
  可选: ADA_EFFORT（默认 none）、ADA_TIMEOUT（默认 60）、proxy

示例:
  ada "切歌"
  ada "播放周杰伦的晴天"
  ada music state
"""

TOOL_USAGE = [
    ("run_music", "ada music <命令...>", "执行内置音乐命令（搜索/播放/队列/歌单等），ada music help 查看全部命令"),
    ("read_history", "ada history [--limit N] [--run-id ID]", "读取 Ada 之前的运行历史摘要或某次运行详情"),
]


def _login() -> int:
    from . import backend

    try:
        info = backend.qr_start()
    except backend.BackendError as exc:
        print(f"登录失败: {exc}", file=sys.stderr)
        print("如果二维码接口超时，可设置代理后重试，例如 HTTPS_PROXY=http://127.0.0.1:7890 ada --login", file=sys.stderr)
        return 1

    print("请用网易云音乐 App 扫码登录：")
    if info.get("png"):
        print(f"二维码图片: {info['png']}")
        opener = shutil.which("xdg-open")
        if opener:
            try:
                subprocess.Popen([opener, info["png"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
    if info.get("url"):
        print(f"登录链接: {info['url']}")
    sys.stdout.flush()

    last = None
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            result = backend.qr_check(info["key"])
        except backend.BackendError as exc:
            print(f"查询登录状态失败: {exc}", file=sys.stderr)
            return 1
        status = result.get("status")
        if status == "ok":
            print("登录成功，cookie 已保存。")
            return 0
        if status == "expired":
            print("二维码已过期，请重新运行 ada --login。", file=sys.stderr)
            return 1
        if status != last and result.get("message"):
            print(result["message"], file=sys.stderr, flush=True)
            last = status
        time.sleep(2)
    print("等待扫码超时。", file=sys.stderr)
    return 1


def _logout() -> int:
    from . import backend

    backend.logout()
    print("已清除本地登录 cookie。")
    return 0


def _print_json_text(text: str) -> object:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        print(text)
        return None
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return payload


def _music_cli(argv: list[str]) -> int:
    if not argv:
        print("用法: ada music <命令...>（ada music help 查看全部命令）", file=sys.stderr)
        return 2
    result = music.run_command(argv, max_output=None)
    if not result.startswith("exit=") or "\n" not in result:
        print(result)
        return 1
    head, body = result.split("\n", 1)
    try:
        code = int(head.split("=", 1)[1])
    except (IndexError, ValueError):
        code = 1
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        print(body)
        return code or 1
    if isinstance(payload, dict) and isinstance(payload.get("usage"), str) and len(payload) == 1:
        print(payload["usage"], end="")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if code == 0 else (code or 1)


def _parse_history_args(argv: list[str]) -> tuple[int, str | None] | None:
    limit = 5
    run_id = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-h", "--help"):
            return None
        if arg in ("--limit", "-l"):
            i += 1
            if i >= len(argv):
                raise ValueError("--limit 需要一个整数")
            raw = argv[i]
        elif arg.startswith("--limit="):
            raw = arg.split("=", 1)[1]
        elif arg == "--run-id":
            i += 1
            if i >= len(argv):
                raise ValueError("--run-id 需要一个值")
            run_id = argv[i]
            i += 1
            continue
        elif arg.startswith("--run-id="):
            run_id = arg.split("=", 1)[1]
            i += 1
            continue
        else:
            raise ValueError(f"未知参数: {arg}")
        try:
            limit = int(raw)
        except ValueError as exc:
            raise ValueError("--limit 必须是整数") from exc
        i += 1
    return limit, run_id


def _history_cli(argv: list[str]) -> int:
    try:
        parsed = _parse_history_args(argv)
    except ValueError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    if parsed is None:
        print("用法: ada history [--limit N] [--run-id ID]", file=sys.stderr)
        return 0
    limit, run_id = parsed
    payload = _print_json_text(history.read_history(limit=limit, run_id=run_id))
    if isinstance(payload, dict) and payload.get("error"):
        return 1
    return 0


def _tools_cli() -> int:
    print("AI 可调用的工具（均可不经过模型直接调用）：")
    for name, cli_form, description in TOOL_USAGE:
        print(f"  {name:12s}  {cli_form}")
        print(f"                {description}")
    print("\n提示: ada music help 查看所有音乐命令。")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    if args[0] in ("--login", "login", "logout", "--logout"):
        return _login() if args[0] in ("--login", "login") else _logout()
    if args[0] in ("music", "run_music"):
        return _music_cli(args[1:])
    if args[0] in ("history", "read_history"):
        return _history_cli(args[1:])
    if args[0] == "tools":
        return _tools_cli()

    user_text = " ".join(args).strip()
    if not user_text:
        print(USAGE, end="")
        return 2

    try:
        config = load_config()
    except ConfigError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        print(f"当前配置文件: {config_path()}", file=sys.stderr)
        return 2

    try:
        reply = run_agent(config, user_text)
    except AgentError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130

    print(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
