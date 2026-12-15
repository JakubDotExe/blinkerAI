"""Lightweight CLI client to send commands to the blinkerAI daemon."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from blinkerai.config import Config


def _ensure_daemon_running(sock_path: Path) -> None:
    """Start blinker-daemon detached if the IPC socket is not reachable."""
    daemon_bin = Path(__file__).resolve().parent.parent / "bin" / "blinker-daemon"
    subprocess.Popen(
        [str(daemon_bin)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=os.environ.copy(),
    )
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(0.2)
                probe.connect(str(sock_path))
                probe.sendall(b"status")
                probe.recv(64)
            return
        except OSError:
            time.sleep(0.05)


def send_command(command: str, timeout: float = 2.0) -> str:
    """Send a single IPC command to the running blinkerAI daemon."""
    sock_path = Config.load().socket_path
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(str(sock_path))
            client.sendall(command.encode("utf-8"))
            return client.recv(256).decode("utf-8", errors="replace").strip()
    except OSError:
        if command == "quit":
            raise
        _ensure_daemon_running(sock_path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(str(sock_path))
            client.sendall(command.encode("utf-8"))
            return client.recv(256).decode("utf-8", errors="replace").strip()


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or args[0] not in ("toggle", "capture", "popup", "status", "quit"):
        print("Usage: blinker-ctl <toggle|capture|popup|status|quit>", file=sys.stderr)
        return 2

    try:
        reply = send_command(args[0])
    except OSError as exc:
        print(f"blinker-daemon is not running: {exc}", file=sys.stderr)
        return 1

    print(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
