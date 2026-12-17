"""Configuration loading for blinkerAI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_ENV_PATH = Path.home() / ".config" / "blinkerai" / ".env"
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE pairs from a .env file without mutating os.environ."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def default_socket_path() -> Path:
    """Return the runtime Unix socket path for daemon IPC."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/blinkerai-{os.getuid()}"
    return Path(runtime_dir) / "blinkerai.sock"


@dataclass(frozen=True)
class Config:
    """Runtime configuration for blinkerAI."""

    api_key: str
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    socket_path: Path = default_socket_path()
    answer_timeout_sec: float = 10.0
    flash_timeout_sec: float = 1.5
    error_timeout_sec: float = 2.0
    start_armed: bool = False

    @classmethod
    def load(cls, env_path: Path | None = None) -> Config:
        """Load configuration from repo .env, ~/.config/blinkerai/.env, and process environment."""
        if env_path is not None:
            file_vals = parse_env_file(env_path)
        else:
            file_vals = parse_env_file(DEFAULT_ENV_PATH)
            file_vals.update(parse_env_file(REPO_ENV_PATH))

        def get(name: str, default: str = "") -> str:
            return os.environ.get(name) or file_vals.get(name) or default

        sock_override = get("BLINKERAI_SOCKET")
        start_armed = get("BLINKERAI_START_ARMED").strip().lower() in ("1", "true", "yes", "on")
        return cls(
            api_key=get("DEEPSEEK_API_KEY"),
            model=get("BLINKERAI_MODEL", DEFAULT_MODEL),
            base_url=get("BLINKERAI_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
            socket_path=Path(sock_override) if sock_override else default_socket_path(),
            start_armed=start_armed,
        )
