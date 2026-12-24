"""Command line entry point for Ada."""

from __future__ import annotations

import sys

from .agent import AgentError, run_agent
from .config import ConfigError, config_path, load_config

USAGE = """用法: ada "<你对网易云音乐说的话>"

示例:
  ada "切歌"
  ada "播放周杰伦的晴天"
  ada "现在放的是什么歌"

配置（环境变量或 ~/.config/ada/config.toml）:
  api_key   必需，或使用环境变量 ADA_API_KEY / OPENCODE_API_KEY
  base_url  必需，OpenAI 兼容接口地址，例如 https://opencode.ai/inference/go/openai/v1
  model     必需，模型 ID
  effort    可选，reasoning_effort，默认 none（更快）
"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0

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
