#!/usr/bin/env bash
# Ephemeral zero-install launcher for blinkerAI on Linux.
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/JakubDotExe/blinkerAI/main/scripts/run.sh | bash
set -euo pipefail

REPO_SLUG="${BLINKERAI_REPO:-JakubDotExe/blinkerAI}"
REPO_REF="${BLINKERAI_REF:-main}"

export PYTHONDONTWRITEBYTECODE=1
export BLINKERAI_START_ARMED=1

# Create an ephemeral RAM-backed workspace (/dev/shm) so nothing is written to disk.
if [ -d /dev/shm ] && [ -w /dev/shm ]; then
    WORK_DIR="$(mktemp -d /dev/shm/.blinker-XXXXXX)"
elif [ -n "${XDG_RUNTIME_DIR:-}" ] && [ -w "${XDG_RUNTIME_DIR}" ]; then
    WORK_DIR="$(mktemp -d "${XDG_RUNTIME_DIR}/.blinker-XXXXXX")"
else
    WORK_DIR="$(mktemp -d /tmp/.blinker-XXXXXX)"
fi
chmod 700 "$WORK_DIR"

CHILD_PID=""
HYPR_BINDS_ADDED=0
SOCK_PATH="${WORK_DIR}/blinkerai.sock"
export BLINKERAI_SOCKET="$SOCK_PATH"

cleanup() {
    local code=$?
    trap - EXIT INT TERM HUP
    if [ -n "$CHILD_PID" ] && kill -0 "$CHILD_PID" 2>/dev/null; then
        kill -TERM "$CHILD_PID" 2>/dev/null || true
        for _ in 1 2 3 4 5; do
            kill -0 "$CHILD_PID" 2>/dev/null || break
            sleep 0.1
        done
        kill -KILL "$CHILD_PID" 2>/dev/null || true
    fi
    if [ "$HYPR_BINDS_ADDED" -eq 1 ] && command -v hyprctl >/dev/null 2>&1; then
        hyprctl keyword unbind "SUPER SHIFT, P" >/dev/null 2>&1 || true
        hyprctl keyword unbind "SUPER, P" >/dev/null 2>&1 || true
        hyprctl keyword unbind "SUPER CTRL, P" >/dev/null 2>&1 || true
        hyprctl keyword unbind "SUPER SHIFT, Q" >/dev/null 2>&1 || true
    fi
    rm -rf "$WORK_DIR" 2>/dev/null || true
    exit "$code"
}
trap cleanup EXIT INT TERM HUP

if ! command -v python3 >/dev/null 2>&1; then
    echo "blinkerAI: python3 is required on Linux." >&2
    exit 1
fi

# Prompt for API key silently in memory if not already provided in environment.
if [ -z "${DEEPSEEK_API_KEY:-}" ]; then
    if [ -r /dev/tty ]; then
        printf "DeepSeek API key (hidden, RAM only): " >/dev/tty
        IFS= read -r -s DEEPSEEK_API_KEY </dev/tty
        printf "\n" >/dev/tty
        export DEEPSEEK_API_KEY
    else
        echo "blinkerAI: set DEEPSEEK_API_KEY in environment when running non-interactively." >&2
        exit 1
    fi
fi

if [ -z "${DEEPSEEK_API_KEY:-}" ]; then
    echo "blinkerAI: empty API key, aborting." >&2
    exit 1
fi

# Fetch repository into RAM-backed WORK_DIR (no git clone, no persistent files).
SRC_DIR="${WORK_DIR}/src"
mkdir -p "$SRC_DIR"
if command -v curl >/dev/null 2>&1; then
    curl -fsSL "https://github.com/${REPO_SLUG}/archive/refs/heads/${REPO_REF}.tar.gz" \
        | tar -xz -C "$SRC_DIR" --strip-components=1
elif command -v wget >/dev/null 2>&1; then
    wget -qO- "https://github.com/${REPO_SLUG}/archive/refs/heads/${REPO_REF}.tar.gz" \
        | tar -xz -C "$SRC_DIR" --strip-components=1
else
    echo "blinkerAI: curl or wget is required." >&2
    exit 1
fi

export PYTHONPATH="${SRC_DIR}${PYTHONPATH:+:$PYTHONPATH}"

# Detect whether native Hyprland + GTK4 layer-shell + dms mode is available.
use_hyprland_mode() {
    [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || return 1
    command -v dms >/dev/null 2>&1 || return 1
    python3 -c '
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk, Gtk4LayerShell
' >/dev/null 2>&1
}

if use_hyprland_mode; then
    if [ -f /lib64/libgtk4-layer-shell.so.0 ]; then
        export LD_PRELOAD="/lib64/libgtk4-layer-shell.so.0${LD_PRELOAD:+:$LD_PRELOAD}"
    elif [ -f /usr/lib/libgtk4-layer-shell.so.0 ]; then
        export LD_PRELOAD="/usr/lib/libgtk4-layer-shell.so.0${LD_PRELOAD:+:$LD_PRELOAD}"
    fi

    # Tiny ephemeral wrapper in RAM so Hyprland binds talk to our ephemeral socket.
    CTL_WRAPPER="${WORK_DIR}/ctl"
    cat >"$CTL_WRAPPER" <<EOF
#!/usr/bin/env bash
export PYTHONDONTWRITEBYTECODE=1
export BLINKERAI_SOCKET="${SOCK_PATH}"
export PYTHONPATH="${SRC_DIR}"
exec python3 -m blinkerai.ctl "\$@"
EOF
    chmod 700 "$CTL_WRAPPER"

    if command -v hyprctl >/dev/null 2>&1; then
        hyprctl keyword bind "SUPER SHIFT, P, exec, ${CTL_WRAPPER} toggle" >/dev/null 2>&1 || true
        hyprctl keyword bind "SUPER, P, exec, ${CTL_WRAPPER} capture" >/dev/null 2>&1 || true
        hyprctl keyword bind "SUPER CTRL, P, exec, ${CTL_WRAPPER} popup" >/dev/null 2>&1 || true
        hyprctl keyword bind "SUPER SHIFT, Q, exec, ${CTL_WRAPPER} quit" >/dev/null 2>&1 || true
        HYPR_BINDS_ADDED=1
    fi

    echo "blinkerAI (Hyprland/Wayland ephemeral mode) active:"
    echo "  Super + Shift + P  -> Arm / Disarm"
    echo "  Super + P          -> Silent capture & solve"
    echo "  Super + Ctrl + P   -> Toggle answer popup / recall"
    echo "  Super + Shift + Q  -> Quit & wipe trace"
    echo "  (or close terminal / press Ctrl+C)"

    python3 -m blinkerai.daemon &
    CHILD_PID=$!
    wait "$CHILD_PID" || true
else
    python3 -m blinkerai.portable &
    CHILD_PID=$!
    wait "$CHILD_PID" || true
fi
