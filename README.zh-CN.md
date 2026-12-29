# ada

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)

网易云音乐 AI agent 命令行程序。只接收一句自然语言，内置 api-enhanced 后端和 mpv 播放。

![命令行帮助](screenshots/help-zh.png)

## 前置条件

- `uv`
- Node.js >= 22
- `mpv`
- 一个 OpenAI 兼容的 Chat Completions 接口

## 安装

```bash
uv tool install .
# 或直接从源码运行
uv run ada "切歌"
```

## 登录

```bash
ada --login    # 用网易云音乐 App 扫码
ada --logout
```

Cookie 保存在 `~/.local/state/ada/music_cookie`（权限 600）。

登录超时可在 `~/.config/ada/config.toml` 设置代理：

```toml
proxy = "http://127.0.0.1:7890"
```

## 使用

```bash
ada "切歌"
ada "播放周杰伦的晴天"
ada "现在放的是什么歌"
```

### 直接调用工具

AI 能用的工具都可以不经过模型直接调用：

```bash
ada tools
ada music help
ada music state
ada music search song --keyword "Love Story"
ada music play --song --original-id 19292984
ada history --limit 5
ada history --run-id <id>
```

`ada run_music ...`、`ada read_history ...` 是工具原名别名。直接调用输出格式化 JSON，失败时退出码非 0。

## 配置

环境变量优先于 `~/.config/ada/config.toml`（可用 `ADA_CONFIG` 改路径）。

| 配置项 | 环境变量 | 说明 |
| --- | --- | --- |
| `api_key` | `ADA_API_KEY` / `OPENCODE_API_KEY` | 必需 |
| `base_url` | `ADA_BASE_URL` | 必需，OpenAI 兼容接口地址 |
| `model` | `ADA_MODEL` | 必需 |
| `effort` | `ADA_EFFORT` | 可选，`reasoning_effort`，默认 `none` |
| `timeout` | `ADA_TIMEOUT` | 可选，超时秒数，默认 `60` |
| — | `ADA_LANG` | 可选，界面/提示词语言：`en`（默认）或 `zh` |

```toml
api_key = "oc_sk_..."
base_url = "https://opencode.ai/inference/go/openai/v1"
model = "deepseek-v4.1-flash"
effort = "none"
timeout = 60
proxy = "http://127.0.0.1:7890"
```

语言：默认英文，设置 `ADA_LANG=zh`（或 `zh_*` locale）切换中文。

后端选项：`ADA_MUSIC_COOKIE`、`ADA_API_DIR`、`ADA_API_PORT`、`ADA_API_URL`、`ADA_API_PACKAGE`、`ADA_QUALITY`（默认 `jymaster`）、`ADA_MPV`、`ADA_NODE`、`ADA_NPM`。

## 音乐命令

```text
search song|album|playlist|artist|all --keyword "xxx"
play --song --original-id <id>
play --playlist --original-id <歌单id>
pause | resume | stop | next | prev | state
seek <秒> | volume <0-100>
queue | queue add --original-id <id> [--next] | queue clear
song like|dislike|lyric --original-id <id>
playlist created|collected|create|tracks|add|remove
album tracks --albumId <id>
artist songs --artistId <id>
recommend daily|fm
user info|favorite|history
```

默认音质 `jymaster`，不可用时依次降级为 `hires`、`lossless`、`exhigh`、`higher`、`standard`。

## 历史记录

运行记录保存在 `~/.local/state/ada/history/<时间戳>_<id>.json`，不写入 API Key 和 cookie。

```bash
ada history --limit 5
ada "上次失败了，查看历史记录后重试"
```

可用 `ADA_HISTORY_DIR` 改目录，`ADA_NO_HISTORY=1` 关闭。

## 安全

只执行内置命令。禁止：`login`、`logout`、`configure`、`upgrade`、`config`、`diag`、`cloudupload`、`cloud`、`aisong`；发布类命令未实现。

本地后端只监听 `127.0.0.1`。api-enhanced 为非官方接口，使用你自己的账号 cookie。

## 开发

```bash
uv sync
uv run python -m unittest discover -s tests
```

## 许可证

[MIT](LICENSE)
