# blinkerAI

Silent, minimal Wayland/Hyprland AI quiz assistant powered by DeepSeek Vision (`deepseek-flash`), `dms screenshot`, and a click-through GTK4 `gtk4-layer-shell` overlay.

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
