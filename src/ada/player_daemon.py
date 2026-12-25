"""Persistent local player daemon: owns the queue and drives mpv over IPC."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

from . import __version__, backend, i18n, paths

SOCKET_NAME = "player.sock"
MPV_SOCK = "mpv.sock"
PLAYER_STATE = "player.json"
MPV_LOG = "mpv.log"


class PlayerError(Exception):
    pass


def hms(seconds) -> str:
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Mpv:
    """Minimal mpv JSON IPC client."""

    def __init__(self, sock_path: Path, log_path: Path, on_event):
        self.sock_path = sock_path
        self.log_path = log_path
        self.on_event = on_event
        self.proc: subprocess.Popen | None = None
        self.sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict = {}
        self._req = 0

    def connect(self) -> None:
        if self.sock is not None:
            return
        if self.sock_path.exists():
            try:
                self._attach(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
                return
            except OSError:
                try:
                    self.sock_path.unlink()
                except OSError:
                    pass
        mpv = os.environ.get("ADA_MPV") or shutil.which("mpv") or "mpv"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = self.log_path.open("a", encoding="utf-8")
        try:
            self.proc = subprocess.Popen(
                [
                    mpv,
                    "--idle=yes",
                    "--no-video",
                    "--no-terminal",
                    "--force-window=no",
                    f"--input-ipc-server={self.sock_path}",
                    "--msg-level=all=error",
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise PlayerError(i18n.t("mpv not found; install mpv first")) from exc
        finally:
            log.close()
        for _ in range(100):
            if self.sock_path.exists():
                try:
                    self._attach(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
                    return
                except OSError:
                    pass
            if self.proc.poll() is not None:
                break
            time.sleep(0.1)
        raise PlayerError(i18n.t("mpv failed to start (see ~/.local/state/ada/mpv.log)"))

    def _attach(self, s: socket.socket) -> None:
        s.connect(str(self.sock_path))
        self.sock = s
        threading.Thread(target=self._read_loop, args=(s,), daemon=True).start()

    def _read_loop(self, s: socket.socket) -> None:
        buf = b""
        try:
            while True:
                chunk = s.recv(8192)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        continue
                    self._dispatch(msg)
        except OSError:
            pass
        finally:
            if self.sock is s:
                self.sock = None
            with self._pending_lock:
                for event, _, _ in self._pending.values():
                    event.set()
                self._pending.clear()

    def _dispatch(self, msg: dict) -> None:
        if "event" in msg:
            if msg.get("event") in ("file-loaded", "end-file"):
                try:
                    self.on_event(msg)
                except Exception:
                    pass
            return
        rid = msg.get("request_id")
        if rid is None:
            return
        with self._pending_lock:
            entry = self._pending.pop(rid, None)
        if entry:
            event, box, _ = entry
            box.append(msg)
            event.set()

    def send(self, command: list, timeout: float = 5.0):
        self.connect()
        with self._pending_lock:
            self._req += 1
            rid = self._req
            event = threading.Event()
            box: list = []
            self._pending[rid] = (event, box, time.monotonic())
        payload = (json.dumps({"command": command, "request_id": rid}) + "\n").encode()
        try:
            with self._send_lock:
                assert self.sock is not None
                self.sock.sendall(payload)
        except (OSError, AssertionError) as exc:
            self.sock = None
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise PlayerError(i18n.t("mpv IPC connection lost")) from exc
        if not event.wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            return None
        if not box:
            return None
        msg = box[0]
        err = msg.get("error")
        if err and err != "success":
            raise PlayerError(str(err))
        return msg.get("data")

    def prop(self, name: str):
        try:
            return self.send(["get_property", name], timeout=3.0)
        except PlayerError:
            return None

    def alive(self) -> bool:
        try:
            self.connect()
            return True
        except PlayerError:
            return False


class PlayerDaemon:
    def __init__(self):
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.queue: list[dict] = []
        self.pos = -1
        self.loading = False
        self.load_err: str | None = None
        self.play_err: str | None = None
        self.generation = 0
        self.state_path = paths.state_dir() / PLAYER_STATE
        self.mpv = Mpv(paths.state_dir() / MPV_SOCK, paths.state_dir() / MPV_LOG, self._on_event)
        self._restore()

    # ───────────────────────── persistence ─────────────────────────

    def _save(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(
                json.dumps({"items": self.queue, "pos": self.pos}, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def _restore(self) -> None:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            items = data.get("items")
            if isinstance(items, list):
                self.queue = [item for item in items if isinstance(item, dict) and item.get("id")]
            pos = data.get("pos")
            if isinstance(pos, int) and 0 <= pos < len(self.queue):
                self.pos = pos
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    # ───────────────────────── playback core ─────────────────────────

    def _on_event(self, msg: dict) -> None:
        event = msg.get("event")
        with self.cond:
            if event == "file-loaded":
                self.loading = False
                self.load_err = None
                self.cond.notify_all()
                return
            if event != "end-file":
                return
            reason = msg.get("reason")
            if reason in ("stop", "redirect"):
                return
            was_loading = self.loading
            self.loading = False
            if was_loading and reason in ("error", "unknown"):
                self.load_err = msg.get("file_error") or reason
                self.cond.notify_all()
                return
            if reason == "eof":
                self.cond.notify_all()
                nxt = self.pos + 1
                if 0 <= nxt < len(self.queue):
                    self.generation += 1
                    gen = self.generation
                    threading.Thread(target=self._auto_advance, args=(nxt, gen), daemon=True).start()
            elif reason in ("error", "unknown") and len(self.queue) > 1:
                nxt = self.pos + 1
                if 0 <= nxt < len(self.queue):
                    self.generation += 1
                    gen = self.generation
                    threading.Thread(target=self._auto_advance, args=(nxt, gen), daemon=True).start()

    def _auto_advance(self, index: int, gen: int) -> None:
        try:
            self._play_index(index, wait=False, gen=gen)
        except Exception as exc:
            with self.lock:
                if self.generation == gen:
                    self.play_err = str(exc)
                    self.loading = False
                    self.cond.notify_all()

    def _play_index(self, index: int, wait: bool = True, gen: int | None = None) -> dict:
        with self.lock:
            if gen is None:
                self.generation += 1
                gen = self.generation
            if self.generation != gen:
                raise PlayerError(i18n.t("Playback cancelled"))
            if not self.queue or not (0 <= index < len(self.queue)):
                raise PlayerError(i18n.t("Playback queue is empty"))
            self.pos = index
            row = self.queue[index]
        info = backend.stream_url(row["id"])
        with self.lock:
            if self.generation != gen:
                raise PlayerError(i18n.t("Playback cancelled"))
            self._play_error_clear()
            self.mpv.connect()
            self.loading = True
            self.load_err = None
            row["trial"] = bool(info.get("freeTrialInfo"))
            self._save()
        try:
            self.mpv.send(["loadfile", info["url"], "replace"])
            self.mpv.send(["set_property", "pause", False])
        except PlayerError:
            with self.lock:
                self.loading = False
            raise
        if not wait:
            return self.state()
        with self.cond:
            deadline = time.monotonic() + 12.0
            while self.loading and self.load_err is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.cond.wait(remaining)
            if self.load_err:
                err = self.load_err
                self.load_err = None
                self.loading = False
                raise PlayerError(i18n.t("Failed to load source: {err}", err=err))
            if self.loading:
                self.loading = False
                raise PlayerError(i18n.t("Source load timed out"))
        return self.state()

    def state(self) -> dict:
        with self.lock:
            q, pos = list(self.queue), self.pos
            loading, play_err = self.loading, self.play_err
        st = {
            "status": "stopped",
            "title": None,
            "position": 0,
            "duration": 0,
            "progress": f"{hms(0)} / {hms(0)}",
            "volume": None,
            "currentIndex": pos,
            "queueLength": len(q),
            "error": play_err,
        }
        if not self.mpv.alive() or not q or not (0 <= pos < len(q)):
            return st
        volume = self.mpv.prop("volume")
        if volume is not None:
            st["volume"] = volume
        idle = bool(self.mpv.prop("idle-active"))
        if not idle or loading:
            row = q[pos]
            duration = self.mpv.prop("duration") or (row.get("duration") or 0) / 1000
            position = self.mpv.prop("time-pos") or 0
            paused = bool(self.mpv.prop("pause"))
            st.update(
                {
                    "status": "playing" if (loading or not paused) else "paused",
                    "title": f"{row.get('name')} - {row.get('artist')}",
                    "songName": row.get("name"),
                    "songArtist": row.get("artist"),
                    "songId": row.get("id"),
                    "position": round(position, 2),
                    "duration": round(duration or 0, 2),
                    "progress": f"{hms(position)} / {hms(duration)}",
                    "trial": bool(row.get("trial")),
                }
            )
        return st

    def _play_error_clear(self) -> None:
        self.play_err = None

    def play_song(self, sid) -> dict:
        row = backend.song_by_id(sid)
        if not row.get("playable"):
            raise PlayerError(i18n.t("This song is not playable for this account (no source or copyright)"))
        with self.lock:
            self.generation += 1
            gen = self.generation
            self.queue, self.pos = [row], 0
        state = self._play_index(0, wait=True, gen=gen)
        return {
            "success": True,
            "message": i18n.t("Playing: {name} - {artist}", name=row.get("name"), artist=row.get("artist")),
            "state": state,
        }

    def play_playlist(self, pid) -> dict:
        songs = backend.playlist_songs(pid, limit=1000)
        playable = [s for s in songs if s.get("playable")]
        if not playable:
            raise PlayerError(i18n.t("No playable songs in this playlist for this account"))
        with self.lock:
            self.generation += 1
            gen = self.generation
            self.queue, self.pos = playable, 0
        state = self._play_index(0, wait=True, gen=gen)
        return {
            "success": True,
            "message": i18n.t("Playing playlist ({count} playable)", count=len(playable)),
            "state": state,
        }

    def queue_add(self, sid, nxt: bool = False) -> dict:
        row = backend.song_by_id(sid)
        if not row.get("playable"):
            raise PlayerError(i18n.t("This song is not playable for this account (no source or copyright)"))
        with self.lock:
            if not self.queue or self.pos < 0:
                self.queue, self.pos = [row], 0
                start = True
            else:
                if nxt:
                    self.queue.insert(self.pos + 1, row)
                else:
                    self.queue.append(row)
                start = False
            self._save()
        if start:
            with self.lock:
                self.generation += 1
                gen = self.generation
            state = self._play_index(0, wait=True, gen=gen)
            return {"success": True, "message": i18n.t("Added to queue and started playing"), "state": state}
        return {"success": True, "message": i18n.t("Added to queue")}

    def queue_list(self) -> dict:
        with self.lock:
            items = []
            for idx, row in enumerate(self.queue):
                items.append(
                    {
                        "index": idx + 1,
                        "current": idx == self.pos,
                        "label": f"{row.get('name')} - {row.get('artist')}",
                        "id": row.get("id"),
                        "originalId": row.get("originalId", row.get("id")),
                    }
                )
            return {"success": True, "queue": items, "currentIndex": self.pos, "queueLength": len(items)}

    def queue_clear(self) -> dict:
        with self.lock:
            self.generation += 1
            self.queue, self.pos = [], -1
            self.loading = False
            self.load_err = None
            self.play_err = None
        try:
            if self.mpv.alive():
                self.mpv.send(["stop"])
                self.mpv.send(["set_property", "pause", False])
        except PlayerError:
            pass
        with self.lock:
            self._save()
        return {"success": True, "message": i18n.t("Queue cleared")}

    def pause(self) -> dict:
        if not self.mpv.alive() or self.mpv.prop("idle-active"):
            raise PlayerError(i18n.t("Nothing is playing"))
        self.mpv.send(["set_property", "pause", True])
        return {"success": True, "message": i18n.t("Paused")}

    def resume(self) -> dict:
        with self.lock:
            has_queue = bool(self.queue) and 0 <= self.pos < len(self.queue)
        if not has_queue:
            raise PlayerError(i18n.t("Queue is empty; play a song first"))
        if not self.mpv.alive() or self.mpv.prop("idle-active"):
            with self.lock:
                self.generation += 1
                gen = self.generation
                pos = self.pos
            state = self._play_index(pos, wait=True, gen=gen)
            return {"success": True, "message": i18n.t("Resumed"), "state": state}
        self.mpv.send(["set_property", "pause", False])
        return {"success": True, "message": i18n.t("Resumed")}

    def stop(self) -> dict:
        try:
            if self.mpv.alive():
                self.mpv.send(["stop"])
                self.mpv.send(["set_property", "pause", False])
        except PlayerError:
            pass
        with self.lock:
            self.generation += 1
            self.loading = False
            self.load_err = None
            self.play_err = None
            self._save()
        return {"success": True, "message": i18n.t("Stopped")}

    def next(self) -> dict:
        with self.lock:
            if not self.queue:
                raise PlayerError(i18n.t("Playback queue is empty"))
            self.generation += 1
            gen = self.generation
            nxt = (self.pos + 1) % len(self.queue)
        state = self._play_index(nxt, wait=True, gen=gen)
        return {"success": True, "state": state}

    def prev(self) -> dict:
        with self.lock:
            if not self.queue:
                raise PlayerError(i18n.t("Playback queue is empty"))
        position = self.mpv.prop("time-pos") if self.mpv.alive() else None
        if isinstance(position, (int, float)) and position > 3:
            self.mpv.send(["seek", 0, "absolute"])
            return {"success": True, "state": self.state()}
        with self.lock:
            self.generation += 1
            gen = self.generation
            prv = (self.pos - 1) % len(self.queue)
        state = self._play_index(prv, wait=True, gen=gen)
        return {"success": True, "state": state}

    def seek(self, seconds: float) -> dict:
        if not self.mpv.alive():
            raise PlayerError(i18n.t("Nothing is playing"))
        self.mpv.send(["seek", float(seconds), "absolute"])
        return {"success": True, "message": i18n.t("Jumped to {time}", time=hms(seconds))}

    def volume(self, level: int) -> dict:
        level = max(0, min(100, int(level)))
        self.mpv.connect()
        self.mpv.send(["set_property", "volume", level])
        return {"success": True, "volume": level, "message": i18n.t("Volume set to {level}", level=level)}

    # ───────────────────────── dispatch ─────────────────────────

    def handle(self, req: dict) -> dict:
        cmd = req.get("cmd")
        if cmd == "version":
            return {"version": __version__}
        if cmd == "play_song":
            return self.play_song(req["id"])
        if cmd == "play_playlist":
            return self.play_playlist(req["id"])
        if cmd == "queue_add":
            return self.queue_add(req["id"], bool(req.get("next")))
        if cmd == "queue_list":
            return self.queue_list()
        if cmd == "queue_clear":
            return self.queue_clear()
        if cmd == "state":
            return {"success": True, "state": self.state()}
        if cmd == "pause":
            return self.pause()
        if cmd == "resume":
            return self.resume()
        if cmd == "stop":
            return self.stop()
        if cmd == "next":
            return self.next()
        if cmd == "prev":
            return self.prev()
        if cmd == "seek":
            return self.seek(float(req["seconds"]))
        if cmd == "volume":
            return self.volume(int(req["level"]))
        raise PlayerError(i18n.t("Unknown player command: {cmd}", cmd=cmd))


def socket_path() -> Path:
    return paths.state_dir() / SOCKET_NAME


def main() -> int:
    sock_path = socket_path()
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    if sock_path.exists():
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(str(sock_path))
            probe.close()
            return 0
        except OSError:
            probe.close()
            try:
                sock_path.unlink()
            except OSError:
                pass
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    os.chmod(sock_path, 0o600)
    server.listen(16)
    daemon = PlayerDaemon()

    def serve(conn):
        with conn:
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            if not data.strip():
                return
            try:
                req = json.loads(data.decode("utf-8"))
                result = daemon.handle(req)
                response = {"ok": True, "result": result}
            except Exception as exc:
                response = {"ok": False, "error": str(exc)}
            try:
                conn.sendall((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass

    while True:
        conn, _ = server.accept()
        threading.Thread(target=serve, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    raise SystemExit(main())
