"""Unit tests for the optional Gemini REST adapter (fully mocked transport, no network)."""

from __future__ import annotations

import base64
import json
import unittest
import urllib.error

from pro_studio.domain.errors import ProPromptProviderError
from pro_studio.infrastructure.gemini_client import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_TEXT_MODEL,
    GEMINI_API_BASE,
    GeminiClient,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\nfake"


class _FakeOpener:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.requests = []

    def __call__(self, request, timeout_s):
        self.requests.append((request, timeout_s))
        if self.error is not None:
            raise self.error
        return json.dumps(self.payload).encode("utf-8")


class TestGeminiClient(unittest.TestCase):
    def test_disabled_without_api_key(self):
        client = GeminiClient(api_key="")
        self.assertFalse(client.is_configured)
        with self.assertRaises(ProPromptProviderError):
            client.enhance_prompt("prompt")
        with self.assertRaises(ProPromptProviderError):
            client.generate_turnaround_image("prompt")

    def test_enhance_prompt_builds_rest_request(self):
        opener = _FakeOpener({"candidates": [{"content": {"parts": [{"text": "  better prompt "}]}}]})
        client = GeminiClient(api_key="secret-key", opener=opener)
        self.assertTrue(client.is_configured)
        result = client.enhance_prompt("base prompt")
        self.assertEqual(result, "better prompt")
        request, timeout_s = opener.requests[0]
        self.assertEqual(
            request.full_url, f"{GEMINI_API_BASE}/models/{DEFAULT_TEXT_MODEL}:generateContent"
        )
        self.assertEqual(request.get_method(), "POST")
        headers = {k.lower(): v for k, v in request.header_items()}
        self.assertEqual(headers["x-goog-api-key"], "secret-key")
        self.assertEqual(headers["content-type"], "application/json")
        self.assertNotIn("secret-key", request.full_url)
        body = json.loads(request.data.decode("utf-8"))
        text = body["contents"][0]["parts"][0]["text"]
        self.assertIn("base prompt", text)
        self.assertGreater(timeout_s, 0)

    def test_generate_turnaround_image_parses_inline_data(self):
        encoded = base64.b64encode(PNG_BYTES).decode("ascii")
        opener = _FakeOpener({
            "candidates": [{"content": {"parts": [
                {"text": "here"},
                {"inlineData": {"mimeType": "image/png", "data": encoded}},
            ]}}]
        })
        client = GeminiClient(api_key="k", image_model="gemini-image-x", opener=opener)
        raw = client.generate_turnaround_image("turnaround prompt")
        self.assertEqual(raw, PNG_BYTES)
        request, _ = opener.requests[0]
        self.assertEqual(
            request.full_url, f"{GEMINI_API_BASE}/models/gemini-image-x:generateContent"
        )
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["generationConfig"]["responseModalities"], ["TEXT", "IMAGE"])
        self.assertEqual(body["contents"][0]["parts"][0]["text"], "turnaround prompt")

    def test_generate_accepts_inline_data_snake_case_and_data_url(self):
        encoded = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii")
        opener = _FakeOpener({
            "candidates": [{"content": {"parts": [
                {"inline_data": {"mime_type": "image/png", "data": encoded}}
            ]}}]
        })
        client = GeminiClient(api_key="k", opener=opener)
        self.assertEqual(client.generate_turnaround_image("p"), PNG_BYTES)

    def test_default_models(self):
        self.assertEqual(DEFAULT_IMAGE_MODEL, "gemini-2.5-flash-image")
        self.assertEqual(DEFAULT_TEXT_MODEL, "gemini-2.5-flash")

    def test_transport_and_http_failures(self):
        http_error = urllib.error.HTTPError("http://x", 429, "rate", {}, None)
        client = GeminiClient(api_key="secret", opener=_FakeOpener(error=http_error))
        with self.assertRaises(ProPromptProviderError) as ctx:
            client.enhance_prompt("p")
        self.assertIn("HTTP 429", str(ctx.exception))
        self.assertNotIn("secret", str(ctx.exception))
        url_error = urllib.error.URLError("offline")
        client = GeminiClient(api_key="k", opener=_FakeOpener(error=url_error))
        with self.assertRaises(ProPromptProviderError):
            client.generate_turnaround_image("p")
        client = GeminiClient(api_key="k", opener=_FakeOpener(error=TimeoutError("slow")))
        with self.assertRaises(ProPromptProviderError):
            client.enhance_prompt("p")

    def test_malformed_and_incomplete_responses(self):
        class _RawOpener:
            def __call__(self, request, timeout_s):
                return b"not-json"
        with self.assertRaises(ProPromptProviderError):
            GeminiClient(api_key="k", opener=_RawOpener()).enhance_prompt("p")
        for payload in (
            {"candidates": []},
            {"candidates": [{"content": {"parts": []}}]},
            {"candidates": [{"content": {"parts": [{"text": "  "}]}}]},
        ):
            with self.assertRaises(ProPromptProviderError):
                GeminiClient(api_key="k", opener=_FakeOpener(payload)).enhance_prompt("p")
        for payload in (
            {"candidates": []},
            {"candidates": [{"content": {"parts": [{"text": "no image"}]}}]},
            {"candidates": [{"content": {"parts": [
                {"inlineData": {"mimeType": "application/pdf", "data": base64.b64encode(b"x").decode()}},
            ]}}]},
        ):
            with self.assertRaises(ProPromptProviderError):
                GeminiClient(api_key="k", opener=_FakeOpener(payload)).generate_turnaround_image("p")


if __name__ == "__main__":
    unittest.main()
