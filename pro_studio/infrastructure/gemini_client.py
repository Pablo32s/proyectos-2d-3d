"""Optional Gemini REST client adapter (stdlib ``urllib``; disabled when GEMINI_API_KEY is absent).

Implements Pro's ``PromptEnhancementPort`` and ``TurnaroundImagePort``. All calls are
optional: the $0 local-only prompt template remains the default. No secret is ever logged.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

from pro_studio.domain.errors import ProPromptProviderError

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_IMAGE_MODEL = "gemini-2.5-flash-image"
DEFAULT_TEXT_MODEL = "gemini-2.5-flash"
ENV_API_KEY = "GEMINI_API_KEY"
ENV_IMAGE_MODEL = "GEMINI_IMAGE_MODEL"
ENV_TEXT_MODEL = "GEMINI_TEXT_MODEL"
MAX_IMAGE_BYTES = 25 * 1024 * 1024

ENHANCE_INSTRUCTION = (
    "Rewrite the following 2x2 orthographic turnaround prompt to be more specific and "
    "visually descriptive while preserving every strict requirement, pose clause, "
    "background and camera instruction. Return only the final prompt text."
)

_Opener = Callable[[urllib.request.Request, int], bytes]


class GeminiClient:
    """Thin Gemini ``generateContent`` REST adapter for prompt refinement and turnaround sheets."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        image_model: Optional[str] = None,
        text_model: Optional[str] = None,
        opener: Optional[_Opener] = None,
        timeout_s: int = 120,
    ) -> None:
        self._api_key = (
            api_key if api_key is not None else os.environ.get(ENV_API_KEY, "")
        ).strip()
        self._image_model = (
            image_model or os.environ.get(ENV_IMAGE_MODEL, DEFAULT_IMAGE_MODEL)
        ).strip() or DEFAULT_IMAGE_MODEL
        self._text_model = (
            text_model or os.environ.get(ENV_TEXT_MODEL, DEFAULT_TEXT_MODEL)
        ).strip() or DEFAULT_TEXT_MODEL
        self._opener = opener or self._default_opener
        self._timeout_s = max(5, int(timeout_s))

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    @staticmethod
    def _default_opener(request: urllib.request.Request, timeout_s: int) -> bytes:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return response.read()

    def _post(self, model: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._api_key:
            raise ProPromptProviderError(
                "GEMINI_API_KEY is not configured; Gemini features are disabled."
            )
        url = f"{GEMINI_API_BASE}/models/{model}:generateContent"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
        )
        try:
            raw = self._opener(request, self._timeout_s)
        except urllib.error.HTTPError as exc:
            raise ProPromptProviderError(
                f"Gemini API request failed (HTTP {exc.code})."
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProPromptProviderError(
                f"Gemini API is unreachable ({type(exc).__name__})."
            ) from exc
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProPromptProviderError("Gemini API returned malformed JSON.") from exc
        if not isinstance(parsed, dict):
            raise ProPromptProviderError("Gemini API returned an unexpected payload.")
        return parsed

    @staticmethod
    def _first_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
        candidates = payload.get("candidates") or []
        if not isinstance(candidates, list) or not candidates:
            raise ProPromptProviderError("Gemini API returned no candidates.")
        content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list) or not parts:
            raise ProPromptProviderError("Gemini API returned an empty response.")
        return [part for part in parts if isinstance(part, dict)]

    def enhance_prompt(self, base_prompt: str) -> str:
        payload = {
            "contents": [
                {"role": "user", "parts": [{"text": f"{ENHANCE_INSTRUCTION}\n\n{base_prompt}"}]}
            ]
        }
        response = self._post(self._text_model, payload)
        texts = [
            str(part.get("text", "")).strip()
            for part in self._first_parts(response)
            if part.get("text")
        ]
        merged = "\n".join(chunk for chunk in texts if chunk).strip()
        if not merged:
            raise ProPromptProviderError("Gemini API returned no text.")
        return merged

    def generate_turnaround_image(self, prompt: str) -> bytes:
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        }
        response = self._post(self._image_model, payload)
        for part in self._first_parts(response):
            inline = part.get("inlineData") or part.get("inline_data")
            if not isinstance(inline, dict):
                continue
            data = inline.get("data")
            mime = str(inline.get("mimeType") or inline.get("mime_type") or "")
            if not isinstance(data, str) or not data:
                continue
            if data.startswith("data:") and "," in data:
                data = data.split(",", 1)[1]
            try:
                raw = base64.b64decode(data, validate=True)
            except Exception as exc:
                raise ProPromptProviderError("Gemini API returned invalid image data.") from exc
            if mime and not mime.startswith("image/"):
                raise ProPromptProviderError(f"Gemini API returned unsupported media type: {mime}.")
            if not raw or len(raw) > MAX_IMAGE_BYTES:
                raise ProPromptProviderError("Gemini API image exceeds the allowed size.")
            return raw
        raise ProPromptProviderError("Gemini API response did not contain an image.")
