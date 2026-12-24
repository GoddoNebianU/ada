"""Command line entry point for Ada."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time

from .agent import AgentError, run_agent
from .config import ConfigError, config_path, load_config

USAGE = """用法: ada "<你对网易云音乐说的话>"

示例:
  ada "切歌"
  ada "播放周杰伦的晴天"
  ada "现在放的是什么歌"

登录:
  ada --login    用网易云音乐 App 扫码登录（保存本地 cookie）
  ada --logout   清除本地登录 cookie

模型配置（环境变量或 ~/.config/ada/config.toml）:
  api_key   必需，或使用环境变量 ADA_API_KEY / OPENCODE_API_KEY
  base_url  必需，OpenAI 兼容接口地址，例如 https://opencode.ai/inference/go/openai/v1
  model     必需，模型 ID
  effort    可选，reasoning_effort，默认 none（更快）

内置音乐后端: api-enhanced（首次运行自动安装到 ~/.local/share/ada/api-enhanced，需要 Node.js >= 22）
"""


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


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    if args[0] in ("--login", "login"):
        return _login()
    if args[0] in ("--logout", "logout"):
        return _logout()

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
