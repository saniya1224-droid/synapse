"""Collections, documents and their pages."""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Response, UploadFile
from fastapi.responses import FileResponse

from app.api.state import LibraryDep, ReadyDep, ServicesDep
from app.core.cleaning import page_at
from app.core.facsimile import boxes, render_page
from app.database import Document
from app.errors import AppError, not_found
from app.samples import read_samples
from app.schemas import (
    BlockOut,
    BoxesOut,
    CollectionIn,
    CollectionOut,
    DocumentChanges,
    DocumentDetail,
    DocumentOut,
    PageOut,
    Result,
    SectionOut,
)
from app.services.library import Library

router = APIRouter(prefix="/api")

SAMPLE_COLLECTION = "Tarnholt Instruments (sample)"
KEEP = f"private, max-age={int(timedelta(days=1).total_seconds())}"


def document_out(document: Document, passages: int, ready: int) -> DocumentOut:
    return DocumentOut(
        **{
            name: getattr(document, name)
            for name in DocumentOut.model_fields
            if name not in ("passages", "passages_ready")
        },
        passages=passages,
        passages_ready=ready,
    )


def one_document(library: Library, document_id: int) -> DocumentOut:
    row = next((row for row in library.documents() if row[0].id == document_id), None)
    if row is None:
        raise not_found("document")
    return document_out(*row)


# --- Collections -----------------------------------------------------------------------------------------------------


@router.get("/collections")
def list_collections(library: LibraryDep) -> list[CollectionOut]:
    return [CollectionOut(id=c.id, name=c.name, documents=count) for c, count in library.collections()]


@router.post("/collections", status_code=201)
def create_collection(body: CollectionIn, library: LibraryDep) -> CollectionOut:
    collection = library.create_collection(body.name)
    return CollectionOut(id=collection.id, name=collection.name, documents=0)


@router.patch("/collections/{collection_id}", status_code=204)
def rename_collection(collection_id: int, body: CollectionIn, library: LibraryDep) -> None:
    library.rename_collection(collection_id, body.name)


@router.delete("/collections/{collection_id}", status_code=204)
def delete_collection(collection_id: int, services: ServicesDep) -> None:
    for document_id in services.library.delete_collection(collection_id):
        if services.ready:
            services.ready.indexer.forget(document_id)


# --- Documents -------------------------------------------------------------------------------------------------------


@router.get("/documents")
def list_documents(library: LibraryDep, collection_id: int | None = None) -> list[DocumentOut]:
    return [document_out(*row) for row in library.documents(collection_id)]


@router.post("/documents", status_code=201)
def add_document(
    file: Annotated[UploadFile, File()],
    collection_id: Annotated[int, Form()],
    services: ServicesDep,
    ready: ReadyDep,
) -> DocumentOut:
    # One byte more than allowed is enough to know that the file is too large.
    data = file.file.read(services.settings.max_file_bytes + 1)
    document_id = services.library.add(data, file.filename or "", collection_id, ready.indexer.embedder)
    ready.indexer.notify()
    return one_document(services.library, document_id)


@router.post("/samples", status_code=201)
def add_samples(services: ServicesDep, ready: ReadyDep) -> list[DocumentOut]:
    """Add the documents of the fictional company. Those that are here already are left alone."""
    library = services.library
    collection_id = next((c.id for c, _ in library.collections() if c.name == SAMPLE_COLLECTION), None)
    if collection_id is None:
        collection_id = library.create_collection(SAMPLE_COLLECTION).id
    for sample in read_samples(services.settings.corpus_dir):
        try:
            library.add(sample.path.read_bytes(), sample.path.name, collection_id, ready.indexer.embedder, sample)
        except AppError as error:
            if error.code != "duplicate":
                raise
    ready.indexer.notify()
    return [document_out(*row) for row in library.documents(collection_id)]


@router.get("/documents/{document_id}")
def get_document(document_id: int, library: LibraryDep) -> DocumentDetail:
    document = library.content(document_id)
    clean = document.clean()
    return DocumentDetail(
        **one_document(library, document_id).model_dump(),
        sections=[
            SectionOut(
                title=clean.text[block.start : block.end],
                level=block.level,
                page=page_at(clean.pages, block.start),
                start=block.start,
            )
            for block in clean.blocks
            if block.kind == "heading"
        ],
        summary=Result.model_validate(document.summary) if document.summary else None,
    )


@router.patch("/documents/{document_id}")
def change_document(document_id: int, body: DocumentChanges, services: ServicesDep) -> DocumentOut:
    changes: dict[str, Any] = body.model_dump(exclude_unset=True)
    for name in ("title", "author", "note", "collection_id"):
        if name in changes and changes[name] is None:
            raise AppError(422, "invalid_input", f"{name}: a value is needed.")
    title = services.library.get(document_id).title
    services.library.update(document_id, changes)
    if changes.get("title", title) != title and services.ready:
        services.ready.indexer.redo(document_id)
    return one_document(services.library, document_id)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, services: ServicesDep) -> None:
    services.library.delete(document_id)
    if services.ready:
        services.ready.indexer.forget(document_id)


@router.get("/documents/{document_id}/file")
def get_file(document_id: int, library: LibraryDep) -> FileResponse:
    document, path = library.file(document_id)
    media = "application/pdf" if document.kind == "pdf" else "text/plain"
    # `nosniff` keeps a browser from treating an uploaded text file as a web page.
    return FileResponse(
        path,
        media_type=media,
        filename=document.filename,
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )


# --- Pages -----------------------------------------------------------------------------------------------------------


@router.get("/documents/{document_id}/pages/{number}")
def get_page(document_id: int, number: int, library: LibraryDep) -> PageOut:
    document = library.content(document_id)
    clean = document.clean()
    _check_page(document, number)
    page = clean.pages[number - 1]
    blocks = []
    for block in clean.blocks:
        start, end = max(block.start, page.start), min(block.end, page.end)
        if start < end:
            blocks.append(
                BlockOut(
                    kind=block.kind,
                    level=block.level,
                    start=start,
                    text=clean.text[start:end],
                    continued=block.start < page.start,
                )
            )
    return PageOut(document_id=document_id, number=number, start=page.start, end=page.end, blocks=blocks)


@router.get("/documents/{document_id}/pages/{number}/image")
def get_page_image(document_id: int, number: int, library: LibraryDep) -> Response:
    document, path = library.file(document_id)
    _check_pdf_page(document, number)
    return Response(render_page(path, number), media_type="image/png", headers={"Cache-Control": KEEP})


@router.get("/documents/{document_id}/pages/{number}/boxes")
def get_boxes(document_id: int, number: int, start: int, end: int, library: LibraryDep) -> BoxesOut:
    """Where a stretch of the text is on the picture of the page, as shares of its width and height."""
    document = library.content(document_id)
    _, path = library.file(document_id)
    _check_pdf_page(document, number)
    return BoxesOut(boxes=boxes(path, document.clean(), number, start, end))


def _check_page(document: Document, number: int) -> None:
    if not 1 <= number <= document.page_count:
        raise AppError(404, "no_such_page", f"This document has {document.page_count} {document.page_kind}s.")


def _check_pdf_page(document: Document, number: int) -> None:
    if document.kind != "pdf":
        raise AppError(409, "not_a_pdf", "Only PDF documents have pages that can be shown as a picture.")
    _check_page(document, number)
