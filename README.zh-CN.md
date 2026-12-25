# ada

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)

一个快速、极简的网易云音乐 AI agent 命令行程序。命令行只接收一个参数：你对 AI 说的一句话。搜索、播放、切歌、队列、歌单、推荐、歌词都交给它。

Ada 不再调用系统里的 `ncm-cli`。音乐后端内置在项目里：通过 [NeteaseCloudMusicApiEnhanced/api-enhanced](https://github.com/NeteaseCloudMusicApiEnhanced/api-enhanced) 走网易云 App 协议（曲库与手机 App 一致，VIP 歌曲也能播放），由 `mpv` 负责本地播放。

## 前置条件

- [uv](https://docs.astral.sh/uv/)
- Node.js >= 22（用于内置的 api-enhanced 后端）
- `mpv`（本地播放）
- 一个 OpenAI 兼容的 Chat Completions 接口（示例配置为 OpenCode Go 的 DeepSeek Flash）

api-enhanced（`@neteasecloudmusicapienhanced/api`）会在首次运行时自动安装到 `~/.local/share/ada/api-enhanced`。

## 安装

```bash
uv tool install .
```

或直接从源码运行：

```bash
uv run ada "切歌"
```

## 登录

```bash
ada --login
```

会显示登录二维码（系统有 `xdg-open` 时会自动打开 `~/.local/state/ada/login_qr.png`）并打印登录链接，用网易云音乐 App 扫码确认即可。登录 cookie 保存在 `~/.local/state/ada/music_cookie`，权限为 `600`。

如果二维码接口超时，可在 `~/.config/ada/config.toml` 里固定设置一次代理：

```toml
proxy = "http://127.0.0.1:7890"
```

或只在单次命令里指定：

```bash
HTTPS_PROXY=http://127.0.0.1:7890 ada --login
```

代理设置变化后，Ada 会自动重启本地后端使其生效。

用 `ada --logout` 清除本地 cookie。

## 使用

命令行只接收一个参数：你对 AI 说的话。

```bash
ada "切歌"
ada "播放周杰伦的晴天"
ada "现在放的是什么歌"
ada "把 Taylor Swift 的 Love Story 加进播放队列"
```

### 直接调用工具（不经过模型）

AI 能调用的每个工具都可以由用户直接用 CLI 调用：

```bash
ada tools                         # 列出 AI 工具及对应的 CLI 调用方式
ada music help                    # 查看全部内置音乐命令
ada music state                   # 等同 run_music 工具
ada music search song --keyword "Love Story Taylor Swift"
ada music play --song --original-id 19292984
ada history --limit 5             # 等同 read_history 工具
ada history --run-id <id>         # 查看某次运行详情
```

`ada run_music ...` 和 `ada read_history ...` 是工具原名的别名。直接调用会输出格式化 JSON，失败时退出码非 0。

## 配置

不内置任何 API Key、模型名或 Base URL。配置来自环境变量或 TOML 文件（`~/.config/ada/config.toml`，可用 `ADA_CONFIG` 覆盖路径）。环境变量优先。

| 配置项 | 环境变量 | 说明 |
| --- | --- | --- |
| `api_key` | `ADA_API_KEY` 或 `OPENCODE_API_KEY` | 必需 |
| `base_url` | `ADA_BASE_URL` | 必需，OpenAI 兼容接口地址（可写 `.../v1` 或完整的 `.../chat/completions`） |
| `model` | `ADA_MODEL` | 必需 |
| `effort` | `ADA_EFFORT` | 可选，`reasoning_effort`，默认 `none` 以降低延迟 |
| `timeout` | `ADA_TIMEOUT` | 可选，单次模型请求超时秒数，默认 `60` |

参考 [config.example.toml](config.example.toml)：

```toml
api_key = "oc_sk_..."
base_url = "https://opencode.ai/inference/go/openai/v1"
model = "deepseek-v4.1-flash"
effort = "none"
timeout = 60
```

### 音乐后端选项

| 环境变量 | 说明 |
| --- | --- |
| `ADA_MUSIC_COOKIE` | 直接提供登录 cookie（优先于 cookie 文件） |
| `ADA_API_DIR` | api-enhanced 安装目录（默认 `~/.local/share/ada/api-enhanced`） |
| `ADA_API_PORT` | 本地 api-enhanced 端口（默认 `39001`） |
| `ADA_API_URL` | 使用已经在运行的外部 api-enhanced 服务，不自动启动 |
| `ADA_QUALITY` | 音质等级（默认 `jymaster` 超清母带，最高；不可用时依次降级为 `hires`/`lossless`/`exhigh`/`higher`/`standard`） |
| `ADA_PROXY` 或 config.toml 的 `proxy` | 网易云出站请求代理（未设置时回退到 `HTTPS_PROXY`/`HTTP_PROXY`） |
| `ADA_MPV` | `mpv` 可执行文件路径 |
| `ADA_NODE` / `ADA_NPM` | `node` / `npm` 路径 |
| `ADA_API_PACKAGE` | 覆盖 npm 包规格（默认 `@neteasecloudmusicapienhanced/api@4.42.0`） |

## 工作方式

1. 将你的话和一份精简的命令速查发给模型。
2. 模型通过 `run_music` 执行内置音乐命令（语法与 `ncm-cli` 类似，但所有 ID 都是数字 ID）；第二个工具 `read_history` 用于在你要求“改正/重试/查看失败原因”时读取之前的运行记录。
3. Ada 在进程内通过 api-enhanced 执行命令，并用常驻的本地播放器守护进程通过 JSON IPC 驱动 `mpv`（队列持久化在 `~/.local/state/ada/player.json`）。
4. 模型用中文总结结果，必要时附带 `music.163.com` 数字 ID 链接。

内置命令：

```text
search song|album|playlist|artist|all --keyword "xxx"
play --song --original-id <id>        play --playlist --original-id <歌单id>
pause / resume / stop / next / prev / state
seek <秒> / volume <0-100>
queue / queue add --original-id <id> [--next] / queue clear
song like|dislike|lyric --original-id <id>
playlist created|collected|create|tracks|add|remove
album tracks --albumId <id>
artist songs --artistId <id>
recommend daily|fm
user info|favorite|history
```

搜索结果里的 `visible` 表示当前账号能否播放；`visible=false` 的歌曲 Ada 不会播放。

为响应速度做的取舍：

- 只依赖 Python 标准库，无第三方运行时依赖，启动快。
- 系统提示词精简固定，并持久化 `x-opencode-session` 以复用提示缓存。
- 默认关闭推理（`effort = "none"`）。
- 搜索返回的 JSON 会压缩为关键字段（歌曲最多 15 条；专辑/歌单/艺人保留日期、曲目数等，最多 5 条）。
- 判断“最新”时按专辑 `publishDate` 降序并检查 `visible`，不依赖搜索默认排序。
- 单次请求最多 `12` 步工具循环；相同命令最多执行 2 次；工具输出超过 12000 字符会截断。

## 后端说明

- 默认音质为 `jymaster`（超清母带，账号可用的最高档）；某首歌没有母带音源时，按 `hires` → `lossless` → `exhigh` → `higher` → `standard` 自动降级。
- api-enhanced 使用逆向的网易云 App 协议 + 你自己的账号 cookie，属于非官方接口；网易改版或风控时可能失效。请只用于自己的账号，不要分享或分发 cookie。
- 本地 api-enhanced 只监听 `127.0.0.1`，cookie 通过 `Cookie` 请求头发送，不会出现在 URL 中。
- 首次运行会安装 npm 后端依赖（约 300 个包），可能需要 30 秒左右。

## 调试历史

每次运行都会在 `~/.local/state/ada/history/<时间戳>_<id>.json`（XDG state 目录）写入一份 JSON 记录，包含：用户输入、模型与接口地址、每次模型请求/响应及耗时、每条音乐命令的参数与输出、最终回复、异常堆栈和最终消息记录。API Key 和 cookie 不会写入。

每次运行是独立的：新的调用不会自动继承上一次对话。如果想让 Ada 改正上次的错误，直接在话里说明并让它查历史，例如：

```bash
ada "上次切歌的结果不对，查看历史记录后改正"
ada "刚才为什么超过最大步数？查看上一次运行记录"
```

模型会调用 `read_history`（返回最近几次运行摘要，或按 `run_id` 返回某次运行的详细事件），根据里面的命令和输出修正。`read_history` 只读取 Ada 自己的历史目录，并遵守 `ADA_NO_HISTORY`。

```bash
ls -lt ~/.local/state/ada/history | head
jq '{status, user_input, reply, events: [.events[] | {type, step, command, duration_ms, error}]}' \
  ~/.local/state/ada/history/$(ls -t ~/.local/state/ada/history | head -1)
```

- 只保留最近 200 次运行，更旧的会自动清理。
- 可用 `ADA_HISTORY_DIR` 修改目录。
- 设置 `ADA_NO_HISTORY=1` 可完全关闭历史记录。

## 安全边界

Ada 只执行内置后端实现的安全命令；以下 `ncm-cli` 风格命令被拒绝，避免模型误改账号/配置、发布内容、上传文件或消耗 AI 写歌额度：

- 账户与配置：`login`、`logout`、`configure`、`upgrade`、`config`、`diag`
- 上传与 AI 写歌：`cloudupload`、`cloud`、`aisong`
- 评论/笔记/播客等发布类命令在内置后端中未实现。

播放状态由本地 Unix socket 守护进程管理（`~/.local/state/ada/player.sock`，权限 `600`），通信内容为纯 JSON，不调用 shell。

## 开发

```bash
uv sync
uv run python -m unittest discover -s tests
```

## 许可证

[MIT](LICENSE)
