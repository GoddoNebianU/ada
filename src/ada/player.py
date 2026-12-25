"""Client for the persistent player daemon."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, i18n, paths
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


def _connect_or_spawn():
    last_error = None
    for attempt in range(50):
        try:
            return _connect(timeout=2.0)
        except OSError as exc:
            last_error = exc
            if attempt == 0:
                _spawn()
            time.sleep(0.1)
    raise PlayerError(i18n.t("Cannot connect to player daemon: {error}", error=last_error))


def _send_recv(sock, payload: bytes, timeout: float) -> dict:
    try:
        sock.settimeout(timeout)
        sock.sendall(payload)
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
        if not data.strip():
            raise PlayerError(i18n.t("Player daemon did not respond"))
        resp = json.loads(data.decode("utf-8"))
        if not isinstance(resp, dict):
            raise PlayerError(i18n.t("Player daemon returned invalid data"))
        return resp
    except socket.timeout as exc:
        raise PlayerError(
            i18n.t(
                "Player response timed out ({timeout}s; fetching source or network may be stuck, check state later)",
                timeout=f"{timeout:g}",
            )
        ) from exc
    except OSError as exc:
        raise PlayerError(i18n.t("Failed to communicate with player daemon: {exc}", exc=exc)) from exc
    except json.JSONDecodeError as exc:
        raise PlayerError(i18n.t("Player daemon returned invalid data")) from exc


def _daemon_pids() -> list[int]:
    """Find running ada.player_daemon processes for this user and state directory."""
    pids: list[int] = []
    proc = Path("/proc")
    if not proc.is_dir():
        return pids
    wanted_state = os.environ.get("XDG_STATE_HOME")
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == os.getpid():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            cmdline = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
            if "ada.player_daemon" not in cmdline:
                continue
            environ = (entry / "environ").read_bytes().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        env_state = None
        for item in environ:
            if item.startswith("XDG_STATE_HOME="):
                env_state = item.split("=", 1)[1]
                break
        if env_state != wanted_state:
            continue
        pids.append(pid)
    return pids


def _kill_daemons() -> None:
    for pid in _daemon_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and _daemon_pids():
        time.sleep(0.05)
    for pid in _daemon_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def request(cmd: str, **params) -> dict:
    payload_obj = {"cmd": cmd, **params}
    payload = (json.dumps(payload_obj, ensure_ascii=False) + "\n").encode("utf-8")
    wanted = (json.dumps({"cmd": "version"}, ensure_ascii=False) + "\n").encode("utf-8")

    for attempt in range(2):
        sock = _connect_or_spawn()
        try:
            version_resp = _send_recv(sock, wanted, timeout=5.0)
        finally:
            sock.close()
        if version_resp.get("ok") and (version_resp.get("result") or {}).get("version") == __version__:
            break
        if attempt == 0:
            _kill_daemons()
            time.sleep(0.2)
            continue
        raise PlayerError(i18n.t("Player daemon version mismatch; cannot restart automatically"))

    sock = _connect_or_spawn()
    try:
        resp = _send_recv(sock, payload, timeout=COMMAND_TIMEOUT)
    finally:
        sock.close()
    if not resp.get("ok"):
        raise PlayerError(resp.get("error") or i18n.t("Player command failed"))
    return resp.get("result") or {}


def state() -> dict:
    return request("state")
