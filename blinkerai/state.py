"""Pure state machine for blinkerAI."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto


class IndicatorMode(Enum):
    """Visual state of the bottom-right overlay."""

    HIDDEN = auto()
    FLASH_ARMED = auto()
    FLASH_DISARMED = auto()
    LOADING = auto()
    ANSWER_LABELS = auto()
    ANSWER_TEXT = auto()
    ERROR = auto()


@dataclass
class BlinkerState:
    """Tracks armed state, active indicator, written-answer popup, and request generation."""

    armed: bool = False
    mode: IndicatorMode = IndicatorMode.HIDDEN
    answers: list[str] = field(default_factory=list)
    text_answer: str = ""
    popup_open: bool = False
    request_id: int = 0
    last_kind: str = ""
    last_answers: list[str] = field(default_factory=list)
    last_text: str = ""

    def toggle_armed(self) -> IndicatorMode:
        """Toggle armed/disarmed state and reset any active indicator or popup."""
        self.request_id += 1
        self.answers = []
        self.text_answer = ""
        self.popup_open = False
        self.last_kind = ""
        self.last_answers = []
        self.last_text = ""

        if not self.armed:
            self.armed = True
            self.mode = IndicatorMode.FLASH_ARMED
        else:
            self.armed = False
            self.mode = IndicatorMode.FLASH_DISARMED
        return self.mode

    def start_capture(self) -> int | None:
        """Begin a capture request if armed; return request_id or None if disarmed."""
        if not self.armed:
            return None
        self.request_id += 1
        self.answers = []
        self.text_answer = ""
        self.popup_open = False
        self.mode = IndicatorMode.LOADING
        return self.request_id

    def apply_answer(self, req_id: int, kind: str, answers: list[str], text: str) -> bool:
        """Apply an AI response if it matches the latest request and daemon is armed."""
        if not self.armed or req_id != self.request_id:
            return False

        self.popup_open = False
        self.last_kind = kind
        self.last_answers = list(answers)
        self.last_text = text

        if kind == "text":
            self.answers = []
            self.text_answer = text
            self.mode = IndicatorMode.ANSWER_TEXT
        else:
            self.answers = list(answers)
            self.text_answer = text
            self.mode = IndicatorMode.ANSWER_LABELS
        return True

    def apply_error(self, req_id: int) -> bool:
        """Transition to ERROR state if the failed request is still current."""
        if not self.armed or req_id != self.request_id:
            return False
        self.answers = []
        self.text_answer = ""
        self.popup_open = False
        self.mode = IndicatorMode.ERROR
        return True

    def toggle_popup(self) -> bool | None:
        """Recall the last answer (or toggle written-answer popup). Returns new visibility or None."""
        if not self.armed or self.mode == IndicatorMode.LOADING or not self.last_kind:
            return None

        if self.last_text:
            if self.mode == IndicatorMode.HIDDEN:
                self.mode = IndicatorMode.ANSWER_TEXT if self.last_kind == "text" else IndicatorMode.ANSWER_LABELS
                self.answers = list(self.last_answers)
                self.text_answer = self.last_text
                self.popup_open = True
            else:
                self.popup_open = not self.popup_open
            return self.popup_open

        if self.mode == IndicatorMode.ANSWER_LABELS:
            self.mode = IndicatorMode.HIDDEN
            self.answers = []
            return False

        self.mode = IndicatorMode.ANSWER_LABELS
        self.answers = list(self.last_answers)
        self.text_answer = ""
        self.popup_open = False
        return True

    def clear_indicator(self) -> None:
        """Hide indicator after a timeout (keeps popup if open unless disarmed)."""
        if self.popup_open:
            return
        self.mode = IndicatorMode.HIDDEN
        self.answers = []
        self.text_answer = ""
