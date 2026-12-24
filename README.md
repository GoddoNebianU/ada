# ada

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)

A fast, minimal AI agent CLI that operates `ncm-cli` with a single natural-language argument. Tell it what you want in one sentence and Ada lets the model call `ncm-cli` to search, play, skip tracks, manage the queue, handle playlists, and more.

## Requirements

- `ncm-cli` installed and logged in (`ncm-cli login --check` passes)
- [uv](https://docs.astral.sh/uv/)
- Any OpenAI-compatible Chat Completions endpoint (the example config shows OpenCode Go with DeepSeek Flash)

## Install

```bash
uv tool install .
```

Or run straight from the source tree:

```bash
uv run ada "skip"
```

## Usage

The CLI takes exactly one argument: what you want to say to the AI.

```bash
ada "skip"
ada "play Jay Chou's Sunny Day"
ada "what song is playing right now?"
ada "add Jay Chou's Sunny Day to the queue"
```

## Configuration

No API key, model, or base URL is baked in. Configuration comes from environment variables or a TOML file (`~/.config/ada/config.toml`, path overridable via `ADA_CONFIG`). Environment variables take precedence.

| Option | Environment | Description |
| --- | --- | --- |
| `api_key` | `ADA_API_KEY` or `OPENCODE_API_KEY` | Required |
| `base_url` | `ADA_BASE_URL` | Required, OpenAI-compatible endpoint (with `/v1` or the full `/chat/completions`) |
| `model` | `ADA_MODEL` | Required |
| `effort` | `ADA_EFFORT` | Optional `reasoning_effort`; defaults to `none` for lower latency |
| `timeout` | `ADA_TIMEOUT` | Optional per-request and `ncm-cli` timeout in seconds; defaults to `60` |

See [config.example.toml](config.example.toml):

```toml
api_key = "oc_sk_..."
base_url = "https://opencode.ai/inference/go/openai/v1"
model = "deepseek-v4.1-flash"
effort = "none"
timeout = 60
```

Or use environment variables only:

```bash
export OPENCODE_API_KEY="oc_sk_..."
export ADA_BASE_URL="https://opencode.ai/inference/go/openai/v1"
export ADA_MODEL="deepseek-v4.1-flash"
ada "skip"
```

## How it works

1. Sends your sentence and a compact `ncm-cli` usage guide to the model.
2. The model chooses a `ncm-cli` command through `run_ncm`; a second tool `read_history` lets it inspect earlier ada runs when you ask it to fix or retry something.
3. Ada validates and runs it (automatically appending `--userInput` to non-playback commands), then hands the output back to the model.
4. The model summarizes the result in natural language, including `music.163.com` links with plain numeric IDs when useful.

Choices made for speed:

- Standard library only; no third-party runtime dependencies, so startup is fast.
- Compact fixed system prompt and a persisted `x-opencode-session` for prompt-cache reuse.
- Reasoning disabled by default (`effort = "none"`).
- `ncm-cli` search JSON is condensed to the fields that matter (top 15 songs; top 5 albums/playlists/artists with dates and counts), so the model does not ingest 30+ verbose records.
- “Latest” requests sort albums by `publishDate` and check `visible` instead of trusting search relevance order.
- At most `12` tool-loop steps per request; tool output over 12,000 characters is truncated.
- For even lower latency, point `model` at a faster variant from your provider (the OpenCode Go example offers `deepseek-v4.1-flash-fast`).

## Debugging history

Every run writes a JSON record to `~/.local/state/ada/history/<timestamp>_<id>.json` (XDG state dir). The file contains the user input, model and endpoint, each model request/response with latency, each `ncm-cli` command with its exact argv and output, the final reply, errors with tracebacks, and the final message transcript. API keys are never written.

Runs are independent: a new invocation does not automatically inherit the previous conversation. To have Ada correct an earlier mistake, mention it and ask it to check history, for example:

```bash
ada "上次切歌的结果不对，查看历史记录后改正"
ada "刚才为什么超过最大步数？查看上一次运行记录"
```

The model then calls `read_history` (recent run summaries, or full details for a specific `run_id`) and uses those commands and outputs in its reply. `read_history` only reads Ada's own history directory, and honors `ADA_NO_HISTORY`.

```bash
ls -lt ~/.local/state/ada/history | head
jq '{status, user_input, reply, events: [.events[] | {type, step, command, duration_ms, error}]}' \
  ~/.local/state/ada/history/$(ls -t ~/.local/state/ada/history | head -1)
```

- Keep the newest 200 runs; older files are pruned automatically.
- Override the directory with `ADA_HISTORY_DIR`.
- Disable history entirely with `ADA_NO_HISTORY=1`.

## Safety boundary

Ada refuses to run these `ncm-cli` commands so the model cannot accidentally publish or spend credits:

- Account and config: `login`, `logout`, `configure`, `upgrade`, `config`, `diag`
- Uploads and AI songwriting: `cloudupload`, `cloud`, `aisong`
- Publishing: `comment post/reply`, `note publish/delete`, `podcast voiceUpload/voicelistCreate/voicelistEdit/voiceUpdate`

Playback control (`play`, `pause`, `resume`, `stop`, `next`, `prev`, `seek`, `volume`, `state`, `queue`) does not get `--userInput`; every other allowed command gets `--userInput "<user's text>"` appended.

## Development

```bash
uv sync
uv run python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
