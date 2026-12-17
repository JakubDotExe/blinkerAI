"""Zero-dependency portable Linux runner for blinkerAI (X11/Wayland fallback)."""

from __future__ import annotations

import base64
import ctypes
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from blinkerai.ai import AIError, query_deepseek
from blinkerai.capture import CaptureError
from blinkerai.config import Config
from blinkerai.state import BlinkerState, IndicatorMode


def capture_screen_portable(timeout: float = 10.0) -> tuple[str, str]:
    """Silently capture the screen into RAM and return (mime_type, base64_data)."""
    # 1. Tools that stream directly to stdout without writing to disk or notifying.
    stdout_candidates: list[tuple[str, list[str], str]] = [
        (
            "dms",
            [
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
            ],
            "image/jpeg",
        ),
        ("grim", ["grim", "-t", "jpeg", "-q", "85", "-"], "image/jpeg"),
        ("maim", ["maim", "-f", "jpg", "-m", "85"], "image/jpeg"),
        ("import", ["import", "-silent", "-window", "root", "-quality", "85", "jpg:-"], "image/jpeg"),
        ("spectacle", ["spectacle", "-b", "-n", "-f", "-o", "/dev/stdout"], "image/png"),
        ("scrot", ["scrot", "-z", "-o", "/dev/stdout"], "image/png"),
    ]

    display = os.environ.get("DISPLAY")
    if display:
        stdout_candidates.append(
            (
                "ffmpeg",
                [
                    "ffmpeg",
                    "-loglevel",
                    "quiet",
                    "-f",
                    "x11grab",
                    "-i",
                    display,
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "-q:v",
                    "5",
                    "-",
                ],
                "image/jpeg",
            )
        )

    errors: list[str] = []
    for binary, cmd, mime in stdout_candidates:
        if not shutil.which(binary):
            continue
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{binary}: {exc}")
            continue
        if proc.returncode == 0 and proc.stdout:
            return mime, base64.b64encode(proc.stdout).decode("ascii")
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        errors.append(f"{binary}({proc.returncode}): {stderr[:120]}")

    # 2. Fallback: RAM-backed temp file in /dev/shm (immediately unlinked).
    shm_dir = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    file_candidates: list[tuple[str, Callable[[str], list[str]], str]] = [
        ("gnome-screenshot", lambda p: ["gnome-screenshot", "-f", p], "image/png"),
        ("xfce4-screenshooter", lambda p: ["xfce4-screenshooter", "-f", "-s", p], "image/png"),
    ]
    for binary, build_cmd, mime in file_candidates:
        if not shutil.which(binary):
            continue
        fd, tmp_path = tempfile.mkstemp(prefix="blinker_", suffix=".png", dir=shm_dir)
        os.close(fd)
        try:
            proc = subprocess.run(build_cmd(tmp_path), capture_output=True, timeout=timeout, check=False)
            data = Path(tmp_path).read_bytes() if Path(tmp_path).is_file() else b""
            if proc.returncode == 0 and data:
                return mime, base64.b64encode(data).decode("ascii")
            stderr = proc.stderr.decode("utf-8", errors="replace").strip()
            errors.append(f"{binary}({proc.returncode}): {stderr[:120]}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{binary}: {exc}")
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    raise CaptureError("No working silent screenshot tool found: " + "; ".join(errors or ["none installed"]))


class _XKeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("keycode", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xkey", _XKeyEvent),
        ("pad", ctypes.c_long * 24),
    ]


class X11HotkeyListener:
    """Global X11 hotkey listener using libX11 via ctypes (zero external packages)."""

    KEY_PRESS = 2
    SHIFT_MASK = 1 << 0
    LOCK_MASK = 1 << 1
    CONTROL_MASK = 1 << 2
    MOD1_MASK = 1 << 3  # Alt
    MOD2_MASK = 1 << 4  # NumLock

    def __init__(self, on_action: Callable[[str], None]) -> None:
        self._on_action = on_action
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.active = False

    def start(self) -> bool:
        if not os.environ.get("DISPLAY"):
            return False
        try:
            x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        except OSError:
            return False

        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_uint
        x11.XGrabKey.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        x11.XPending.argtypes = [ctypes.c_void_p]
        x11.XPending.restype = ctypes.c_int
        x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XEvent)]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return False

        root = x11.XDefaultRootWindow(dpy)
        kc_p = x11.XKeysymToKeycode(dpy, x11.XStringToKeysym(b"p"))
        kc_q = x11.XKeysymToKeycode(dpy, x11.XStringToKeysym(b"q"))
        if not kc_p or not kc_q:
            x11.XCloseDisplay(dpy)
            return False

        bindings: list[tuple[int, int, str]] = [
            (kc_p, self.MOD1_MASK | self.SHIFT_MASK, "toggle"),
            (kc_p, self.MOD1_MASK | self.CONTROL_MASK, "popup"),
            (kc_p, self.MOD1_MASK, "capture"),
            (kc_q, self.MOD1_MASK | self.SHIFT_MASK, "quit"),
        ]

        ignore_combos = (0, self.LOCK_MASK, self.MOD2_MASK, self.LOCK_MASK | self.MOD2_MASK)
        for keycode, mods, _ in bindings:
            for extra in ignore_combos:
                x11.XGrabKey(dpy, keycode, mods | extra, root, 0, 1, 1)

        self.active = True

        def _loop() -> None:
            ev = _XEvent()
            relevant = self.SHIFT_MASK | self.CONTROL_MASK | self.MOD1_MASK
            try:
                while not self._stop.is_set():
                    if x11.XPending(dpy) > 0:
                        x11.XNextEvent(dpy, ctypes.byref(ev))
                        if ev.type == self.KEY_PRESS:
                            kc = ev.xkey.keycode
                            st = ev.xkey.state & relevant
                            for b_kc, b_mods, action in bindings:
                                if kc == b_kc and st == b_mods:
                                    self._on_action(action)
                                    break
                    else:
                        time.sleep(0.03)
            finally:
                x11.XCloseDisplay(dpy)

        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()


class PortableTkOverlay:
    """Minimal borderless bottom-right Tkinter overlay (zero external packages)."""

    def __init__(self, root) -> None:
        import tkinter as tk

        self._tk = tk
        self._root = root
        self._root.withdraw()

        self._ind = tk.Toplevel(root)
        self._ind.overrideredirect(True)
        self._ind.attributes("-topmost", True)
        self._ind.configure(bg="#111116")
        try:
            self._ind.attributes("-alpha", 0.90)
        except tk.TclError:
            pass
        self._ind.withdraw()

        self._ind_frame = tk.Frame(self._ind, bg="#111116", padx=3, pady=3)
        self._ind_frame.pack()

        self._popup = tk.Toplevel(root)
        self._popup.overrideredirect(True)
        self._popup.attributes("-topmost", True)
        self._popup.configure(bg="#101014")
        try:
            self._popup.attributes("-alpha", 0.92)
        except tk.TclError:
            pass
        self._popup.withdraw()

        self._popup_label = tk.Label(
            self._popup,
            text="",
            fg="#eaeaf0",
            bg="#101014",
            font=("Sans", 10),
            justify="left",
            wraplength=340,
            padx=10,
            pady=7,
        )
        self._popup_label.pack()

        self._hide_after_id: str | None = None
        self._pulse_after_id: str | None = None
        self._pulse_high = True
        self._pulse_widget = None

    def _cancel_timers(self) -> None:
        if self._hide_after_id is not None:
            try:
                self._root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = None
        if self._pulse_after_id is not None:
            try:
                self._root.after_cancel(self._pulse_after_id)
            except Exception:
                pass
            self._pulse_after_id = None
        self._pulse_widget = None

    def _place_bottom_right(self, win, margin_right: int, margin_bottom: int) -> None:
        win.update_idletasks()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(0, sw - w - margin_right)
        y = max(0, sh - h - margin_bottom)
        win.geometry(f"+{x}+{y}")

    def hide_all_now(self) -> None:
        self._ind.withdraw()
        self._popup.withdraw()
        self._root.update_idletasks()

    def _start_pulse(self, canvas, oval_id) -> None:
        self._pulse_widget = (canvas, oval_id)
        self._pulse_high = True

        def _tick() -> None:
            if self._pulse_widget is None:
                return
            c, oid = self._pulse_widget
            self._pulse_high = not self._pulse_high
            color = "#ffffff" if self._pulse_high else "#555560"
            try:
                c.itemconfig(oid, fill=color, outline=color)
                self._pulse_after_id = self._root.after(450, _tick)
            except Exception:
                self._pulse_after_id = None

        self._pulse_after_id = self._root.after(450, _tick)

    def render(
        self,
        state: BlinkerState,
        flash_sec: float,
        answer_sec: float,
        error_sec: float,
        on_timeout: Callable[[], None],
    ) -> None:
        tk = self._tk
        self._cancel_timers()
        for child in self._ind_frame.winfo_children():
            child.destroy()

        mode = state.mode
        if mode == IndicatorMode.HIDDEN:
            self._ind.withdraw()
        elif mode in (IndicatorMode.FLASH_ARMED, IndicatorMode.FLASH_DISARMED, IndicatorMode.ERROR):
            color = {
                IndicatorMode.FLASH_ARMED: "#22c55e",
                IndicatorMode.FLASH_DISARMED: "#ef4444",
                IndicatorMode.ERROR: "#f97316",
            }[mode]
            c = tk.Canvas(self._ind_frame, width=10, height=10, bg="#111116", highlightthickness=0)
            c.create_oval(1, 1, 9, 9, fill=color, outline=color)
            c.pack()
            self._ind.deiconify()
            self._place_bottom_right(self._ind, 10, 10)
            timeout = error_sec if mode == IndicatorMode.ERROR else flash_sec
            self._hide_after_id = self._root.after(max(100, int(timeout * 1000)), on_timeout)
        elif mode == IndicatorMode.LOADING:
            c = tk.Canvas(self._ind_frame, width=10, height=10, bg="#111116", highlightthickness=0)
            oid = c.create_oval(1, 1, 9, 9, fill="#ffffff", outline="#ffffff")
            c.pack()
            self._ind.deiconify()
            self._place_bottom_right(self._ind, 10, 10)
            self._start_pulse(c, oid)
        elif mode == IndicatorMode.ANSWER_LABELS:
            for item in state.answers:
                lbl = tk.Label(
                    self._ind_frame,
                    text=item,
                    fg="#e4e4ea",
                    bg="#111116",
                    font=("Monospace", 10, "bold"),
                    anchor="e",
                )
                lbl.pack(anchor="e")
            self._ind.deiconify()
            self._place_bottom_right(self._ind, 10, 10)
            self._hide_after_id = self._root.after(max(100, int(answer_sec * 1000)), on_timeout)
        elif mode == IndicatorMode.ANSWER_TEXT:
            c = tk.Canvas(self._ind_frame, width=10, height=10, bg="#111116", highlightthickness=0)
            c.create_rectangle(1, 1, 9, 9, fill="#e4e4ea", outline="#e4e4ea")
            c.pack()
            self._ind.deiconify()
            self._place_bottom_right(self._ind, 10, 10)
            if not state.popup_open:
                self._hide_after_id = self._root.after(max(100, int(answer_sec * 1000)), on_timeout)

        if state.popup_open and state.text_answer:
            self._popup_label.configure(text=state.text_answer)
            self._popup.deiconify()
            self._place_bottom_right(self._popup, 10, 32)
        else:
            self._popup.withdraw()


class PortableApp:
    """Coordinates hotkeys, silent capture, DeepSeek API, and Tkinter overlay."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.state = BlinkerState()
        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._stop = threading.Event()
        self._hotkeys = X11HotkeyListener(lambda act: self._events.put(("action", act)))

    def _enqueue(self, kind: str, payload: object = None) -> None:
        self._events.put((kind, payload))

    def _run_capture(self, req_id: int) -> None:
        try:
            mime, img_b64 = capture_screen_portable()
            answer = query_deepseek(
                image_b64=img_b64,
                api_key=self.config.api_key,
                model=self.config.model,
                base_url=self.config.base_url,
                mime_type=mime,
            )
        except (CaptureError, AIError):
            self._enqueue("error", req_id)
            return
        self._enqueue("answer", (req_id, answer.kind, answer.answers, answer.text))

    def run(self) -> int:
        try:
            import tkinter as tk
        except ImportError:
            print("blinkerAI: python3-tk is not installed; cannot draw GUI overlay.", file=sys.stderr)
            return 1

        root = tk.Tk()
        overlay = PortableTkOverlay(root)

        def _refresh() -> None:
            overlay.render(
                self.state,
                flash_sec=self.config.flash_timeout_sec,
                answer_sec=self.config.answer_timeout_sec,
                error_sec=self.config.error_timeout_sec,
                on_timeout=lambda: self._enqueue("timeout"),
            )

        def _shutdown(*_args) -> None:
            self._stop.set()
            self._hotkeys.stop()
            try:
                root.quit()
            except Exception:
                pass

        signal.signal(signal.SIGINT, _shutdown)
        signal.signal(signal.SIGTERM, _shutdown)
        signal.signal(signal.SIGHUP, _shutdown)

        hotkeys_ok = self._hotkeys.start()
        if hotkeys_ok:
            print("blinkerAI (portable Linux X11) active:")
            print("  Alt + Shift + P  -> Arm / Disarm")
            print("  Alt + P          -> Silent capture & solve")
            print("  Alt + Ctrl + P   -> Toggle answer popup / recall")
            print("  Alt + Shift + Q  -> Quit & wipe trace")
            print("  (or close terminal / press Ctrl+C)")
        else:
            print("blinkerAI (portable Linux) active — global X11 hotkeys unavailable on this session.")
            print("  Close terminal or press Ctrl+C to quit & wipe trace.")
        sys.stdout.flush()

        if self.config.start_armed:
            self.state.armed = True
            self.state.mode = IndicatorMode.FLASH_ARMED
            _refresh()

        def _poll() -> None:
            if self._stop.is_set():
                root.quit()
                return
            while True:
                try:
                    kind, payload = self._events.get_nowait()
                except queue.Empty:
                    break

                if kind == "action":
                    act = str(payload)
                    if act == "quit":
                        _shutdown()
                        return
                    if act == "toggle":
                        self.state.toggle_armed()
                        _refresh()
                    elif act == "capture":
                        req_id = self.state.start_capture()
                        if req_id is not None:
                            overlay.hide_all_now()
                            _refresh()
                            threading.Thread(target=self._run_capture, args=(req_id,), daemon=True).start()
                    elif act == "popup":
                        if self.state.toggle_popup() is not None:
                            _refresh()
                elif kind == "timeout":
                    self.state.clear_indicator()
                    _refresh()
                elif kind == "error":
                    if self.state.apply_error(int(payload)):  # type: ignore[arg-type]
                        _refresh()
                elif kind == "answer":
                    req_id, ans_kind, answers, text = payload  # type: ignore[misc]
                    if self.state.apply_answer(req_id, ans_kind, answers, text):
                        _refresh()

            root.after(40, _poll)

        root.after(40, _poll)
        try:
            root.mainloop()
        finally:
            self._hotkeys.stop()
            try:
                root.destroy()
            except Exception:
                pass
        return 0


def main() -> int:
    config = Config.load()
    return PortableApp(config).run()


if __name__ == "__main__":
    raise SystemExit(main())
