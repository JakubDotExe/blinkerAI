# blinkerAI

Silent, minimal AI quiz assistant powered by DeepSeek Vision (`deepseek-flash`), available both as a native Wayland/Hyprland overlay and as zero-install ephemeral one-liners for **Windows** and **Linux**.

## Instant Ephemeral Run (Zero Install, No Trace)

Run directly in RAM without cloning or installing anything. Closing the terminal, pressing `Ctrl+C`, or pressing the quit hotkey immediately stops the assistant and removes all temporary runtime state.

### Windows (PowerShell 5.1 / 7+, no dependencies)

```powershell
irm https://raw.githubusercontent.com/JakubDotExe/blinkerAI/main/scripts/run.ps1 | iex
```

### Linux (Hyprland/Wayland auto-detect + generic X11/Tkinter fallback)

```bash
curl -fsSL https://raw.githubusercontent.com/JakubDotExe/blinkerAI/main/scripts/run.sh | bash
```

Both launchers prompt for `DEEPSEEK_API_KEY` with hidden input (held in RAM only, never saved to disk), start immediately armed, and print the active hotkeys in the terminal:
- **Windows / generic Linux (X11):** `Alt+Shift+P` (arm/disarm), `Alt+P` (capture), `Alt+Ctrl+P` (popup/recall), `Alt+Shift+Q` (quit)
- **Hyprland/Wayland:** `Super+Shift+P` (arm/disarm), `Super+P` (capture), `Super+Ctrl+P` (popup/recall), `Super+Shift+Q` (quit) — runtime binds are added via `hyprctl` and removed on exit.

## Features

- **Completely silent**: No notifications, no clipboard overwrites, no files written to disk.
- **Click-through overlay**: Anchored to the bottom-right corner (`Layer.OVERLAY`, empty input region).
- **Minimal visual indicators**:
  - `Super + Shift + P` — Toggle armed/disarmed (brief green dot when armed, red dot when disarmed).
  - `Super + P` (while armed) — Silent screenshot + DeepSeek analysis (pulsing white dot while waiting):
    - **Single-choice**: Tiny answer letter (e.g., `B`) for 10 seconds or until next `Super + P`.
    - **Multiple-choice**: Correct letters stacked vertically.
    - **Written / open answer**: Small white square; press `Super + Ctrl + P` to toggle a compact bottom-right popup with the concise answer (closes on `Super + Ctrl + P` or `Super + Shift + P`).
  - **API / capture error**: Brief orange dot (2 seconds).

## Configuration

Store your DeepSeek API key in `.env` in the repository root (already listed in `.gitignore` so it is never committed):

```env
DEEPSEEK_API_KEY=sk-your-key-here
# Optional overrides:
# BLINKERAI_MODEL=deepseek-flash
# BLINKERAI_BASE_URL=https://api.deepseek.com
```

## Dependencies

- Python 3.11+
- `python3-gobject`, `gtk4`, `gtk4-layer-shell`
- `httpx`
- `dms` (`dms screenshot`) on Hyprland / Wayland
