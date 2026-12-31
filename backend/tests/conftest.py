import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.helpers import StandInEmbedder

MakeClient = Callable[..., TestClient]


def settings_for(folder: Path, **changes: Any) -> Settings:
    """Settings that ignore the environment and the `.env` file of whoever runs the tests."""
    fixed = {"llm_base_url": "", "llm_model": "", "llm_api_key": "", "min_similarity": 0.1}
    return Settings(_env_file=None, data_dir=folder, **{**fixed, **changes})  # type: ignore[call-arg]


@pytest.fixture
def make_client(tmp_path: Path) -> Iterator[MakeClient]:
    """Start the application with its own empty database. Calling it again reopens the same data."""
    running: list[TestClient] = []

    def make(**changes: Any) -> TestClient:
        while running:
            running.pop().__exit__(None, None, None)
        client = TestClient(create_app(settings_for(tmp_path / "data", **changes), lambda _: StandInEmbedder()))
        client.__enter__()
        running.append(client)
        return client

    yield make
    while running:
        running.pop().__exit__(None, None, None)


@pytest.fixture
def client(make_client: MakeClient) -> TestClient:
    return make_client()


def wait_until_ready(client: TestClient) -> list[dict[str, Any]]:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        documents: list[dict[str, Any]] = client.get("/api/documents").json()
        if all(d["passages"] == d["passages_ready"] for d in documents):
            return documents
        time.sleep(0.02)
    raise AssertionError("Indexing did not finish")


def collection(client: TestClient, name: str = "Policies") -> int:
    response = client.post("/api/collections", json={"name": name})
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def upload(client: TestClient, collection_id: int, name: str, data: bytes | str) -> Any:
    content = data.encode() if isinstance(data, str) else data
    return client.post("/api/documents", files={"file": (name, content)}, data={"collection_id": str(collection_id)})
