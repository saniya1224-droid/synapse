"""A small client for servers that speak the OpenAI chat protocol: Ollama, llama.cpp, vLLM or a hosted service."""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from app.config import Settings
from app.core.prompts import Message

MAX_REPLY_CHARACTERS = 40_000


class LlmError(Exception):
    """The language model could not be used. The message is shown to the user."""


class LlmClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}
        # The read timeout has to cover the silence while the server loads the model and reads the prompt.
        timeout = httpx.Timeout(settings.llm_timeout, connect=5)
        self._http = httpx.AsyncClient(headers=headers, timeout=timeout, transport=transport)

    async def close(self) -> None:
        await self._http.aclose()

    async def write(self, messages: Sequence[Message], schema: dict[str, Any], limit: int) -> AsyncIterator[str]:
        """Yield the reply piece by piece. Leaving the loop early closes the connection, and the server stops."""
        body = {
            "model": self._settings.llm_model,
            "messages": list(messages),
            "temperature": 0,
            "max_tokens": limit,
            "stream": True,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": schema},
            },
        }
        try:
            async with self._open(body) as response:
                async for piece in self._pieces(response):
                    yield piece
        except httpx.ConnectError as error:
            raise LlmError(
                f"The language model at {self._settings.llm_host} cannot be reached. Is it running?"
            ) from error
        except httpx.TimeoutException as error:
            raise LlmError("The language model did not answer in time.") from error
        except httpx.HTTPError as error:
            raise LlmError(f"The connection to the language model broke off ({type(error).__name__}).") from error

    def _open(self, body: dict[str, Any]) -> "_Reply":
        return _Reply(self._http, f"{self._settings.llm_base_url}/chat/completions", body)

    async def _pieces(self, response: httpx.Response) -> AsyncIterator[str]:
        length = 0
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line.removeprefix("data:").strip()
            if data == "[DONE]":
                return
            try:
                event = json.loads(data)
                if "error" in event:
                    raise LlmError(f"The language model reported an error: {_error_text(event)}")
                choice = event["choices"][0] if event.get("choices") else {}
                piece = (choice.get("delta") or {}).get("content") or ""
            except (json.JSONDecodeError, AttributeError, KeyError, TypeError) as error:
                raise LlmError("The language model sent something that is not in the expected format.") from error
            if piece:
                length += len(piece)
                if length > MAX_REPLY_CHARACTERS:
                    raise LlmError("The language model did not stop writing.")
                yield piece
            if choice.get("finish_reason") == "length":
                raise LlmError("The reply was cut off because it was too long.")


class _Reply:
    """Opens the request. A server that does not know structured output is asked again without it."""

    def __init__(self, http: httpx.AsyncClient, url: str, body: dict[str, Any]) -> None:
        self._http, self._url, self._body = http, url, body

    async def __aenter__(self) -> httpx.Response:
        response = await self._send(self._body)
        if response.status_code in (400, 422):
            await response.aclose()
            response = await self._send({k: v for k, v in self._body.items() if k != "response_format"})
        if response.status_code != 200:
            await response.aread()
            await response.aclose()
            raise LlmError(_status_text(response))
        self._response = response
        return response

    async def __aexit__(self, *_: object) -> None:
        await self._response.aclose()

    async def _send(self, body: dict[str, Any]) -> httpx.Response:
        return await self._http.send(self._http.build_request("POST", self._url, json=body), stream=True)


def _status_text(response: httpx.Response) -> str:
    if response.status_code in (401, 403):
        return "The language model refused the API key."
    if response.status_code == 429:
        return "The language model is receiving too many requests. Try again in a minute."
    try:
        reason = _error_text(response.json())
    except (json.JSONDecodeError, UnicodeDecodeError):
        reason = ""
    return f"The language model answered with status {response.status_code}{f': {reason}' if reason else ''}."


def _error_text(data: Any) -> str:
    error = data.get("error") if isinstance(data, dict) else None
    text = error.get("message") if isinstance(error, dict) else error
    return str(text)[:300].rstrip(".") if text else ""
