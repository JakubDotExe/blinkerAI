"""Background daemon for blinkerAI listening on a Unix domain socket."""

from __future__ import annotations

import os
import signal
import socket
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from blinkerai.ai import AIError, query_deepseek
from blinkerai.capture import CaptureError, capture_screen_base64
from blinkerai.config import Config
from blinkerai.overlay import OverlayUI
from blinkerai.state import BlinkerState, IndicatorMode


class BlinkerDaemon:
    """Coordinates Unix socket IPC, screenshot/AI worker threads, and GTK overlay."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.state = BlinkerState()
        self.app = Gtk.Application(
            application_id="dev.jakubdotexe.blinkerAI",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.app.connect("activate", self._on_activate)
        self.ui: OverlayUI | None = None
        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()

    def _on_activate(self, app: Gtk.Application) -> None:
        self.app.hold()
        self.ui = OverlayUI(app)
        self._start_ipc_server()
        if self.config.start_armed:
            self.state.armed = True
            self.state.mode = IndicatorMode.FLASH_ARMED
            self._refresh_ui()

    def _refresh_ui(self) -> None:
        if self.ui is None:
            return
        self.ui.render(
            self.state,
            flash_sec=self.config.flash_timeout_sec,
            answer_sec=self.config.answer_timeout_sec,
            error_sec=self.config.error_timeout_sec,
            on_timeout=self._on_indicator_timeout,
        )

    def _on_indicator_timeout(self) -> None:
        self.state.clear_indicator()
        self._refresh_ui()

    def handle_command(self, cmd: str) -> str:
        """Execute an IPC command on the GTK main thread."""
        action = cmd.strip().lower()
        if action == "toggle":
            self.state.toggle_armed()
            self._refresh_ui()
            return "armed" if self.state.armed else "disarmed"

        if action == "capture":
            req_id = self.state.start_capture()
            if req_id is None:
                return "ignored"
            self._refresh_ui()
            threading.Thread(
                target=self._run_capture_and_query,
                args=(req_id,),
                daemon=True,
            ).start()
            return "capturing"

        if action == "popup":
            res = self.state.toggle_popup()
            if res is None:
                return "ignored"
            self._refresh_ui()
            return "open" if res else "closed"

        if action == "status":
            return f"armed={self.state.armed} mode={self.state.mode.name}"

        if action == "quit":
            self.shutdown()
            return "bye"

        return "unknown"

    def _run_capture_and_query(self, req_id: int) -> None:
        try:
            cfg = Config.load()
            image_b64 = capture_screen_base64()
            answer = query_deepseek(
                image_b64=image_b64,
                api_key=cfg.api_key,
                model=cfg.model,
                base_url=cfg.base_url,
            )
        except (CaptureError, AIError):
            GLib.idle_add(self._on_worker_error, req_id)
            return

        GLib.idle_add(self._on_worker_success, req_id, answer.kind, answer.answers, answer.text)

    def _on_worker_success(self, req_id: int, kind: str, answers: list[str], text: str) -> bool:
        if self.state.apply_answer(req_id, kind, answers, text):
            self._refresh_ui()
        return False

    def _on_worker_error(self, req_id: int) -> bool:
        if self.state.apply_error(req_id):
            self._refresh_ui()
        return False

    def _start_ipc_server(self) -> None:
        sock_path = self.config.socket_path
        sock_path.parent.mkdir(parents=True, exist_ok=True)
        if sock_path.exists():
            sock_path.unlink()

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        os.chmod(sock_path, 0o600)
        srv.listen(8)
        srv.settimeout(0.5)
        self._sock = srv

        threading.Thread(target=self._ipc_loop, daemon=True).start()

    def _ipc_loop(self) -> None:
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break

            with conn:
                data = conn.recv(256).decode("utf-8", errors="replace").strip()
                if not data:
                    continue
                done = threading.Event()
                result_holder: list[str] = ["error"]

                def _dispatch() -> bool:
                    result_holder[0] = self.handle_command(data)
                    done.set()
                    return False

                GLib.idle_add(_dispatch)
                done.wait(timeout=2.0)
                try:
                    conn.sendall((result_holder[0] + "\n").encode("utf-8"))
                except OSError:
                    pass

    def shutdown(self) -> None:
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self.config.socket_path.exists():
            try:
                self.config.socket_path.unlink()
            except OSError:
                pass
        self.app.quit()

    def run(self) -> int:
        signal.signal(signal.SIGTERM, lambda *_: GLib.idle_add(self.shutdown))
        signal.signal(signal.SIGINT, lambda *_: GLib.idle_add(self.shutdown))
        return self.app.run(sys.argv[:1])


def main() -> int:
    config = Config.load()
    daemon = BlinkerDaemon(config)
    return daemon.run()


if __name__ == "__main__":
    raise SystemExit(main())
