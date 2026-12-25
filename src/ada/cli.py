"""Command line entry point for Ada."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time

from . import history, i18n, music
from .agent import AgentError, run_agent
from .config import ConfigError, config_path, load_config

USAGE_EN = """Usage:
  ada "<text>"                             Ask the AI to control NetEase Cloud Music
  ada music <command...>                  Run a music command directly (like run_music)
  ada history [--limit N] [--run-id ID]   Read run history (like read_history)
  ada tools                               List AI tools
  ada music help                          List music commands
  ada --login | --logout                  QR login / logout

Tool aliases: ada run_music ... / ada read_history ...

Config (env or ~/.config/ada/config.toml):
  required: ADA_API_KEY or OPENCODE_API_KEY, ADA_BASE_URL, ADA_MODEL
  optional: ADA_EFFORT (default none), ADA_TIMEOUT (default 60), proxy, ADA_LANG (en/zh)

Examples:
  ada "skip"
  ada "play Jay Chou's Sunny Day"
  ada music state
"""

USAGE_ZH = """用法:
  ada "<自然语言>"                         让 AI 操作网易云音乐
  ada music <命令...>                      直接执行音乐命令（同 run_music）
  ada history [--limit N] [--run-id ID]    查看运行历史（同 read_history）
  ada tools                                列出 AI 工具
  ada music help                           音乐命令列表
  ada --login | --logout                   扫码登录 / 退出

工具别名: ada run_music ... / ada read_history ...

配置（环境变量或 ~/.config/ada/config.toml）:
  ADA_API_KEY 或 OPENCODE_API_KEY, ADA_BASE_URL, ADA_MODEL 必需
  可选: ADA_EFFORT（默认 none）、ADA_TIMEOUT（默认 60）、proxy、ADA_LANG（en/zh）

示例:
  ada "切歌"
  ada "播放周杰伦的晴天"
  ada music state
"""

TOOL_USAGE = [
    (
        "run_music",
        "ada music <command...>",
        i18n.pick(
            "Run built-in music commands (search/play/queue/playlist). See ada music help.",
            "执行内置音乐命令（搜索/播放/队列/歌单等），ada music help 查看全部命令",
        ),
    ),
    (
        "read_history",
        "ada history [--limit N] [--run-id ID]",
        i18n.pick(
            "Read recent run summaries or one run's details.",
            "读取 Ada 之前的运行历史摘要或某次运行详情",
        ),
    ),
]


def usage() -> str:
    return i18n.pick(USAGE_EN, USAGE_ZH)


def _login() -> int:
    from . import backend

    try:
        info = backend.qr_start()
    except backend.BackendError as exc:
        print(i18n.t("Login failed: {exc}", exc=exc), file=sys.stderr)
        print(
            i18n.t(
                "If the QR endpoint times out, set a proxy and retry, e.g. HTTPS_PROXY=http://127.0.0.1:7890 ada --login"
            ),
            file=sys.stderr,
        )
        return 1

    print(i18n.t("Scan the QR code with the NetEase Cloud Music app:"))
    if info.get("png"):
        print(i18n.t("QR image: {path}", path=info["png"]))
        opener = shutil.which("xdg-open")
        if opener:
            try:
                subprocess.Popen([opener, info["png"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
    if info.get("url"):
        print(i18n.t("Login URL: {url}", url=info["url"]))
    sys.stdout.flush()

    last = None
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            result = backend.qr_check(info["key"])
        except backend.BackendError as exc:
            print(i18n.t("Failed to check login status: {exc}", exc=exc), file=sys.stderr)
            return 1
        status = result.get("status")
        if status == "ok":
            print(i18n.t("Login succeeded. Cookie saved."))
            return 0
        if status == "expired":
            print(i18n.t("QR code expired. Run ada --login again."), file=sys.stderr)
            return 1
        if status != last and result.get("message"):
            print(result["message"], file=sys.stderr, flush=True)
            last = status
        time.sleep(2)
    print(i18n.t("Timed out waiting for scan."), file=sys.stderr)
    return 1


def _logout() -> int:
    from . import backend

    backend.logout()
    print(i18n.t("Local login cookie cleared."))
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
        print(i18n.t("Usage: ada music <command...> (see ada music help)"), file=sys.stderr)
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
                raise ValueError(i18n.t("--limit expects an integer"))
            raw = argv[i]
        elif arg.startswith("--limit="):
            raw = arg.split("=", 1)[1]
        elif arg == "--run-id":
            i += 1
            if i >= len(argv):
                raise ValueError(i18n.t("--run-id expects a value"))
            run_id = argv[i]
            i += 1
            continue
        elif arg.startswith("--run-id="):
            run_id = arg.split("=", 1)[1]
            i += 1
            continue
        else:
            raise ValueError(i18n.t("Unknown option: {arg}", arg=arg))
        try:
            limit = int(raw)
        except ValueError as exc:
            raise ValueError(i18n.t("--limit must be an integer")) from exc
        i += 1
    return limit, run_id


def _history_cli(argv: list[str]) -> int:
    try:
        parsed = _parse_history_args(argv)
    except ValueError as exc:
        print(i18n.t("Error: {exc}", exc=exc), file=sys.stderr)
        return 2
    if parsed is None:
        print(i18n.t("Usage: ada history [--limit N] [--run-id ID]"), file=sys.stderr)
        return 0
    limit, run_id = parsed
    payload = _print_json_text(history.read_history(limit=limit, run_id=run_id))
    if isinstance(payload, dict) and payload.get("error"):
        return 1
    return 0


def _tools_cli() -> int:
    print(i18n.t("AI tools (all callable directly without the model):"))
    for name, cli_form, description in TOOL_USAGE:
        print(f"  {name:12s}  {cli_form}")
        print(f"                {description}")
    print("\n" + i18n.t("Tip: run ada music help for all music commands."))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(usage(), end="")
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
        print(usage(), end="")
        return 2

    try:
        config = load_config()
    except ConfigError as exc:
        print(i18n.t("Config error: {exc}", exc=exc), file=sys.stderr)
        print(i18n.t("Config file: {path}", path=config_path()), file=sys.stderr)
        return 2

    try:
        reply = run_agent(config, user_text)
    except AgentError as exc:
        print(i18n.t("Error: {exc}", exc=exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130

    print(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
