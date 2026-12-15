"""Lightweight CLI client to send commands to the BlikerAI daemon."""

from __future__ import annotations

import socket
import sys

from blikerai.config import Config


def send_command(command: str, timeout: float = 2.0) -> str:
    """Send a single IPC command to the running BlikerAI daemon."""
    sock_path = Config.load().socket_path
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(sock_path))
        client.sendall(command.encode("utf-8"))
        return client.recv(256).decode("utf-8", errors="replace").strip()


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or args[0] not in ("toggle", "capture", "popup", "status", "quit"):
        print("Usage: bliker-ctl <toggle|capture|popup|status|quit>", file=sys.stderr)
        return 2

    try:
        reply = send_command(args[0])
    except OSError as exc:
        print(f"bliker-daemon is not running: {exc}", file=sys.stderr)
        return 1

    print(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
