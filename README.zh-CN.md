# ada

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)

一个专门用来操作 `ncm-cli` 的极简 AI agent 命令行程序。命令行只接收一个参数：你对 AI 说的一句话。Ada 让模型调用 `ncm-cli` 完成搜索、播放、切歌、队列、歌单等操作。

## 前置条件

- 已安装 `ncm-cli` 并已登录（`ncm-cli login --check` 通过）
- [uv](https://docs.astral.sh/uv/)
- 一个 OpenAI 兼容的 Chat Completions 接口（示例配置为 OpenCode Go 的 DeepSeek Flash）

## 安装

```bash
uv tool install .
```

或直接从源码运行：

```bash
uv run ada "切歌"
```

## 使用

命令行只接收一个参数：你对 AI 说的话。

```bash
ada "切歌"
ada "播放周杰伦的晴天"
ada "现在放的是什么歌"
ada "把周杰伦的晴天加进播放队列"
```

## 配置

不内置任何 API Key、模型名或 Base URL。配置来自环境变量或 TOML 文件（`~/.config/ada/config.toml`，可用 `ADA_CONFIG` 覆盖路径）。环境变量优先。

| 配置项 | 环境变量 | 说明 |
| --- | --- | --- |
| `api_key` | `ADA_API_KEY` 或 `OPENCODE_API_KEY` | 必需 |
| `base_url` | `ADA_BASE_URL` | 必需，OpenAI 兼容接口地址（可写 `.../v1` 或完整的 `.../chat/completions`） |
| `model` | `ADA_MODEL` | 必需 |
| `effort` | `ADA_EFFORT` | 可选，`reasoning_effort`，默认 `none` 以降低延迟 |
| `timeout` | `ADA_TIMEOUT` | 可选，单次请求与 `ncm-cli` 超时秒数，默认 `60` |

参考 [config.example.toml](config.example.toml)：

```toml
api_key = "oc_sk_..."
base_url = "https://opencode.ai/inference/go/openai/v1"
model = "deepseek-v4.1-flash"
effort = "none"
timeout = 60
```

也可只用环境变量：

```bash
export OPENCODE_API_KEY="oc_sk_..."
export ADA_BASE_URL="https://opencode.ai/inference/go/openai/v1"
export ADA_MODEL="deepseek-v4.1-flash"
ada "切歌"
```

## 工作方式

1. 将你的话和一份精简的 `ncm-cli` 使用说明发给模型。
2. 模型通过 `run_ncm` 选择 `ncm-cli` 命令；第二个工具 `read_history` 用于在你要求“改正/重试/查看失败原因”时读取之前的运行记录。
3. Ada 校验并执行命令（非播控命令自动附加 `--userInput`），把输出回传给模型。
4. 模型用中文总结结果，必要时附带 `music.163.com` 明文 ID 链接。

为响应速度做的取舍：

- 只依赖 Python 标准库，无第三方运行时依赖，启动快。
- 系统提示词精简固定，并持久化 `x-opencode-session` 以复用提示缓存。
- 默认关闭推理（`effort = "none"`）。
- `ncm-cli` 搜索返回的 JSON 会压缩为关键字段（歌曲最多 15 条；专辑/歌单/艺人保留日期、曲目数等，最多 5 条），避免模型读取 30 条冗长记录。
- 判断“最新”时按专辑 `publishDate` 降序并检查 `visible`，不依赖搜索默认排序。
- 单次请求最多 `12` 步工具循环；工具输出超过 12000 字符会截断。
- 如需更低延迟，可把 `model` 换成服务商提供的更快变体（OpenCode Go 示例提供 `deepseek-v4.1-flash-fast`）。

## 调试历史

每次运行都会在 `~/.local/state/ada/history/<时间戳>_<id>.json`（XDG state 目录）写入一份 JSON 记录，包含：用户输入、模型与接口地址、每次模型请求/响应及耗时、每条 `ncm-cli` 命令的完整参数与输出、最终回复、异常堆栈和最终消息记录。API Key 不会写入。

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

为防止模型误操作，Ada 拒绝执行以下 `ncm-cli` 命令：

- 账户与配置：`login`、`logout`、`configure`、`upgrade`、`config`、`diag`
- 上传与 AI 写歌：`cloudupload`、`cloud`、`aisong`
- 公开发布：`comment post/reply`、`note publish/delete`、`podcast voiceUpload/voicelistCreate/voicelistEdit/voiceUpdate`

播放控制（`play`、`pause`、`resume`、`stop`、`next`、`prev`、`seek`、`volume`、`state`、`queue`）不会附加 `--userInput`，其余允许的命令会自动追加 `--userInput "<用户原话>"`。

## 开发

```bash
uv sync
uv run python -m unittest discover -s tests
```

## 许可证

[MIT](LICENSE)
