"""Tiny i18n layer. English is the default; Chinese via ADA_LANG=zh or a zh locale."""

from __future__ import annotations

import os


def lang() -> str:
    raw = os.environ.get("ADA_LANG")
    if not raw:
        raw = (
            os.environ.get("LC_ALL")
            or os.environ.get("LC_MESSAGES")
            or os.environ.get("LANG")
            or ""
        )
    code = raw.strip().lower().replace("-", "_").split(".")[0]
    return "zh" if code == "zh" or code.startswith("zh_") else "en"


def pick(en: str, zh: str) -> str:
    return zh if lang() == "zh" else en


_ZH = {
    # cli
    "ada music requires at least one word": "ada music 需要至少一个参数",
    "Login failed: {exc}": "登录失败: {exc}",
    "If the QR endpoint times out, set a proxy and retry, e.g. HTTPS_PROXY=http://127.0.0.1:7890 ada --login": "如果二维码接口超时，可设置代理后重试，例如 HTTPS_PROXY=http://127.0.0.1:7890 ada --login",
    "Scan the QR code with the NetEase Cloud Music app:": "请用网易云音乐 App 扫码登录：",
    "QR image: {path}": "二维码图片: {path}",
    "Login URL: {url}": "登录链接: {url}",
    "Failed to check login status: {exc}": "查询登录状态失败: {exc}",
    "Login succeeded. Cookie saved.": "登录成功，cookie 已保存。",
    "QR code expired. Run ada --login again.": "二维码已过期，请重新运行 ada --login。",
    "Timed out waiting for scan.": "等待扫码超时。",
    "Local login cookie cleared.": "已清除本地登录 cookie。",
    "Usage: ada music <command...> (see ada music help)": "用法: ada music <命令...>（ada music help 查看全部命令）",
    "--limit expects an integer": "--limit 需要一个整数",
    "--run-id expects a value": "--run-id 需要一个值",
    "Unknown option: {arg}": "未知参数: {arg}",
    "--limit must be an integer": "--limit 必须是整数",
    "Error: {exc}": "错误: {exc}",
    "Usage: ada history [--limit N] [--run-id ID]": "用法: ada history [--limit N] [--run-id ID]",
    "AI tools (all callable directly without the model):": "AI 可调用的工具（均可不经过模型直接调用）：",
    "Tip: run ada music help for all music commands.": "提示: ada music help 查看所有音乐命令。",
    "Config error: {exc}": "配置错误: {exc}",
    "Config file: {path}": "当前配置文件: {path}",
    # music
    "Missing ID argument": "缺少 ID 参数",
    "Built-in backend uses numeric IDs only, got: {raw}": "内置后端只使用数字 ID，收到: {raw}",
    "search requires a subcommand: song|album|playlist|artist|all": "search 需要子命令: song|album|playlist|artist|all",
    'search requires --keyword "keyword"': 'search 需要 --keyword "关键词"',
    "Unsupported search type: {sub}": "不支持的搜索类型: {sub}",
    "Unsupported queue subcommand: {sub}": "不支持的 queue 子命令: {sub}",
    "song requires a subcommand: like|dislike|lyric": "song 需要子命令: like|dislike|lyric",
    "Unsupported song subcommand: {sub}": "不支持的 song 子命令: {sub}",
    "playlist requires a subcommand: created|collected|create|tracks|add|remove": "playlist 需要子命令: created|collected|create|tracks|add|remove",
    "Built-in backend is not logged in; run ada --login first": "内置音乐后端未登录，请先运行 ada --login",
    'playlist create requires --playlistName "name"': 'playlist create 需要 --playlistName "歌单名"',
    'Created playlist "{name}"': '已创建歌单「{name}」',
    "playlist add/remove requires --ids 1,2,3": "playlist add/remove 需要 --ids 1,2,3",
    "--ids must be comma-separated numeric IDs": "--ids 必须是逗号分隔的数字 ID",
    "Playlist operation failed": "歌单操作失败",
    "Added {count} song(s)": "已加入 {count} 首歌曲",
    "Removed {count} song(s)": "已移除 {count} 首歌曲",
    "Unsupported playlist subcommand: {sub}": "不支持的 playlist 子命令: {sub}",
    "Unsupported recommend subcommand: {sub}": "不支持的 recommend 子命令: {sub}",
    "Not logged in; run ada --login": "未登录，请运行 ada --login",
    "No liked playlist found": "没有找到红心歌单",
    "Unsupported user subcommand: {sub}": "不支持的 user 子命令: {sub}",
    "Unsupported album subcommand: {sub}": "不支持的 album 子命令: {sub}",
    "Unsupported artist subcommand: {sub}": "不支持的 artist 子命令: {sub}",
    "… ({count} characters truncated)": "…（已截断 {count} 字符）",
    "… (output too long; {count} characters truncated)": "…（输出过长，已截断 {count} 字符）",
    "Command is empty": "命令为空",
    "Invalid command: {top}": "非法命令: {top}",
    "ada does not allow {top} for safety": "出于安全考虑，ada 不允许执行 {top}",
    "seek requires seconds": "seek 需要秒数",
    "volume requires an integer 0-100": "volume 需要 0-100 的整数",
    "Unsupported built-in command: {top}": "内置后端不支持命令: {top}",
    # backend
    "ADA_API_PORT must be a number: {raw}": "ADA_API_PORT 必须是数字: {raw}",
    "node not found: built-in backend requires Node.js >= 22": "未找到 node：内置音乐后端需要 Node.js >= 22",
    "Failed to detect Node.js version: {exc}": "无法检测 Node.js 版本: {exc}",
    "Built-in backend requires Node.js >= {major} (found {version})": "内置音乐后端需要 Node.js >= {major}（当前 {version}）",
    "npm not found: first run needs to install the built-in backend (@neteasecloudmusicapienhanced/api)": "未找到 npm：首次运行需要安装内置音乐后端（@neteasecloudmusicapienhanced/api）",
    "First run: installing built-in backend {package} into {directory} ...": "首次运行：正在安装内置音乐后端 {package} 到 {directory} ...",
    "Failed to install built-in backend (exit={code}): {detail}": "内置音乐后端安装失败（exit={code}）: {detail}",
    "Built-in backend start timed out (log {log}) {tail}": "内置音乐后端启动超时（日志 {log}）{tail}",
    "Built-in backend {path} -> HTTP {code}: {detail}": "内置音乐后端 {path} → HTTP {code}: {detail}",
    "Built-in backend unreachable: {exc}": "内置音乐后端不可达: {exc}",
    "Built-in backend request failed": "内置音乐后端请求失败",
    "Upstream request timed out": "上游请求超时",
    "Built-in backend {path} -> upstream failed: {message}": "内置音乐后端 {path} → 上游请求失败: {message}",
    "Built-in backend {path} -> code={code} {message}": "内置音乐后端 {path} → code={code} {message}",
    "Failed to get login QR key": "无法获取登录二维码 key",
    "QR code expired": "二维码已过期",
    "Scanned; confirm on your phone": "已扫码，请在手机上确认",
    "Waiting for scan": "等待扫码",
    "Local login cookie removed": "已删除本地登录 cookie",
    "Song not found: {sid}": "歌曲不存在: {sid}",
    "No playable source or permission (login/VIP/region may be required)": "这首歌曲暂无音源或暂无播放权限（可能需要登录、会员，或开放平台无授权）",
    "Liked": "已红心",
    "Unliked": "已取消红心",
    # player client
    "Cannot connect to player daemon: {error}": "无法连接播放器守护进程: {error}",
    "Player daemon did not respond": "播放器守护进程无响应",
    "Player daemon returned invalid data": "播放器守护进程返回了无效数据",
    "Player response timed out ({timeout}s; fetching source or network may be stuck, check state later)": "播放器响应超时（{timeout}s，可能正在获取音源或网络卡住，请稍后用 state 查看）",
    "Failed to communicate with player daemon: {exc}": "与播放器守护进程通信失败: {exc}",
    "Player daemon version mismatch; cannot restart automatically": "播放器守护进程版本不匹配，无法自动重启",
    "Player command failed": "播放器命令失败",
    # player daemon
    "mpv not found; install mpv first": "未找到 mpv，请先安装 mpv",
    "mpv failed to start (see ~/.local/state/ada/mpv.log)": "mpv 启动失败（可查看 ~/.local/state/ada/mpv.log）",
    "mpv IPC connection lost": "mpv IPC 连接断开",
    "Playback cancelled": "播放已取消",
    "Playback queue is empty": "播放队列为空",
    "Failed to load source: {err}": "音源加载失败: {err}",
    "Source load timed out": "音源加载超时",
    "This song is not playable for this account (no source or copyright)": "这首歌当前账号不可播放（无音源或无版权）",
    "Playing: {name} - {artist}": "正在播放：{name} - {artist}",
    "No playable songs in this playlist for this account": "这个歌单里没有当前账号可播放的歌曲",
    "Playing playlist ({count} playable)": "正在播放歌单（{count} 首可播放）",
    "Added to queue and started playing": "已加入队列并开始播放",
    "Added to queue": "已加入播放队列",
    "Queue cleared": "已清空播放队列",
    "Nothing is playing": "当前没有在播放",
    "Queue is empty; play a song first": "播放队列为空，请先播放歌曲",
    "Resumed": "已恢复播放",
    "Stopped": "已停止播放",
    "Paused": "已暂停播放",
    "Jumped to {time}": "已跳转到 {time}",
    "Volume set to {level}": "音量已设置为 {level}",
    "Unknown player command: {cmd}": "未知播放器命令: {cmd}",
    # history
    "… (history output too long; {count} characters truncated)": "…（历史输出过长，已截断 {count} 字符）",
    "History is disabled via ADA_NO_HISTORY": "历史记录已通过 ADA_NO_HISTORY 关闭",
    "Invalid run_id": "非法 run_id",
    "Run not found: {run_id}": "未找到运行记录 {run_id}",
    "Cannot read run record: {exc}": "无法读取运行记录: {exc}",
    # config
    "Cannot read config file {path}: {exc}": "无法读取配置文件 {path}: {exc}",
    "api_key (ADA_API_KEY or OPENCODE_API_KEY)": "api_key (ADA_API_KEY 或 OPENCODE_API_KEY)",
    "base_url (ADA_BASE_URL)": "base_url (ADA_BASE_URL)",
    "model (ADA_MODEL)": "model (ADA_MODEL)",
    "Missing config: {missing}\nSet env vars or write {path} (see config.example.toml).": "缺少配置: {missing}\n请设置环境变量或写入 {path}（参考 config.example.toml）。",
    "timeout must be a number: {raw}": "timeout 必须是数字: {raw}",
    # agent
    "API request failed (HTTP {code}): {detail}": "API 请求失败（HTTP {code}）: {detail}",
    "Cannot connect to model endpoint: {reason}": "无法连接模型接口: {reason}",
    "Model endpoint timed out ({timeout}s)": "模型接口超时（{timeout}s）",
    "Model returned non-JSON content: {raw}": "模型返回了非 JSON 内容: {raw}",
    "API returned error: {message}": "API 返回错误: {message}",
    "Model returned no choices": "模型没有返回 choices",
    "(model returned no content)": "（模型没有返回内容）",
    "Tool arguments must be a JSON object": "工具参数必须是 JSON 对象",
    "Tool arguments must be {\"args\": [...]}": "工具参数必须是 {\"args\": [...]}",
    "Same command repeated too many times; stop retrying and answer the user": "同一命令已重复执行多次，请停止重试，换一种做法或直接回复用户",
    "limit must be an integer": "limit 必须是整数",
    "run_id must be a string": "run_id 必须是字符串",
    "Unknown tool: {name}": "未知工具: {name}",
    "Exceeded maximum steps ({steps}); task incomplete": "超过最大步数（{steps}），任务未完成",
}


def t(text: str, /, **kwargs) -> str:
    out = _ZH.get(text, text) if lang() == "zh" else text
    return out.format(**kwargs) if kwargs else out
