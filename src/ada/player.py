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

COMMAND_TIMEOUT = float(os.environ.get("ADA_PLAYER_TIMEOUT", "90"))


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

    sock = None
    last_error = None
    for attempt in range(50):
        try:
            sock = _connect(timeout=2.0)
            break
        except OSError as exc:
            last_error = exc
            if attempt == 0:
                _spawn()
            time.sleep(0.1)
    if sock is None:
        raise PlayerError(f"无法连接播放器守护进程: {last_error}")

    try:
        sock.settimeout(COMMAND_TIMEOUT)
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
    except socket.timeout as exc:
        raise PlayerError(
            f"播放器响应超时（{COMMAND_TIMEOUT:g}s，可能正在获取音源或网络卡住，请稍后用 state 查看）"
        ) from exc
    except OSError as exc:
        raise PlayerError(f"与播放器守护进程通信失败: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PlayerError("播放器守护进程返回了无效数据") from exc
    finally:
        sock.close()


def state() -> dict:
    return request("state")
