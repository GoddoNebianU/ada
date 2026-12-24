"""Client for the persistent player daemon."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time

from . import paths
from .player_daemon import SOCKET_NAME, PlayerError


def _connect(timeout: float = 2.0):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect(str(paths.state_dir() / SOCKET_NAME))
    return sock


def _spawn() -> None:
    state = paths.state_dir()
    state.mkdir(parents=True, exist_ok=True)
    log = (state / "player-daemon.log").open("a", encoding="utf-8")
    subprocess.Popen(
        [sys.executable, "-m", "ada.player_daemon"],
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        env=os.environ.copy(),
    )
    log.close()


def request(cmd: str, **params) -> dict:
    payload = (json.dumps({"cmd": cmd, **params}, ensure_ascii=False) + "\n").encode("utf-8")
    last_error = None
    for attempt in range(50):
        try:
            with _connect() as sock:
                sock.sendall(payload)
                data = b""
                while not data.endswith(b"\n"):
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    data += chunk
            if not data.strip():
                raise PlayerError("播放器守护进程无响应")
            resp = json.loads(data.decode("utf-8"))
            if not resp.get("ok"):
                raise PlayerError(resp.get("error") or "播放器命令失败")
            return resp.get("result") or {}
        except (OSError, ConnectionError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == 0:
                _spawn()
            time.sleep(0.1)
    raise PlayerError(f"无法连接播放器守护进程: {last_error}")


def state() -> dict:
    return request("state")
