"""Built-in music commands on top of api-enhanced + mpv."""

from __future__ import annotations

import json

from . import backend, i18n, player
from .player_daemon import PlayerError

MAX_RECORDS = 15
MAX_OUTPUT = 12000

BLOCKED_TOP = {
    "login",
    "logout",
    "configure",
    "upgrade",
    "config",
    "cloudupload",
    "cloud",
    "diag",
    "aisong",
}

USAGE_EN = """Built-in music commands (all IDs are numeric):
  Login in terminal: ada --login
  search song|album|playlist|artist|all --keyword "xxx"
  play --song --original-id <id> [--encrypted-id <id>]
  play --playlist --original-id <playlist-id> [--encrypted-id <playlist-id>]
  pause | resume | stop | next | prev | state
  seek <seconds> | volume <0-100>
  queue | queue add --original-id <id> [--next] | queue clear
  song like|dislike --original-id <id>
  song lyric --original-id <id>
  playlist created|collected | playlist create --playlistName "xxx"
  playlist tracks --playlistId <id> | playlist add|remove --playlistId <id> --ids 1,2
  album tracks --albumId <id>
  artist songs --artistId <id>
  recommend daily | recommend fm
  user info | user favorite | user history
"""

USAGE_ZH = """内置音乐后端命令（所有 ID 均为数字）：
  登录由用户在终端运行: ada --login
  search song|album|playlist|artist|all --keyword "xxx"
  play --song --original-id <id> [--encrypted-id <id>]
  play --playlist --original-id <歌单id> [--encrypted-id <歌单id>]
  pause | resume | stop | next | prev | state
  seek <秒> | volume <0-100>
  queue | queue add --original-id <id> [--next] | queue clear
  song like|dislike --original-id <id>
  song lyric --original-id <id>
  playlist created|collected | playlist create --playlistName "xxx"
  playlist tracks --playlistId <id> | playlist add|remove --playlistId <id> --ids 1,2
  album tracks --albumId <id>
  artist songs --artistId <id>
  recommend daily | recommend fm
  user info | user favorite | user history
"""


def usage() -> str:
    return i18n.pick(USAGE_EN, USAGE_ZH)


class MusicError(Exception):
    pass


def _strip(args: list[str]) -> list[str]:
    out: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg in ("--userInput", "--output"):
            skip = True
            continue
        out.append(arg)
    return out


def display_command(args: list[str]) -> list[str]:
    return ["ada-music", *_strip(args)]


def _parse(args: list[str]) -> tuple[list[str], dict[str, str]]:
    positional: list[str] = []
    opts: dict[str, str] = {}
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("--"):
            if "=" in arg:
                key, value = arg[2:].split("=", 1)
                opts[key] = value
            elif i + 1 < len(args) and not args[i + 1].startswith("--"):
                opts[arg[2:]] = args[i + 1]
                i += 1
            else:
                opts[arg[2:]] = "true"
        elif arg.startswith("-") and len(arg) == 2:
            opts[arg[1:]] = "true"
        else:
            positional.append(arg)
        i += 1
    return positional, opts


def _int_id(opts: dict[str, str], *keys: str) -> int:
    raw = ""
    for key in keys:
        if opts.get(key):
            raw = opts[key]
            break
    if not raw:
        raise MusicError(i18n.t("Missing ID argument"))
    raw = raw.strip()
    if not raw.isdigit():
        raise MusicError(i18n.t("Built-in backend uses numeric IDs only, got: {raw}", raw=repr(raw)))
    return int(raw)


def _limit(opts: dict[str, str], default: int, maximum: int = 30) -> int:
    raw = opts.get("limit")
    if not raw:
        return default
    try:
        return max(1, min(maximum, int(raw)))
    except ValueError:
        return default


def _date(ms):
    return backend._date(ms)


def _slim_song(row: dict) -> dict:
    item = {
        "originalId": row.get("originalId", row.get("id")),
        "id": row.get("id"),
        "name": row.get("name"),
        "artists": row.get("artists") or [],
        "album": row.get("album"),
        "durationSec": round((row.get("duration") or 0) / 1000),
        "visible": bool(row.get("playable")),
    }
    if row.get("vip"):
        item["vip"] = True
    return item


def _songs_payload(rows: list, total: int | None = None, limit: int = MAX_RECORDS) -> dict:
    return {
        "recordCount": total if total is not None else len(rows),
        "records": [_slim_song(row) for row in rows[:limit]],
    }


def _search(args: list[str]) -> dict:
    positional, opts = _parse(args)
    if not positional:
        raise MusicError(i18n.t("search requires a subcommand: song|album|playlist|artist|all"))
    sub = positional[0]
    keyword = opts.get("keyword") or opts.get("k") or (positional[1] if len(positional) > 1 else "")
    if not keyword:
        raise MusicError(i18n.t('search requires --keyword "keyword"'))
    if sub == "song":
        result = backend.search_raw(keyword, 1, _limit(opts, 30))
        songs = result.get("songs") or []
        rows = backend.rows(songs)
        payload = _songs_payload(rows, result.get("songCount"))
        payload["code"] = 200
        return payload
    if sub == "album":
        result = backend.search_raw(keyword, 10, _limit(opts, 30, 30))
        albums = result.get("albums") or []
        records = []
        for al in albums[:10]:
            if not isinstance(al, dict):
                continue
            artist = al.get("artist") or {}
            artists = [artist.get("name")] if isinstance(artist, dict) and artist.get("name") else []
            records.append(
                {
                    "originalId": al.get("id"),
                    "id": al.get("id"),
                    "name": al.get("name"),
                    "artists": artists,
                    "publishDate": _date(al.get("publishTime")),
                    "company": al.get("company") or None,
                }
            )
        return {"code": 200, "recordCount": result.get("albumCount", len(records)), "records": records}
    if sub == "artist":
        result = backend.search_raw(keyword, 100, _limit(opts, 30))
        artists = []
        for ar in (result.get("artists") or [])[:10]:
            if not isinstance(ar, dict):
                continue
            artists.append(
                {
                    "originalId": ar.get("id"),
                    "id": ar.get("id"),
                    "name": ar.get("name"),
                    "musicSize": ar.get("musicSize"),
                    "albumSize": ar.get("albumSize"),
                }
            )
        return {"code": 200, "recordCount": result.get("artistCount", len(artists)), "records": artists}
    if sub == "playlist":
        result = backend.search_raw(keyword, 1000, _limit(opts, 30))
        playlists = []
        for pl in (result.get("playlists") or [])[:10]:
            if isinstance(pl, dict):
                playlists.append(backend.playlist_row(pl))
        return {"code": 200, "recordCount": result.get("playlistCount", len(playlists)), "records": playlists}
    if sub == "all":
        out = {"code": 200}
        result = backend.search_raw(keyword, 1, 5)
        out["songs"] = [_slim_song(r) for r in backend.rows(result.get("songs") or [])[:5]]
        for key, kind, slimmer in (
            ("albums", 10, "album"),
            ("artists", 100, "artist"),
            ("playlists", 1000, "playlist"),
        ):
            res = backend.search_raw(keyword, kind, 5)
            source = res.get(key) or []
            if slimmer == "album":
                out[key] = [
                    {
                        "originalId": a.get("id"),
                        "id": a.get("id"),
                        "name": a.get("name"),
                        "artists": [(a.get("artist") or {}).get("name")] if isinstance(a.get("artist"), dict) else [],
                        "publishDate": _date(a.get("publishTime")),
                    }
                    for a in source[:5]
                    if isinstance(a, dict)
                ]
            elif slimmer == "artist":
                out[key] = [
                    {"originalId": a.get("id"), "id": a.get("id"), "name": a.get("name"), "musicSize": a.get("musicSize")}
                    for a in source[:5]
                    if isinstance(a, dict)
                ]
            else:
                out[key] = [backend.playlist_row(p) for p in source[:5] if isinstance(p, dict)]
        return out
    raise MusicError(i18n.t("Unsupported search type: {sub}", sub=sub))


def _play(args: list[str]) -> dict:
    _, opts = _parse(args)
    sid = _int_id(opts, "original-id", "encrypted-id", "id")
    if "playlist" in opts or opts.get("playlist") == "true":
        return player.request("play_playlist", id=sid)
    return player.request("play_song", id=sid)


def _queue(args: list[str]) -> dict:
    positional, opts = _parse(args)
    if not positional:
        return player.request("queue_list")
    sub = positional[0]
    if sub == "add":
        sid = _int_id(opts, "original-id", "encrypted-id", "id")
        return player.request("queue_add", id=sid, next=opts.get("next") == "true")
    if sub == "clear":
        return player.request("queue_clear")
    raise MusicError(i18n.t("Unsupported queue subcommand: {sub}", sub=sub))


def _song(args: list[str]) -> dict:
    positional, opts = _parse(args)
    if not positional:
        raise MusicError(i18n.t("song requires a subcommand: like|dislike|lyric"))
    sub = positional[0]
    sid = _int_id(opts, "original-id", "encrypted-id", "id")
    if sub == "like":
        return backend.like(sid, True)
    if sub == "dislike":
        return backend.like(sid, False)
    if sub == "lyric":
        return {"code": 200, "data": backend.lyrics(sid)}
    raise MusicError(i18n.t("Unsupported song subcommand: {sub}", sub=sub))


def _playlist(args: list[str]) -> dict:
    positional, opts = _parse(args)
    if not positional:
        raise MusicError(i18n.t("playlist requires a subcommand: created|collected|create|tracks|add|remove"))
    sub = positional[0]
    if sub in ("created", "collected"):
        acc = backend.account()
        if not acc.get("logged_in"):
            raise MusicError(i18n.t("Built-in backend is not logged in; run ada --login first"))
        uid = acc["uid"]
        playlists = backend.user_playlists(uid)
        created = [(p.get("creator") or {}).get("userId") == uid for p in playlists]
        selected = [p for p, is_mine in zip(playlists, created) if is_mine == (sub == "created")]
        return {"code": 200, "recordCount": len(selected), "records": [backend.playlist_row(p) for p in selected[:20]]}
    if sub == "create":
        name = opts.get("playlistName") or opts.get("name") or (positional[1] if len(positional) > 1 else "")
        if not name:
            raise MusicError(i18n.t('playlist create requires --playlistName "name"'))
        d = backend.api("/playlist/create", name=name, privacy=0)
        pl = d.get("playlist") or d
        pid = pl.get("id") if isinstance(pl, dict) else d.get("id")
        return {"success": True, "id": pid, "message": i18n.t('Created playlist "{name}"', name=name)}
    if sub == "tracks":
        pid = _int_id(opts, "playlistId", "id", "original-id")
        info = backend.playlist_detail(pid)
        rows = backend.playlist_songs(pid, limit=_limit(opts, 100, 1000))
        payload = _songs_payload(rows, limit=MAX_RECORDS)
        payload["playlist"] = backend.playlist_row(info)
        payload["code"] = 200
        return payload
    if sub in ("add", "remove"):
        pid = _int_id(opts, "playlistId", "id", "original-id")
        ids = opts.get("ids") or opts.get("songIds") or opts.get("original-id") or (positional[1] if len(positional) > 1 else "")
        if not ids:
            raise MusicError(i18n.t("playlist add/remove requires --ids 1,2,3"))
        clean = [x.strip() for x in ids.split(",") if x.strip().isdigit()]
        if not clean:
            raise MusicError(i18n.t("--ids must be comma-separated numeric IDs"))
        d = backend.api("/playlist/tracks", op="add" if sub == "add" else "del", pid=pid, tracks=",".join(clean))
        body = d.get("body") if isinstance(d.get("body"), dict) else d
        if body.get("status") is False or (body.get("code") not in (200, None) and body.get("status") is None):
            raise MusicError(str(body.get("message") or body.get("body") or i18n.t("Playlist operation failed")))
        key = "Added {count} song(s)" if sub == "add" else "Removed {count} song(s)"
        return {"success": True, "message": i18n.t(key, count=len(clean))}
    raise MusicError(i18n.t("Unsupported playlist subcommand: {sub}", sub=sub))


def _recommend(args: list[str]) -> dict:
    positional, opts = _parse(args)
    sub = positional[0] if positional else "daily"
    if sub == "daily":
        d = backend.api("/recommend/songs", limit=_limit(opts, 30))
        data = d.get("data") or {}
        songs = data.get("dailySongs") or d.get("recommend") or []
        return {"code": 200, "records": [_slim_song(r) for r in backend.rows(songs)[:MAX_RECORDS]]}
    if sub == "fm":
        songs = backend.api("/personal_fm", limit=_limit(opts, 10)).get("data") or []
        return {"code": 200, "records": [_slim_song(r) for r in backend.rows(songs, [])[:MAX_RECORDS]]}
    raise MusicError(i18n.t("Unsupported recommend subcommand: {sub}", sub=sub))


def _user(args: list[str]) -> dict:
    positional, opts = _parse(args)
    sub = positional[0] if positional else "info"
    if sub == "info":
        acc = backend.account()
        if not acc.get("logged_in"):
            return {"success": True, "logged_in": False, "message": i18n.t("Not logged in; run ada --login")}
        return {"success": True, "logged_in": True, **acc}
    acc = backend.account()
    if not acc.get("logged_in"):
        raise MusicError(i18n.t("Built-in backend is not logged in; run ada --login first"))
    uid = acc["uid"]
    playlists = backend.user_playlists(uid)
    if sub == "favorite":
        liked = next((p for p in playlists if p.get("specialType") == 5), playlists[0] if playlists else None)
        if not liked:
            raise MusicError(i18n.t("No liked playlist found"))
        rows = backend.playlist_songs(liked.get("id"), limit=_limit(opts, 100, 1000))
        payload = _songs_payload(rows, limit=MAX_RECORDS)
        payload["playlist"] = backend.playlist_row(liked)
        payload["code"] = 200
        return payload
    if sub == "history":
        d = backend.api("/record/recent/song", limit=_limit(opts, 30))
        items = (d.get("data") or {}).get("list") or []
        songs = [x.get("data") or {} for x in items if isinstance(x, dict) and isinstance(x.get("data"), dict)]
        return {"code": 200, "records": [_slim_song(r) for r in backend.rows(songs)[:MAX_RECORDS]]}
    raise MusicError(i18n.t("Unsupported user subcommand: {sub}", sub=sub))


def _album(args: list[str]) -> dict:
    positional, opts = _parse(args)
    sub = positional[0] if positional else "tracks"
    if sub != "tracks":
        raise MusicError(i18n.t("Unsupported album subcommand: {sub}", sub=sub))
    aid = _int_id(opts, "albumId", "id", "original-id")
    info = backend.album_info(aid)
    album = info.get("album") or {}
    songs = info.get("songs") or []
    rows = backend.rows(songs)
    payload = _songs_payload(rows, limit=MAX_RECORDS)
    payload["album"] = {
        "id": album.get("id"),
        "originalId": album.get("id"),
        "name": album.get("name"),
        "artists": [a.get("name") for a in (album.get("artists") or []) if isinstance(a, dict)],
        "publishDate": _date(album.get("publishTime")),
    }
    payload["code"] = 200
    return payload


def _artist(args: list[str]) -> dict:
    positional, opts = _parse(args)
    sub = positional[0] if positional else "songs"
    if sub not in ("songs", "top"):
        raise MusicError(i18n.t("Unsupported artist subcommand: {sub}", sub=sub))
    aid = _int_id(opts, "artistId", "id", "original-id")
    d = backend.api("/artists", id=aid)
    songs = d.get("hotSongs") or []
    rows = backend.rows(songs)
    return {"code": 200, "records": [_slim_song(r) for r in rows[:MAX_RECORDS]]}


def _format(code: int, payload, max_output: int | None = MAX_OUTPUT) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if max_output and len(text) > max_output:
        text = text[:max_output] + i18n.t(
            "… (output too long; {count} characters truncated)", count=len(text) - max_output
        )
    return f"exit={code}\n{text}"


def run_command(args: list[str], user_text: str = "", timeout: float = 60.0, max_output: int | None = MAX_OUTPUT) -> str:
    del user_text, timeout
    try:
        cmd = _strip(args)
        if not cmd:
            raise MusicError(i18n.t("Command is empty"))
        if cmd[0] == "help" or any(arg in ("-h", "--help") for arg in cmd):
            return _format(0, {"usage": usage()}, max_output)
        top = cmd[0]
        if top.startswith("-"):
            raise MusicError(i18n.t("Invalid command: {top}", top=repr(top)))
        if top in BLOCKED_TOP:
            raise MusicError(i18n.t("ada does not allow {top} for safety", top=top))
        rest = cmd[1:]
        handlers = {
            "search": _search,
            "play": _play,
            "queue": _queue,
            "song": _song,
            "playlist": _playlist,
            "recommend": _recommend,
            "user": _user,
            "album": _album,
            "artist": _artist,
        }
        if top == "state":
            return _format(0, player.request("state"), max_output)
        if top in ("pause", "resume", "stop", "next", "prev"):
            return _format(0, player.request(top), max_output)
        if top == "seek":
            positional, opts = _parse(rest)
            raw = opts.get("seconds") or (positional[0] if positional else "")
            try:
                seconds = float(raw)
            except ValueError as exc:
                raise MusicError(i18n.t("seek requires seconds")) from exc
            return _format(0, player.request("seek", seconds=seconds), max_output)
        if top == "volume":
            positional, opts = _parse(rest)
            raw = opts.get("level") or (positional[0] if positional else "")
            try:
                level = int(raw)
            except ValueError as exc:
                raise MusicError(i18n.t("volume requires an integer 0-100")) from exc
            return _format(0, player.request("volume", level=level), max_output)
        handler = handlers.get(top)
        if not handler:
            raise MusicError(i18n.t("Unsupported built-in command: {top}", top=top))
        return _format(0, handler(rest), max_output)
    except (MusicError, backend.BackendError, PlayerError) as exc:
        return _format(1, {"success": False, "message": str(exc)}, max_output)
