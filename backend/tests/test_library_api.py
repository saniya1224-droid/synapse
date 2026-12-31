import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.embedding import ModelMissing
from app.main import create_app
from tests.conftest import MakeClient, collection, settings_for, upload, wait_until_ready
from tests.helpers import StandInEmbedder, drawn_pdf, pdf

LEAVE = "# Leave\n\nEvery employee has 27 days of annual leave.\n\n# Travel\n\nThe hotel limit is 150 euros a night."


def test_upload_read_and_delete(client: TestClient, tmp_path: Path) -> None:
    home = collection(client)
    response = upload(client, home, "leave_and-travel.txt", LEAVE)
    assert response.status_code == 201
    document = response.json()
    assert (document["title"], document["page_kind"], document["passages"]) == ("leave and travel", "part", 2)
    wait_until_ready(client)

    detail = client.get(f"/api/documents/{document['id']}").json()
    assert [section["title"] for section in detail["sections"]] == ["Leave", "Travel"]
    page = client.get(f"/api/documents/{document['id']}/pages/1").json()
    assert [block["kind"] for block in page["blocks"]] == ["heading", "paragraph"] * 2
    assert client.get(f"/api/documents/{document['id']}/file").text == LEAVE
    assert len(list((tmp_path / "data" / "files").iterdir())) == 1

    assert client.delete(f"/api/documents/{document['id']}").status_code == 204
    assert client.get(f"/api/documents/{document['id']}").status_code == 404
    assert list((tmp_path / "data" / "files").iterdir()) == []
    # Nothing of it is left in either index.
    for mode in ("keyword", "semantic"):
        assert client.post("/api/search", json={"query": "annual leave", "mode": mode}).json()["hits"] == []


def test_page_text_and_offsets_agree(client: TestClient) -> None:
    lines = [(700.0 - 14 * i, f"Sentence number {i} is on the first page.") for i in range(5)]
    document = upload(client, collection(client), "a.pdf", pdf(lines, [(700.0, "The second page begins here.")])).json()
    wait_until_ready(client)
    second = client.get(f"/api/documents/{document['id']}/pages/2").json()
    (block,) = second["blocks"]
    assert second["start"] == block["start"]
    assert second["end"] - second["start"] == len(block["text"])
    hit = client.post("/api/search", json={"query": "second page begins"}).json()["hits"][0]
    assert hit["place"]["page_last"] == 2


def test_the_same_file_is_refused_wherever_it_is_added(client: TestClient) -> None:
    first = upload(client, collection(client, "One"), "a.txt", LEAVE).json()
    again = upload(client, collection(client, "Two"), "other-name.txt", LEAVE)
    assert again.status_code == 409
    error = again.json()["error"]
    assert error["code"] == "duplicate"
    assert error["details"]["document_id"] == first["id"]
    assert "in One" in error["message"]


def test_a_refused_file_leaves_nothing_behind(client: TestClient, tmp_path: Path) -> None:
    home = collection(client)
    scan = upload(client, home, "scan.pdf", drawn_pdf(lambda canvas: canvas.rect(50, 50, 400, 600, fill=1)))
    assert (scan.status_code, scan.json()["error"]["code"]) == (422, "scanned_pdf")
    assert upload(client, home, "a.docx", "words").json()["error"]["code"] == "unsupported_type"
    assert upload(client, 999, "a.txt", LEAVE).status_code == 404
    assert client.get("/api/documents").json() == []
    folder = tmp_path / "data" / "files"
    assert not folder.exists() or list(folder.iterdir()) == []


def test_size_limit(make_client: MakeClient) -> None:
    client = make_client(max_file_mb=1)
    response = upload(client, collection(client), "a.txt", "word " * 300_000)
    assert (response.status_code, response.json()["error"]["code"]) == (413, "file_too_large")


def test_a_path_in_the_file_name_is_ignored(client: TestClient, tmp_path: Path) -> None:
    document = upload(client, collection(client), "..\\..\\evil/../name.txt", LEAVE).json()
    assert document["filename"] == "name.txt"
    assert [path.parent for path in tmp_path.rglob("*.txt")] == [tmp_path / "data" / "files"]


def test_an_uploaded_web_page_is_not_served_as_one(client: TestClient) -> None:
    document = upload(client, collection(client), "a.txt", "<script>alert('hello')</script> and more words").json()
    response = client.get(f"/api/documents/{document['id']}/file")
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["x-content-type-options"] == "nosniff"


def test_collections(client: TestClient) -> None:
    one = collection(client, "Policies")
    assert client.post("/api/collections", json={"name": "policies"}).status_code == 409
    assert client.post("/api/collections", json={"name": "   "}).status_code == 422
    assert client.patch(f"/api/collections/{one}", json={"name": "Rules"}).status_code == 204
    upload(client, one, "a.txt", LEAVE)
    wait_until_ready(client)
    assert client.get("/api/collections").json() == [{"id": one, "name": "Rules", "documents": 1}]
    assert client.delete(f"/api/collections/{one}").status_code == 204
    assert client.get("/api/documents").json() == []
    assert client.post("/api/search", json={"query": "annual leave"}).json()["hits"] == []


def test_metadata(client: TestClient) -> None:
    one, two = collection(client, "One"), collection(client, "Two")
    document = upload(client, one, "a.txt", LEAVE).json()
    wait_until_ready(client)
    changes = {
        "title": "Handbook",
        "author": "People",
        "written_on": "2026-01-12",
        "note": "Draft",
        "collection_id": two,
    }
    changed = client.patch(f"/api/documents/{document['id']}", json=changes).json()
    assert {name: changed[name] for name in changes} == changes
    # The title is part of what is embedded, so the passages are embedded again.
    wait_until_ready(client)
    hits = client.post("/api/search", json={"query": "handbook", "mode": "semantic"}).json()["hits"]
    assert hits[0]["semantic"]["score"] > 0.1
    url = f"/api/documents/{document['id']}"
    assert client.patch(url, json={"title": ""}).status_code == 422
    assert client.patch(url, json={"title": None}).status_code == 422
    assert client.patch(url, json={"collection_id": 999}).status_code == 404
    assert client.patch(url, json={"sha256": "x"}).status_code == 422
    assert client.patch(url, json={"written_on": None}).json()["written_on"] is None


def test_page_image_and_boxes(client: TestClient) -> None:
    data = pdf([(700.0, "The gauge is mounted above the water."), (300.0, "This line is much lower on the page.")])
    document = upload(client, collection(client), "a.pdf", data).json()
    base = f"/api/documents/{document['id']}/pages"
    image = client.get(f"{base}/1/image")
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG")
    page = client.get(f"{base}/1").json()
    low = page["blocks"][1]
    boxes = client.get(f"{base}/1/boxes", params={"start": low["start"], "end": low["start"] + 9}).json()["boxes"]
    ((left, upper, right, lower),) = boxes
    # A4 is 842 points high and 595 wide. The line was drawn at x = 72 with its baseline 300 above the bottom edge.
    assert left == pytest.approx(72 / 595, abs=0.01)
    assert upper < 1 - 300 / 842 < lower + 0.005
    assert right < 0.25  # "This line" is a small part of the line
    assert client.get(f"{base}/2/image").status_code == 404
    assert client.get(f"{base}/9").json()["error"]["code"] == "no_such_page"


def test_a_text_file_has_no_page_image(client: TestClient) -> None:
    document = upload(client, collection(client), "a.txt", LEAVE).json()
    assert client.get(f"/api/documents/{document['id']}/pages/1/image").json()["error"]["code"] == "not_a_pdf"


def test_samples_can_be_added_twice(client: TestClient) -> None:
    first = client.post("/api/samples").json()
    assert len(first) == 15
    assert {d["title"] for d in first} >= {"Employee Handbook", "Travel and Expenses Policy 2026"}
    assert len(client.post("/api/samples").json()) == 15


def test_work_that_was_interrupted_continues_after_a_restart(make_client: MakeClient) -> None:
    client = make_client()
    upload(client, collection(client), "a.txt", LEAVE)
    wait_until_ready(client)
    # As if the program had stopped before the last passage was embedded.
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.database.engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM vectors WHERE chunk_id = (SELECT max(id) FROM chunks)")
    client = make_client()
    wait_until_ready(client)
    assert client.post("/api/search", json={"query": "hotel limit", "mode": "semantic"}).json()["hits"]


def test_vectors_of_another_model_are_replaced(make_client: MakeClient) -> None:
    client = make_client()
    upload(client, collection(client), "a.txt", LEAVE)
    wait_until_ready(client)
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.database.engine.begin() as connection:
        connection.exec_driver_sql("UPDATE vectors SET model = 'older model'")
    client = make_client()
    wait_until_ready(client)
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.database.engine.begin() as connection:
        assert connection.exec_driver_sql("SELECT DISTINCT model FROM vectors").all() == [("stand-in",)]


def test_deleting_while_the_document_is_being_embedded(tmp_path: Path) -> None:
    entered, go_on = threading.Event(), threading.Event()

    class SlowEmbedder(StandInEmbedder):
        def embed_passages(self, texts):  # type: ignore[no-untyped-def]
            entered.set()
            go_on.wait(10)
            return super().embed_passages(texts)

    with TestClient(create_app(settings_for(tmp_path / "data"), lambda _: SlowEmbedder())) as client:
        home = collection(client)
        document = upload(client, home, "a.txt", LEAVE).json()
        assert entered.wait(10)
        assert client.delete(f"/api/documents/{document['id']}").status_code == 204
        go_on.set()
        second = upload(client, home, "b.txt", LEAVE + " More.").json()
        wait_until_ready(client)
        hits = client.post("/api/search", json={"query": "annual leave", "mode": "semantic"}).json()["hits"]
        assert {hit["place"]["document_id"] for hit in hits} == {second["id"]}


def test_without_the_model_the_app_explains_what_to_do(tmp_path: Path) -> None:
    def missing(_: object) -> StandInEmbedder:
        raise ModelMissing("Run the download script.")

    with TestClient(create_app(settings_for(tmp_path / "data"), missing)) as client:
        state = client.get("/api/health").json()["embedding"]
        assert state == {"ready": False, "model": "", "message": "Run the download script."}
        response = client.post("/api/search", json={"query": "annual leave"})
        assert (response.status_code, response.json()["error"]["code"]) == (503, "embedding_model_missing")


def test_error_shape(client: TestClient) -> None:
    for response in (
        client.get("/api/nothing"),
        client.get("/api/documents/77"),
        client.post("/api/search", json={"query": ""}),
        client.post("/api/search", json={"query": "words", "limit": 500}),
        client.put("/api/collections"),
    ):
        assert set(response.json()) == {"error"}
        assert set(response.json()["error"]) == {"code", "message", "details"}
