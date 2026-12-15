"""DeepSeek Vision API client for quiz and question solving."""

from __future__ import annotations

import json
from dataclasses import dataclass

import httpx

SYSTEM_PROMPT = """You are a silent, ultra-concise quiz and question solver analyzing a screenshot.
Identify the active question or quiz on the screen and return ONLY valid JSON with this exact schema:
{
  "type": "single" | "multi" | "text",
  "answers": ["A"],
  "text": ""
}

Rules:
1. If it is a single-choice question (radio buttons / one correct option):
   - Set "type" to "single".
   - Put ONLY the single correct option label in "answers" (e.g. ["B"] or ["2"]).
   - If options on screen have visible labels (A, B, C, D or 1, 2, 3, 4), use those exact labels.
   - If options have NO visible labels (only radio circles or text), label them top-to-bottom as A, B, C, D... and return that letter.
   - Set "text" to "".
2. If it is a multiple-choice question (checkboxes / multiple correct options):
   - Set "type" to "multi".
   - Put ONLY the correct option labels in "answers" in top-to-bottom order (e.g. ["A", "C"]).
   - Use visible labels if present, otherwise A, B, C, D... top-to-bottom.
   - Set "text" to "".
3. If it is a written / fill-in-the-blank / short-answer / code question (no options):
   - Set "type" to "text".
   - Set "answers" to [].
   - Put ONLY the concise, exact answer in "text" (no fluff, no preamble).
"""


class AIError(RuntimeError):
    """Raised when the DeepSeek API call or response parsing fails."""


@dataclass(frozen=True)
class QuizAnswer:
    """Normalized answer returned by DeepSeek."""

    kind: str  # "single", "multi", or "text"
    answers: list[str]
    text: str


def parse_ai_response(raw_content: str) -> QuizAnswer:
    """Parse and normalize JSON content from DeepSeek chat completions."""
    cleaned = raw_content.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise AIError(f"Invalid JSON from AI: {exc}") from exc

    if not isinstance(data, dict):
        raise AIError("AI response JSON must be an object")

    kind = str(data.get("type", "")).strip().lower()
    raw_answers = data.get("answers") or []
    if not isinstance(raw_answers, list):
        raw_answers = [str(raw_answers)]
    answers = [str(item).strip() for item in raw_answers if str(item).strip()]
    text = str(data.get("text") or "").strip()

    if kind not in ("single", "multi", "text"):
        if text and not answers:
            kind = "text"
        elif len(answers) > 1:
            kind = "multi"
        elif len(answers) == 1:
            kind = "single"
        else:
            raise AIError("AI response contained neither answers nor text")

    if kind == "single" and len(answers) > 1:
        answers = answers[:1]
    if kind in ("single", "multi") and not answers:
        if text:
            kind = "text"
        else:
            raise AIError("AI response missing option labels")
    if kind == "text" and not text:
        if answers:
            text = ", ".join(answers)
            answers = []
        else:
            raise AIError("AI response missing written answer text")

    return QuizAnswer(kind=kind, answers=answers, text=text)


def query_deepseek(image_b64: str, api_key: str, model: str, base_url: str) -> QuizAnswer:
    """Send a base64 JPEG screenshot to DeepSeek Vision API and return a QuizAnswer."""
    if not api_key:
        raise AIError("DEEPSEEK_API_KEY is not configured")

    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 512,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Solve the quiz or question shown in this screenshot."},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                    },
                ],
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise AIError(f"DeepSeek request failed: {exc}") from exc

    if resp.status_code >= 400:
        raise AIError(f"DeepSeek API error {resp.status_code}: {resp.text[:200]}")

    try:
        body = resp.json()
        content = body["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AIError(f"Unexpected DeepSeek response structure: {exc}") from exc

    return parse_ai_response(content)
