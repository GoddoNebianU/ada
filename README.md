# ada

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)

AI agent CLI for NetEase Cloud Music. One natural-language argument; built-in api-enhanced backend and mpv playback.

![Command-line help](screenshots/help-en.png)

## Requirements

- `uv`
- Node.js >= 22
- `mpv`
- An OpenAI-compatible Chat Completions endpoint

## Install

```bash
uv tool install .
# or run from source
uv run ada "skip"
```

## Login

```bash
ada --login    # scan QR code with the NetEase Cloud Music app
ada --logout
```

Cookie: `~/.local/state/ada/music_cookie` (mode 600).

If login times out, set a proxy in `~/.config/ada/config.toml`:

```toml
proxy = "http://127.0.0.1:7890"
```

## Usage

```bash
ada "skip"
ada "play Jay Chou's Sunny Day"
ada "what song is playing right now?"
```

### Direct tool calls

Every AI tool is also callable without the model:

```bash
ada tools
ada music help
ada music state
ada music search song --keyword "Love Story"
ada music play --song --original-id 19292984
ada history --limit 5
ada history --run-id <id>
```

`ada run_music ...` and `ada read_history ...` are aliases. Direct calls print pretty JSON and exit non-zero on failure.

## Configuration

Environment variables override `~/.config/ada/config.toml` (`ADA_CONFIG` changes the path).

| Option | Env | Description |
| --- | --- | --- |
| `api_key` | `ADA_API_KEY` / `OPENCODE_API_KEY` | Required |
| `base_url` | `ADA_BASE_URL` | Required, OpenAI-compatible endpoint |
| `model` | `ADA_MODEL` | Required |
| `effort` | `ADA_EFFORT` | Optional `reasoning_effort`, default `none` |
| `timeout` | `ADA_TIMEOUT` | Optional seconds, default `60` |
| — | `ADA_LANG` | Optional UI/prompt language: `en` (default) or `zh` |

```toml
api_key = "oc_sk_..."
base_url = "https://opencode.ai/inference/go/openai/v1"
model = "deepseek-v4.1-flash"
effort = "none"
timeout = 60
proxy = "http://127.0.0.1:7890"
```

Language: English by default; set `ADA_LANG=zh` (or a `zh_*` locale) for Chinese.

Backend options: `ADA_MUSIC_COOKIE`, `ADA_API_DIR`, `ADA_API_PORT`, `ADA_API_URL`, `ADA_API_PACKAGE`, `ADA_QUALITY` (default `jymaster`), `ADA_MPV`, `ADA_NODE`, `ADA_NPM`.

## Music commands

```text
search song|album|playlist|artist|all --keyword "xxx"
play --song --original-id <id>
play --playlist --original-id <playlist-id>
pause | resume | stop | next | prev | state
seek <seconds> | volume <0-100>
queue | queue add --original-id <id> [--next] | queue clear
song like|dislike|lyric --original-id <id>
playlist created|collected|create|tracks|add|remove
album tracks --albumId <id>
artist songs --artistId <id>
recommend daily|fm
user info|favorite|history
```

Quality defaults to `jymaster`, falling back to `hires`, `lossless`, `exhigh`, `higher`, `standard`.

## History

Runs are saved to `~/.local/state/ada/history/<timestamp>_<id>.json`. API keys and cookies are never written.

```bash
ada history --limit 5
ada "last run failed, check history and retry"
```

Set `ADA_HISTORY_DIR` to move the directory or `ADA_NO_HISTORY=1` to disable it.

## Safety

Ada runs only built-in commands. Blocked: `login`, `logout`, `configure`, `upgrade`, `config`, `diag`, `cloudupload`, `cloud`, `aisong`. Publishing commands are not implemented.

The local backend binds to `127.0.0.1`. api-enhanced is unofficial and uses your own account cookie.

## Development

```bash
uv sync
uv run python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
