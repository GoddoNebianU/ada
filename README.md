# ada

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)

A fast, minimal AI agent CLI that plays NetEase Cloud Music with a single natural-language argument. Tell it what you want in one sentence and Ada handles search, playback, queue, playlists, recommendations, and lyrics.

Ada no longer calls the external `ncm-cli` binary. Its music backend is built in: [NeteaseCloudMusicApiEnhanced/api-enhanced](https://github.com/NeteaseCloudMusicApiEnhanced/api-enhanced) speaks the NetEase app protocol (so the catalog matches what your phone can play, including VIP tracks) and `mpv` handles audio.

## Requirements

- [uv](https://docs.astral.sh/uv/)
- Node.js >= 22 (for the built-in api-enhanced backend)
- `mpv` (for audio playback)
- Any OpenAI-compatible Chat Completions endpoint (the example config shows OpenCode Go with DeepSeek Flash)

The api-enhanced package (`@neteasecloudmusicapienhanced/api`) is installed automatically on first run into `~/.local/share/ada/api-enhanced`.

## Install

```bash
uv tool install .
```

Or run straight from the source tree:

```bash
uv run ada "skip"
```

## Login

```bash
ada --login
```

This shows a QR code (opens `~/.local/state/ada/login_qr.png` when `xdg-open` is available) and prints the login URL. Scan it with the NetEase Cloud Music app; the session cookie is stored at `~/.local/state/ada/music_cookie` with mode `600`.

If the QR endpoint times out, set a proxy once in `~/.config/ada/config.toml`:

```toml
proxy = "http://127.0.0.1:7890"
```

or pass it for one command:

```bash
HTTPS_PROXY=http://127.0.0.1:7890 ada --login
```

Ada restarts the local backend automatically when the proxy setting changes.

Clear the local cookie with `ada --logout`.

## Usage

The CLI takes exactly one argument: what you want to say to the AI.

```bash
ada "skip"
ada "play Jay Chou's Sunny Day"
ada "what song is playing right now?"
ada "add Taylor Swift's Love Story to the queue"
```

### Direct tool calls (no model)

Every tool the AI can call is also directly callable by you, without the model:

```bash
ada tools                         # list AI tools and their CLI forms
ada music help                    # all built-in music commands
ada music state                   # same as the run_music tool
ada music search song --keyword "Love Story Taylor Swift"
ada music play --song --original-id 19292984
ada history --limit 5             # same as the read_history tool
ada history --run-id <id>         # details of one run
```

`ada run_music ...` and `ada read_history ...` are aliases using the tool names verbatim. Direct calls print pretty JSON and exit non-zero on failure.

## Configuration

No API key, model, or base URL is baked in. Configuration comes from environment variables or a TOML file (`~/.config/ada/config.toml`, path overridable via `ADA_CONFIG`). Environment variables take precedence.

| Option | Environment | Description |
| --- | --- | --- |
| `api_key` | `ADA_API_KEY` or `OPENCODE_API_KEY` | Required |
| `base_url` | `ADA_BASE_URL` | Required, OpenAI-compatible endpoint (with `/v1` or the full `/chat/completions`) |
| `model` | `ADA_MODEL` | Required |
| `effort` | `ADA_EFFORT` | Optional `reasoning_effort`; defaults to `none` for lower latency |
| `timeout` | `ADA_TIMEOUT` | Optional per-request timeout in seconds; defaults to `60` |

See [config.example.toml](config.example.toml):

```toml
api_key = "oc_sk_..."
base_url = "https://opencode.ai/inference/go/openai/v1"
model = "deepseek-v4.1-flash"
effort = "none"
timeout = 60
```

### Music backend options

| Variable | Description |
| --- | --- |
| `ADA_MUSIC_COOKIE` | Login cookie string (overrides the cookie file) |
| `ADA_API_DIR` | Where api-enhanced is installed (default `~/.local/share/ada/api-enhanced`) |
| `ADA_API_PORT` | Local api-enhanced port (default `39001`) |
| `ADA_API_URL` | Use an already-running api-enhanced server instead of spawning one |
| `ADA_QUALITY` | Stream quality level (default `jymaster`, highest; falls back to `hires`/`lossless`/`exhigh`/`higher`/`standard` when unavailable) |
| `ADA_PROXY` or `proxy` in config.toml | HTTP proxy for outbound NetEase requests (falls back to `HTTPS_PROXY`/`HTTP_PROXY`) |
| `ADA_MPV` | Path to the `mpv` binary |
| `ADA_NODE` / `ADA_NPM` | Paths to `node` / `npm` |
| `ADA_API_PACKAGE` | Override the npm package spec (default `@neteasecloudmusicapienhanced/api@4.42.0`) |

## How it works

1. Sends your sentence and a compact command guide to the model.
2. The model uses `run_music` to execute built-in music commands (same syntax as `ncm-cli`, but all IDs are plain numeric IDs). A second tool `read_history` lets it inspect earlier ada runs when you ask it to fix or retry something.
3. Ada runs the command in-process against api-enhanced and a persistent local player daemon that drives `mpv` through its JSON IPC socket (queue state is stored in `~/.local/state/ada/player.json`).
4. The model summarizes the result in natural language, including `music.163.com` links with numeric IDs when useful.

Built-in commands:

```text
search song|album|playlist|artist|all --keyword "xxx"
play --song --original-id <id>        play --playlist --original-id <playlist-id>
pause / resume / stop / next / prev / state
seek <seconds> / volume <0-100>
queue / queue add --original-id <id> [--next] / queue clear
song like|dislike|lyric --original-id <id>
playlist created|collected|create|tracks|add|remove
album tracks --albumId <id>
artist songs --artistId <id>
recommend daily|fm
user info|favorite|history
```

Search results mark each song with `visible` (whether the current account can play it); Ada never plays `visible=false` songs.

Choices made for speed:

- Standard library only; no third-party Python runtime dependencies, so startup is fast.
- Compact fixed system prompt and a persisted `x-opencode-session` for prompt-cache reuse.
- Reasoning disabled by default (`effort = "none"`).
- Search JSON is condensed to the fields that matter (songs 15 max; albums/playlists/artists 5 max with dates and counts).
- “Latest” requests sort albums by `publishDate` and check `visible` instead of trusting search relevance order.
- At most `12` tool-loop steps per request; repeated identical commands are blocked after 2 runs; tool output over 12,000 characters is truncated.

## Backend notes

- Audio quality defaults to `jymaster` (超清母带, highest tier available for the account); when a song has no master stream, Ada falls back through `hires`, `lossless`, `exhigh`, `higher`, `standard`.
- api-enhanced uses the reverse-engineered NetEase app protocol and your own account cookie. It is unofficial and may break or be rate-limited when NetEase changes its API; keep using your own account and do not redistribute the cookie.
- The local api-enhanced server binds to `127.0.0.1` only; the cookie is sent in the `Cookie` header, never in the URL.
- First run installs the backend package (about 300 npm packages) and may take ~30 seconds.

## Debugging history

Every run writes a JSON record to `~/.local/state/ada/history/<timestamp>_<id>.json` (XDG state dir). The file contains the user input, model and endpoint, each model request/response with latency, each music command with its arguments and output, the final reply, errors with tracebacks, and the final message transcript. API keys and cookies are never written.

Runs are independent: a new invocation does not automatically inherit the previous conversation. To have Ada correct an earlier mistake, mention it and ask it to check history:

```bash
ada "last result was wrong, check the history and fix it"
ada "why did the previous run fail? read the last run record"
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

Ada only executes commands implemented by its built-in backend; these `ncm-cli`-style commands are rejected so the model cannot accidentally change account/config state, publish, upload, or spend AI credits:

- Account and config: `login`, `logout`, `configure`, `upgrade`, `config`, `diag`
- Uploads and AI songwriting: `cloudupload`, `cloud`, `aisong`
- Social/publishing commands are not implemented in the built-in backend at all.

Playback state lives in a local Unix-socket daemon (`~/.local/state/ada/player.sock`, mode `600`); commands are plain JSON requests and never invoke a shell.

## Development

```bash
uv sync
uv run python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
