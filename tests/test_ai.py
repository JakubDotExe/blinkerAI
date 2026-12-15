"""Unit tests for AI response parsing and .env configuration loading."""

from pathlib import Path

import pytest

from blinkerai.ai import AIError, parse_ai_response
from blinkerai.config import Config, parse_env_file


def test_parse_single_choice() -> None:
    ans = parse_ai_response('{"type": "single", "answers": ["B"], "text": ""}')
    assert ans.kind == "single"
    assert ans.answers == ["B"]
    assert ans.text == ""


def test_parse_multi_choice_with_markdown_fences() -> None:
    raw = '```json\n{"type": "multi", "answers": ["A", "C"], "text": ""}\n```'
    ans = parse_ai_response(raw)
    assert ans.kind == "multi"
    assert ans.answers == ["A", "C"]


def test_parse_multiple_questions_batch() -> None:
    raw = '{"type": "multi", "answers": ["A", "BCF", "B"], "text": ""}'
    ans = parse_ai_response(raw)
    assert ans.kind == "multi"
    assert ans.answers == ["A", "BCF", "B"]


def test_parse_text_answer() -> None:
    ans = parse_ai_response('{"type": "text", "answers": [], "text": "O(n log n)"}')
    assert ans.kind == "text"
    assert ans.answers == []
    assert ans.text == "O(n log n)"


def test_parse_invalid_json_raises() -> None:
    with pytest.raises(AIError):
        parse_ai_response("not json")


def test_parse_no_question_raises_error() -> None:
    with pytest.raises(AIError):
        parse_ai_response('{"type": "none", "answers": [], "text": ""}')
    with pytest.raises(AIError):
        parse_ai_response('{"type": "text", "answers": [], "text": "NO QUIZ QUESTION"}')


def test_parse_env_file_and_config_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        '# comment\nDEEPSEEK_API_KEY="sk-test-123"\nBLINKERAI_MODEL=deepseek-flash\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("BLINKERAI_MODEL", raising=False)

    parsed = parse_env_file(env_file)
    assert parsed["DEEPSEEK_API_KEY"] == "sk-test-123"

    cfg = Config.load(env_path=env_file)
    assert cfg.api_key == "sk-test-123"
    assert cfg.model == "deepseek-flash"
