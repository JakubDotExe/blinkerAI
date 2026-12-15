"""Unit tests for BlinkerState transitions and popup gating."""

from blinkerai.state import BlinkerState, IndicatorMode


def test_toggle_armed_transitions_and_resets_popup() -> None:
    st = BlinkerState()
    assert not st.armed
    assert st.mode == IndicatorMode.HIDDEN

    mode = st.toggle_armed()
    assert st.armed is True
    assert mode == IndicatorMode.FLASH_ARMED

    req_id = st.start_capture()
    assert req_id is not None
    assert st.apply_answer(req_id, "text", [], "42") is True
    assert st.toggle_popup() is True
    assert st.popup_open is True

    # Disarming closes popup and resets answers
    mode = st.toggle_armed()
    assert st.armed is False
    assert mode == IndicatorMode.FLASH_DISARMED
    assert st.popup_open is False
    assert st.text_answer == ""


def test_capture_and_popup_ignored_when_disarmed() -> None:
    st = BlinkerState()
    assert st.start_capture() is None
    assert st.toggle_popup() is None


def test_recall_last_answers_after_timeout() -> None:
    st = BlinkerState()
    st.toggle_armed()
    req_id = st.start_capture()
    assert req_id is not None

    st.apply_answer(req_id, "multi", ["A", "BCF"], "")
    assert st.mode == IndicatorMode.ANSWER_LABELS

    # Simulate 10s auto-hide
    st.clear_indicator()
    assert st.mode == IndicatorMode.HIDDEN
    assert st.answers == []

    # Super+Ctrl+P recalls the last answers
    assert st.toggle_popup() is True
    assert st.mode == IndicatorMode.ANSWER_LABELS
    assert st.answers == ["A", "BCF"]

    # Pressing again hides them
    assert st.toggle_popup() is False
    assert st.mode == IndicatorMode.HIDDEN


def test_recall_written_popup_after_timeout() -> None:
    st = BlinkerState()
    st.toggle_armed()
    req_id = st.start_capture()
    assert req_id is not None

    st.apply_answer(req_id, "text", [], "O(n log n)")
    st.clear_indicator()
    assert st.mode == IndicatorMode.HIDDEN

    assert st.toggle_popup() is True
    assert st.mode == IndicatorMode.ANSWER_TEXT
    assert st.popup_open is True
    assert st.text_answer == "O(n log n)"


def test_stale_request_is_ignored() -> None:
    st = BlinkerState()
    st.toggle_armed()
    req1 = st.start_capture()
    req2 = st.start_capture()
    assert req1 is not None and req2 is not None and req2 > req1

    assert st.apply_answer(req1, "single", ["A"], "") is False
    assert st.mode == IndicatorMode.LOADING

    assert st.apply_answer(req2, "single", ["D"], "") is True
    assert st.answers == ["D"]
    assert st.mode == IndicatorMode.ANSWER_LABELS


def test_error_state_on_current_request() -> None:
    st = BlinkerState()
    st.toggle_armed()
    req1 = st.start_capture()
    assert req1 is not None
    assert st.apply_error(req1) is True
    assert st.mode == IndicatorMode.ERROR
    assert st.toggle_popup() is None
