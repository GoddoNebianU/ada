"""Built-in music backend: NeteaseCloudMusicApiEnhanced/api-enhanced + cookie login.

Runs a local api-enhanced server (installed on demand) that speaks the NetEase
app protocol, so VIP / licensed tracks match what the phone app can play.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import i18n, paths

API_PACKAGE = os.environ.get("ADA_API_PACKAGE", "@neteasecloudmusicapienhanced/api@4.42.0")
DEFAULT_PORT = 39001
MIN_NODE_MAJOR = 22
ALLOWED_CODES = (200, 801, 802, 803, 800)


class BackendError(Exception):
    pass


# ───────────────────────── paths / config ─────────────────────────


def api_dir() -> Path:
    override = os.environ.get("ADA_API_DIR")
    return Path(override).expanduser() if override else paths.data_dir() / "api-enhanced"


def api_port() -> int:
    raw = os.environ.get("ADA_API_PORT")
    if raw:
        try:
            return int(raw)
        except ValueError as exc:
            raise BackendError(i18n.t("ADA_API_PORT must be a number: {raw}", raw=repr(raw))) from exc
    return DEFAULT_PORT


def api_base() -> str:
    override = os.environ.get("ADA_API_URL")
    if override:
        return override.rstrip("/")
    return f"http://127.0.0.1:{api_port()}"


def cookie_path() -> Path:
    return paths.state_dir() / "music_cookie"


def cookie() -> str:
    env = os.environ.get("ADA_MUSIC_COOKIE")
    if env and env.strip():
        return env.strip()
    try:
        return cookie_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def save_cookie(value: str) -> None:
    path = cookie_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value.strip() + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def clear_cookie() -> None:
    try:
        cookie_path().unlink()
    except OSError:
        pass


TOP_QUALITY = "jymaster"
FALLBACK_QUALITIES = ("hires", "lossless", "exhigh", "higher", "standard")


def quality() -> str:
    return os.environ.get("ADA_QUALITY") or TOP_QUALITY


def quality_chain() -> tuple[str, ...]:
    current = quality()
    if current == TOP_QUALITY:
        return (current, *FALLBACK_QUALITIES)
    return (current,)


def proxy_url() -> str:
    """Proxy for outbound NetEase requests: ADA_PROXY, standard env, or config.toml."""
    for name in ("ADA_PROXY", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    try:
        from .config import config_path

        path = config_path()
        if path.is_file():
            with path.open("rb") as fh:
                data = tomllib.load(fh)
            value = data.get("proxy")
            if isinstance(value, str) and value.strip():
                return value.strip()
    except (OSError, tomllib.TOMLDecodeError, ValueError):
        pass
    return ""


# ───────────────────────── api-enhanced server ─────────────────────────


def _app_js(directory: Path) -> Path:
    return directory / "node_modules" / "@neteasecloudmusicapienhanced" / "api" / "app.js"


def _node() -> str:
    node = os.environ.get("ADA_NODE") or shutil.which("node")
    if not node:
        raise BackendError(i18n.t("node not found: built-in backend requires Node.js >= 22"))
    try:
        version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
        major = int(version.lstrip("v").split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise BackendError(i18n.t("Failed to detect Node.js version: {exc}", exc=exc)) from exc
    if major < MIN_NODE_MAJOR:
        raise BackendError(
            i18n.t("Built-in backend requires Node.js >= {major} (found {version})", major=MIN_NODE_MAJOR, version=version)
        )
    return node


def _ping() -> bool:
    try:
        with urllib.request.urlopen(f"{api_base()}/inner/version", timeout=1.5) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _install(directory: Path) -> Path:
    app = _app_js(directory)
    if app.exists():
        return app
    npm = os.environ.get("ADA_NPM") or shutil.which("npm")
    if not npm:
        raise BackendError(
            i18n.t("npm not found: first run needs to install the built-in backend (@neteasecloudmusicapienhanced/api)")
        )
    print(
        i18n.t(
            "First run: installing built-in backend {package} into {directory} ...",
            package=API_PACKAGE,
            directory=directory,
        ),
        file=sys.stderr,
        flush=True,
    )
    directory.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [npm, "install", "--prefix", str(directory), "--no-audit", "--no-fund", API_PACKAGE],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if not app.exists():
        detail = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise BackendError(
            i18n.t("Failed to install built-in backend (exit={code}): {detail}", code=proc.returncode, detail=detail)
        )
    return app


def _meta_path() -> Path:
    return paths.state_dir() / "backend.json"


def _read_meta() -> dict:
    try:
        return json.loads(_meta_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_meta(data: dict) -> None:
    try:
        path = _meta_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _find_backend_pid() -> int | None:
    """Best-effort lookup of a backend process listening on our port (Linux /proc)."""
    want_port = str(api_port())
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
            if "@neteasecloudmusicapienhanced/api/app.js" not in cmdline:
                continue
            environ = (entry / "environ").read_bytes().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        if f"PORT={want_port}" in environ:
            return int(entry.name)
    return None


def _stop_pid(pid) -> bool:
    if not _pid_alive(pid):
        return False
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        cmdline = ""
    if "api" not in cmdline:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if _pid_alive(pid):
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    return True


def _stop_stale_server() -> bool:
    """Stop the spawned backend if its proxy setting differs from the current one."""
    want = proxy_url()
    meta = _read_meta()
    if meta:
        if meta.get("proxy", "") == want:
            return False
        pid = meta.get("pid")
    else:
        if not want:
            return False
        pid = _find_backend_pid()
    return _stop_pid(pid)


def ensure_server() -> None:
    if os.environ.get("ADA_API_URL"):
        return
    proxy = proxy_url()
    if _ping():
        if _stop_stale_server():
            time.sleep(0.2)
        else:
            return
    app = _install(api_dir())
    node = _node()
    log_path = paths.state_dir() / "backend.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = log_path.open("a", encoding="utf-8")
    env = {**os.environ, "PORT": str(api_port()), "HOST": "127.0.0.1"}
    if proxy:
        for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            env.setdefault(key, proxy)
        env["NO_PROXY"] = env.get("NO_PROXY", "127.0.0.1,localhost")
        env["no_proxy"] = env.get("no_proxy", "127.0.0.1,localhost")
    proc = subprocess.Popen(
        [node, str(app)],
        cwd=str(app.parent),
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        env=env,
    )
    log.close()
    _write_meta({"pid": proc.pid, "proxy": proxy, "port": api_port(), "dir": str(app)})
    for _ in range(150):
        time.sleep(0.2)
        if _ping():
            return
    tail = ""
    try:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-800:]
    except OSError:
        pass
    raise BackendError(i18n.t("Built-in backend start timed out (log {log}) {tail}", log=log_path, tail=tail))


def api(path: str, **params) -> dict:
    ensure_server()
    params = {k: v for k, v in params.items() if v is not None}
    for k, v in list(params.items()):
        if isinstance(v, bool):
            params[k] = "true" if v else "false"
    proxy = proxy_url()
    if proxy:
        params.setdefault("proxy", proxy)
    params["_t"] = str(time.time_ns())
    query = urllib.parse.urlencode(params, doseq=True)
    url = f"{api_base()}{path}" + (f"?{query}" if query else "")
    headers = {"User-Agent": "ada-music/0.1"}
    ck = cookie()
    if ck:
        headers["Cookie"] = ck
    data = None
    last_error = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
                data = json.load(resp)
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            last_error = i18n.t("Built-in backend {path} -> HTTP {code}: {detail}", path=path, code=exc.code, detail=detail)
            if exc.code in (502, 503, 504) and attempt < 2:
                time.sleep(0.5 * (attempt + 1))
                continue
            raise BackendError(last_error) from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_error = i18n.t("Built-in backend unreachable: {exc}", exc=exc)
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
                continue
            raise BackendError(last_error) from exc
    if data is None:
        raise BackendError(last_error or i18n.t("Built-in backend request failed"))
    code = data.get("code")
    if code == 301:
        raise BackendError(i18n.t("Built-in backend is not logged in; run ada --login first"))
    if code is not None and code not in ALLOWED_CODES:
        message = data.get("message") or data.get("msg") or ""
        raise BackendError(
            i18n.t("Built-in backend {path} -> code={code} {message}", path=path, code=code, message=message).strip()
        )
    if code == 502:
        message = data.get("msg") or data.get("message") or i18n.t("Upstream request timed out")
        raise BackendError(i18n.t("Built-in backend {path} -> upstream failed: {message}", path=path, message=message))
    return data


# ───────────────────────── account / login ─────────────────────────


def account() -> dict:
    d = api("/user/account")
    data = d.get("data") if isinstance(d.get("data"), dict) else {}
    acc = d.get("account") or data.get("account")
    prof = d.get("profile") or data.get("profile") or {}
    if not isinstance(acc, dict) or not acc.get("id"):
        return {"logged_in": False}
    return {
        "logged_in": True,
        "uid": acc.get("id"),
        "nickname": prof.get("nickname"),
        "avatar": prof.get("avatarUrl"),
        "vipType": acc.get("vipType"),
    }


def qr_start() -> dict:
    key = (api("/login/qr/key").get("data") or {}).get("unikey")
    if not key:
        raise BackendError(i18n.t("Failed to get login QR key"))
    data = api("/login/qr/create", key=key, qrimg="true", qrurl="true").get("data") or {}
    url = data.get("qrurl") or ""
    img = data.get("qrimg") or ""
    png_path = None
    if img and "," in img:
        try:
            png_path = paths.state_dir() / "login_qr.png"
            png_path.parent.mkdir(parents=True, exist_ok=True)
            png_path.write_bytes(base64.b64decode(img.split(",", 1)[1]))
            os.chmod(png_path, 0o600)
        except (ValueError, OSError):
            png_path = None
    return {"key": key, "url": url, "png": str(png_path) if png_path else None}


def qr_check(key: str) -> dict:
    d = api("/login/qr/check", key=key)
    code = d.get("code")
    if code == 803:
        if d.get("cookie"):
            save_cookie(d["cookie"])
        return {"status": "ok", "message": d.get("message") or i18n.t("Login succeeded. Cookie saved.")}
    if code == 800:
        return {"status": "expired", "message": i18n.t("QR code expired")}
    if code == 802:
        return {"status": "scanned", "message": i18n.t("Scanned; confirm on your phone")}
    return {"status": "waiting", "message": d.get("message") or i18n.t("Waiting for scan")}


def logout() -> dict:
    clear_cookie()
    return {"success": True, "message": i18n.t("Local login cookie removed")}


# ───────────────────────── catalog helpers ─────────────────────────


def _date(ms):
    if not isinstance(ms, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def default_cover(song: dict) -> str:
    al = song.get("al") or song.get("album") or {}
    return al.get("picUrl") if isinstance(al, dict) else ""


def row(song: dict, privilege: dict | None = None) -> dict:
    ar = song.get("ar") or song.get("artists") or []
    artists = [a.get("name") for a in ar if isinstance(a, dict) and a.get("name")]
    al = song.get("al") or song.get("album") or {}
    album = al.get("name") if isinstance(al, dict) else song.get("albumName")
    sid = song.get("id")
    pl = (privilege or {}).get("plLevel")
    playable = True if privilege is None else pl not in (None, "", "none")
    if privilege is not None and privilege.get("st") not in (None, 0):
        playable = False
    return {
        "id": sid,
        "originalId": sid,
        "name": song.get("name"),
        "artist": ", ".join(artists),
        "artists": artists,
        "album": album,
        "duration": song.get("dt") or song.get("duration") or 0,
        "cover": default_cover(song),
        "playable": bool(playable),
        "br": pl,
        "fee": (privilege or {}).get("fee", song.get("fee")),
        "vip": (privilege or {}).get("fee", song.get("fee")) == 1,
    }


def song_from_row(row_data: dict) -> dict:
    """Convert a stored player row back to a song-like dict."""
    return {
        "id": row_data.get("id"),
        "name": row_data.get("name"),
        "ar": [{"name": name} for name in (row_data.get("artists") or [])],
        "al": {"name": row_data.get("album"), "picUrl": row_data.get("cover")},
        "dt": row_data.get("duration") or 0,
    }


def detail(ids: list) -> tuple[list, list]:
    ids = [str(i) for i in ids if i]
    if not ids:
        return [], []
    d = api("/song/detail", ids=",".join(ids))
    return d.get("songs") or [], d.get("privileges") or []


def rows(songs: list, privileges: list | None = None) -> list:
    if privileges is None:
        if songs:
            _, privileges = detail([s.get("id") for s in songs])
        else:
            privileges = []
    by_id = {p.get("id"): p for p in (privileges or []) if isinstance(p, dict)}
    return [row(s, by_id.get(s.get("id"))) for s in songs if isinstance(s, dict)]


def song_by_id(sid) -> dict:
    songs, privileges = detail([sid])
    if not songs:
        raise BackendError(i18n.t("Song not found: {sid}", sid=sid))
    return row(songs[0], privileges[0] if privileges else None)


def search_raw(keyword: str, kind: int, limit: int = 30) -> dict:
    d = api("/search", keywords=keyword, type=kind, limit=limit)
    return d.get("result") or {}


def playlist_songs(pid, limit: int = 1000) -> list:
    d = api("/playlist/track/all", id=pid, limit=limit, offset=0)
    songs = d.get("songs") or []
    privs = d.get("privileges") or None
    return rows(songs, privs)


def playlist_detail(pid) -> dict:
    return api("/playlist/detail", id=pid).get("playlist") or {}


def album_info(aid) -> dict:
    d = api("/album", id=aid)
    return {"album": d.get("album") or {}, "songs": d.get("songs") or []}


def stream_url(sid) -> dict:
    for level in quality_chain():
        d = api("/song/url/v1", id=sid, level=level)
        items = d.get("data") or []
        item = items[0] if items else {}
        if item.get("url"):
            return item
    raise BackendError(i18n.t("No playable source or permission (login/VIP/region may be required)"))


def lyrics(sid) -> dict:
    d = api("/lyric", id=sid)
    return {
        "songId": sid,
        "lrc": (d.get("lrc") or {}).get("lyric") or "",
        "translated": (d.get("tlyric") or {}).get("lyric") or "",
    }


def like(sid, liked: bool) -> dict:
    api("/like", id=sid, like="true" if liked else "false")
    return {"success": True, "message": i18n.t("Liked") if liked else i18n.t("Unliked")}


def user_playlists(uid) -> list:
    d = api("/user/playlist", uid=uid, limit=100)
    return d.get("playlist") or []


def playlist_row(pl: dict) -> dict:
    pid = pl.get("id")
    creator = pl.get("creator") or {}
    return {
        "id": pid,
        "originalId": pid,
        "name": pl.get("name"),
        "creator": creator.get("nickname") if isinstance(creator, dict) else None,
        "trackCount": pl.get("trackCount"),
        "playCount": pl.get("playCount"),
        "url": f"https://music.163.com/#/playlist?id={pid}",
    }
