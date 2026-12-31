"""Real servers for the tests that need a real connection."""

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse


@contextmanager
def serve(app: Any) -> Iterator[str]:
    """Run an application on a free port in a thread. Yields its address."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if time.monotonic() > deadline:
            raise AssertionError("The server did not start")
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)


class StandInLlm:
    """Speaks the chat protocol and says what the test tells it to. It proves the plumbing, not the answers."""

    def __init__(self) -> None:
        self.replies: list[Any] = []  # used in order; the last one is repeated
        self.requests: list[dict[str, Any]] = []
        self.status = 200
        self.error: Any = {"error": {"message": "no such model"}}
        self.knows_schema = True
        self.finish_reason = "stop"
        self.pause = 0.0  # seconds between pieces
        self.broken_line = ""
        self.started = threading.Event()
        self.connection_closed = threading.Event()
        self.app = FastAPI()
        self.app.add_api_route("/v1/chat/completions", self._complete, methods=["POST"], response_model=None)

    def says(self, *statements: tuple[str, list[tuple[int, str]]], answered: bool = True) -> None:
        self.replies.append(
            {
                "answered": answered,
                "statements": [
                    {"text": text, "citations": [{"passage": n, "quote": q} for n, q in citations]}
                    for text, citations in statements
                ],
            }
        )

    async def _complete(self, request: Request) -> JSONResponse | StreamingResponse:
        body = await request.json()
        self.requests.append(body)
        if not self.knows_schema and "response_format" in body:
            return JSONResponse({"error": {"message": "response_format is not supported"}}, status_code=400)
        if self.status != 200:
            return JSONResponse(self.error, status_code=self.status)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return StreamingResponse(self._stream(reply if isinstance(reply, str) else json.dumps(reply)))

    async def _stream(self, text: str) -> AsyncIterator[str]:
        try:
            self.started.set()
            for start in range(0, len(text), 20):
                await asyncio.sleep(self.pause)
                yield _event({"choices": [{"delta": {"content": text[start : start + 20]}, "finish_reason": None}]})
            if self.broken_line:
                yield self.broken_line
            yield _event({"choices": [{"delta": {}, "finish_reason": self.finish_reason}]})
            yield "data: [DONE]\n\n"
        except asyncio.CancelledError:
            self.connection_closed.set()
            raise


def _event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data)}\n\n"
