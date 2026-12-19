"""DeepSeek Vision API client for quiz and question solving."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None

SYSTEM_PROMPT = """You are a silent, ultra-concise quiz and question solver analyzing a screenshot.
Detect ALL visible quiz questions on the screen, ordered top-to-bottom, then left-to-right.
Return ONLY valid JSON with this exact schema:
{
  "type": "single" | "multi" | "text" | "none",
  "answers": ["A"],
  "text": ""
}

Rules:
1. Single question on screen:
   - Single-choice: "type": "single", "answers": ["B"] (exact visible label, or A, B, C, D... top-to-bottom if unlabeled), "text": "".
   - Multiple-choice (checkboxes): "type": "multi", "answers": ["A", "C"] (each correct option as its own element so they stack vertically), "text": "".
   - Written / fill-in-the-blank / code: "type": "text", "answers": [], "text": "ultra-short exact answer in Slovak (1-5 words or exact value/code/formula; no full sentences, no explanation)".

2. Multiple questions on screen (ordered top-to-bottom, then left-to-right):
   - If they are choice questions: set "type": "multi" and put ONE entry per question in "answers".
     - For a single-choice question, its entry is its label (e.g. "A").
     - For a multiple-choice question, concatenate its correct letters into one string (e.g. "BCF", or "1,3" if numeric).
     - Example for 3 questions: "answers": ["A", "BCF", "B"].
   - If a written question appears among choice questions, put "□" in "answers" at its position and put its ultra-short Slovak answer in "text".
   - If ALL questions on screen are written questions: set "type": "text", "answers": [], and list the ultra-short Slovak answers line-by-line in "text".
   - If any question on screen is unreadable, cut off, or cannot be answered reliably, SKIP it completely (omit it from "answers" and "text") and still answer all remaining answerable questions.

3. If NO quiz, test, or answerable question is visible on the screen:
   - Set "type" to "none", "answers" to [], and "text" to "".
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

    if kind == "none" or (
        not answers
        and any(
            phrase in text.lower()
            for phrase in ("no quiz", "no question", "no visible question", "none visible")
        )
    ):
        raise AIError("No quiz question visible on screen")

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


def query_deepseek(
    image_b64: str,
    api_key: str,
    model: str,
    base_url: str,
    mime_type: str = "image/jpeg",
) -> QuizAnswer:
    """Send a base64 image screenshot to DeepSeek Vision API and return a QuizAnswer."""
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
                        "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                    },
                ],
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    if httpx is not None:
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise AIError(f"DeepSeek request failed: {exc}") from exc

        if resp.status_code >= 400:
            raise AIError(f"DeepSeek API error {resp.status_code}: {resp.text[:200]}")

        try:
            body = resp.json()
        except ValueError as exc:
            raise AIError(f"Unexpected DeepSeek response structure: {exc}") from exc
    else:
        raw_req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(raw_req, timeout=30.0) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
            raise AIError(f"DeepSeek API error {exc.code}: {err_body}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise AIError(f"DeepSeek request failed: {exc}") from exc

        try:
            body = json.loads(raw_body)
        except ValueError as exc:
            raise AIError(f"Unexpected DeepSeek response structure: {exc}") from exc

    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError(f"Unexpected DeepSeek response structure: {exc}") from exc

    return parse_ai_response(content)
