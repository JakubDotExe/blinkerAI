"""GTK4 + gtk4-layer-shell click-through overlay for blinkerAI."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell

try:
    import cairo
except ImportError:  # pragma: no cover
    cairo = None

from blinkerai.state import BlinkerState, IndicatorMode

OVERLAY_CSS = """
window.blinker-transparent {
    background-color: transparent;
}
.blinker-dot {
    min-width: 8px;
    min-height: 8px;
    border-radius: 999px;
}
.blinker-dot-armed {
    background-color: rgba(34, 197, 94, 0.92);
}
.blinker-dot-disarmed {
    background-color: rgba(239, 68, 68, 0.92);
}
.blinker-dot-error {
    background-color: rgba(249, 115, 22, 0.92);
}
@keyframes blinker-pulse {
    0%   { opacity: 0.25; }
    50%  { opacity: 0.95; }
    100% { opacity: 0.25; }
}
.blinker-dot-loading {
    background-color: rgba(255, 255, 255, 0.9);
    animation: blinker-pulse 1.1s ease-in-out infinite;
}
.blinker-square {
    min-width: 9px;
    min-height: 9px;
    border-radius: 2px;
    background-color: rgba(255, 255, 255, 0.82);
}
.blinker-answer-label {
    color: rgba(255, 255, 255, 0.80);
    font-size: 12px;
    font-weight: 600;
    font-family: monospace;
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.65);
}
.blinker-popup-card {
    background-color: rgba(16, 16, 20, 0.88);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px;
    padding: 8px 11px;
}
.blinker-popup-text {
    color: rgba(255, 255, 255, 0.92);
    font-size: 12px;
    font-family: sans-serif;
}
"""


def _make_click_through(window: Gtk.Window) -> None:
    """Apply an empty input region so the layer-shell surface never intercepts clicks."""
    if cairo is None:
        return
    surface = window.get_surface()
    if surface is not None:
        surface.set_input_region(cairo.Region())


def _configure_layer_window(
    window: Gtk.Window,
    namespace: str,
    margin_bottom: int,
    margin_right: int,
) -> None:
    """Configure a GTK4 window as a bottom-right Wayland overlay."""
    window.add_css_class("blinker-transparent")
    window.set_decorated(False)
    window.set_resizable(False)
    window.set_focusable(False)
    window.set_can_focus(False)

    Gtk4LayerShell.init_for_window(window)
    Gtk4LayerShell.set_namespace(window, namespace)
    Gtk4LayerShell.set_layer(window, Gtk4LayerShell.Layer.OVERLAY)
    Gtk4LayerShell.set_keyboard_mode(window, Gtk4LayerShell.KeyboardMode.NONE)
    Gtk4LayerShell.set_anchor(window, Gtk4LayerShell.Edge.BOTTOM, True)
    Gtk4LayerShell.set_anchor(window, Gtk4LayerShell.Edge.RIGHT, True)
    Gtk4LayerShell.set_margin(window, Gtk4LayerShell.Edge.BOTTOM, margin_bottom)
    Gtk4LayerShell.set_margin(window, Gtk4LayerShell.Edge.RIGHT, margin_right)

    window.connect("map", lambda w: _make_click_through(w))


class OverlayUI:
    """Manages the bottom-right indicator and optional written-answer popup."""

    def __init__(self, app: Gtk.Application) -> None:
        self._install_css()

        self._indicator_win = Gtk.ApplicationWindow(application=app)
        _configure_layer_window(self._indicator_win, "blinkerai-indicator", margin_bottom=10, margin_right=10)
        self._indicator_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self._indicator_box.set_halign(Gtk.Align.END)
        self._indicator_box.set_valign(Gtk.Align.END)
        self._indicator_win.set_child(self._indicator_box)

        self._popup_win = Gtk.ApplicationWindow(application=app)
        _configure_layer_window(self._popup_win, "blinkerai-popup", margin_bottom=26, margin_right=10)
        self._popup_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._popup_card.add_css_class("blinker-popup-card")
        self._popup_label = Gtk.Label()
        self._popup_label.add_css_class("blinker-popup-text")
        self._popup_label.set_wrap(True)
        self._popup_label.set_max_width_chars(46)
        self._popup_label.set_xalign(0.0)
        self._popup_card.append(self._popup_label)
        self._popup_win.set_child(self._popup_card)

        self._hide_timer_id: int | None = None

    @staticmethod
    def _install_css() -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(OVERLAY_CSS.encode("utf-8"))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _cancel_timer(self) -> None:
        if self._hide_timer_id is not None:
            GLib.source_remove(self._hide_timer_id)
            self._hide_timer_id = None

    def _clear_indicator_children(self) -> None:
        child = self._indicator_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._indicator_box.remove(child)
            child = nxt

    def _schedule_hide(self, seconds: float, on_timeout) -> None:
        self._cancel_timer()
        ms = max(100, int(seconds * 1000))

        def _cb() -> bool:
            self._hide_timer_id = None
            on_timeout()
            return False

        self._hide_timer_id = GLib.timeout_add(ms, _cb)

    def render(self, state: BlinkerState, flash_sec: float, answer_sec: float, error_sec: float, on_timeout) -> None:
        """Render the current BlinkerState onto the Wayland overlay windows."""
        self._cancel_timer()
        self._clear_indicator_children()

        mode = state.mode
        if mode == IndicatorMode.HIDDEN:
            self._indicator_win.set_visible(False)
        elif mode == IndicatorMode.FLASH_ARMED:
            self._add_dot("blinker-dot-armed")
            self._indicator_win.set_visible(True)
            self._schedule_hide(flash_sec, on_timeout)
        elif mode == IndicatorMode.FLASH_DISARMED:
            self._add_dot("blinker-dot-disarmed")
            self._indicator_win.set_visible(True)
            self._schedule_hide(flash_sec, on_timeout)
        elif mode == IndicatorMode.ERROR:
            self._add_dot("blinker-dot-error")
            self._indicator_win.set_visible(True)
            self._schedule_hide(error_sec, on_timeout)
        elif mode == IndicatorMode.LOADING:
            self._add_dot("blinker-dot-loading")
            self._indicator_win.set_visible(True)
        elif mode == IndicatorMode.ANSWER_LABELS:
            for item in state.answers:
                lbl = Gtk.Label(label=item)
                lbl.add_css_class("blinker-answer-label")
                lbl.set_halign(Gtk.Align.END)
                self._indicator_box.append(lbl)
            self._indicator_win.set_visible(True)
            self._schedule_hide(answer_sec, on_timeout)
        elif mode == IndicatorMode.ANSWER_TEXT:
            sq = Gtk.Box()
            sq.add_css_class("blinker-square")
            self._indicator_box.append(sq)
            self._indicator_win.set_visible(True)
            if not state.popup_open:
                self._schedule_hide(answer_sec, on_timeout)

        if state.popup_open and state.text_answer:
            self._popup_label.set_text(state.text_answer)
            self._popup_win.set_visible(True)
        else:
            self._popup_win.set_visible(False)

        self._indicator_win.queue_resize()
        self._popup_win.queue_resize()

    def _add_dot(self, style_class: str) -> None:
        dot = Gtk.Box()
        dot.add_css_class("blinker-dot")
        dot.add_css_class(style_class)
        self._indicator_box.append(dot)
