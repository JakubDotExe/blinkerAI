"""Silent in-memory screenshot capture using dms."""

from __future__ import annotations

import base64
import subprocess


class CaptureError(RuntimeError):
    """Raised when silent screenshot capture fails."""


def capture_screen_base64(timeout: float = 10.0) -> str:
    """Capture the focused monitor silently to memory and return base64 JPEG data."""
    cmd = [
        "dms",
        "screenshot",
        "full",
        "--no-clipboard",
        "--no-file",
        "--no-notify",
        "--stdout",
        "-f",
        "jpg",
        "-q",
        "85",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except OSError as exc:
        raise CaptureError(f"Failed to execute dms screenshot: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CaptureError("Screenshot capture timed out") from exc

    if proc.returncode != 0 or not proc.stdout:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise CaptureError(f"dms screenshot failed (code {proc.returncode}): {stderr}")

    return base64.b64encode(proc.stdout).decode("ascii")
