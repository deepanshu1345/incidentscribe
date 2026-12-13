"""Real providers, behind the same interface as the fake.

All three speak HTTP through one httpx client rather than three vendor SDKs.
That keeps the dependency surface small, makes every call mockable with respx,
and means the timeout and retry policy is written once.
"""

from __future__ import annotations

import httpx

from incidentscribe.config import settings
from incidentscribe.llm.base import Completion, LLMError, Message


def _split_system(messages: list[Message]) -> tuple[str, list[Message]]:
    system = "\n".join(m.content for m in messages if m.role == "system")
    return system, [m for m in messages if m.role != "system"]


class AnthropicClient:
    name = "anthropic"

    def __init__(
        self, api_key: str, model: str = "claude-opus-5", client: httpx.AsyncClient | None = None
    ):
        self.model = model
        self._api_key = api_key
        self._client = client

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        system, turns = _split_system(messages)
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in turns],
        }
        if system:
            payload["system"] = system

        data = await self._post(
            "https://api.anthropic.com/v1/messages",
            payload,
            {
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
        )
        try:
            text = "".join(
                block["text"] for block in data["content"] if block.get("type") == "text"
            )
            usage = data.get("usage", {})
        except (KeyError, TypeError) as exc:
            raise LLMError(f"anthropic returned an unexpected shape: {exc}") from exc

        return Completion(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
        )

    async def _post(self, url: str, payload: dict, headers: dict) -> dict:
        client = self._client or httpx.AsyncClient(timeout=settings.llm_timeout_seconds)
        owned = self._client is None
        try:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code >= 400:
                raise LLMError(f"{self.name} http {response.status_code}: {response.text[:300]}")
            return response.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.name} transport error: {exc}") from exc
        finally:
            if owned:
                await client.aclose()


class OpenAIClient(AnthropicClient):
    """Chat Completions. Inherits the POST helper, not the payload shape."""

    name = "openai"

    def __init__(
        self, api_key: str, model: str = "gpt-4o-mini", client: httpx.AsyncClient | None = None
    ):
        super().__init__(api_key, model=model, client=client)

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        data = await self._post(
            "https://api.openai.com/v1/chat/completions",
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "messages": [{"role": m.role, "content": m.content} for m in messages],
            },
            {"authorization": f"Bearer {self._api_key}", "content-type": "application/json"},
        )
        try:
            text = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage", {})
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"openai returned an unexpected shape: {exc}") from exc

        return Completion(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        )


class GeminiClient(AnthropicClient):
    name = "gemini"

    def __init__(
        self, api_key: str, model: str = "gemini-2.0-flash", client: httpx.AsyncClient | None = None
    ):
        super().__init__(api_key, model=model, client=client)

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        system, turns = _split_system(messages)
        payload: dict = {
            "contents": [
                {
                    "role": "model" if m.role == "assistant" else "user",
                    "parts": [{"text": m.content}],
                }
                for m in turns
            ],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        data = await self._post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            payload,
            {"x-goog-api-key": self._api_key, "content-type": "application/json"},
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
            usage = data.get("usageMetadata", {})
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"gemini returned an unexpected shape: {exc}") from exc

        return Completion(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=usage.get("promptTokenCount", 0),
            output_tokens=usage.get("candidatesTokenCount", 0),
        )
