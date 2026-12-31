"""The web application. Run it with `uv run uvicorn app.main:app --port 8104`."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api import library, questions
from app.api.state import Services, ServicesDep
from app.config import Settings
from app.core.embedding import Embedder, ModelMissing, OnnxEmbedder
from app.database import Database
from app.errors import AppError
from app.schemas import EmbeddingState, ErrorBody, ErrorOut, Health, Limits, LlmState
from app.services.library import Library
from app.services.llm import LlmClient

log = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None, load_embedder: Callable[[Settings], Embedder] | None = None
) -> FastAPI:
    """Tests pass their own settings and a stand-in for the model."""
    settings = settings or Settings()
    load = load_embedder or (lambda chosen: OnnxEmbedder(chosen.model_dir))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        database = Database(settings.database_url)
        database.create()
        services = Services(settings, database, Library(database, settings), LlmClient(settings))
        try:
            services.start(load(settings))
        except ModelMissing as error:
            # Documents can still be read, and the interface shows how to get the model.
            services.problem = str(error)
            log.warning("%s", error)
        app.state.services = services
        yield
        if services.ready:
            services.ready.indexer.stop()
        await services.llm.close()
        database.close()

    app = FastAPI(title="SYNAPSE", lifespan=lifespan)
    app.include_router(library.router)
    app.include_router(questions.router)
    app.add_api_route("/api/health", health, methods=["GET"])
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _invalid_input)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected)
    return app


def health(services: ServicesDep) -> Health:
    settings = services.settings
    indexer = services.ready.indexer if services.ready else None
    return Health(
        embedding=EmbeddingState(
            ready=indexer is not None,
            model=indexer.embedder.name if indexer else "",
            message=indexer.error if indexer else services.problem,
        ),
        llm=LlmState(
            configured=settings.llm_configured,
            model=settings.llm_model if settings.llm_configured else "",
            host=settings.llm_host if settings.llm_configured else "",
            is_local=settings.llm_is_local if settings.llm_configured else True,
        ),
        limits=Limits(max_file_mb=settings.max_file_mb, max_pages=settings.max_pages),
    )


def _error(status: int, code: str, message: str, details: object = None) -> JSONResponse:
    body = ErrorOut(error=ErrorBody(code=code, message=message, details=details))
    return JSONResponse(body.model_dump(mode="json"), status_code=status)


async def _app_error(_: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, AppError)
    return _error(error.status, error.code, error.message, error.details)


async def _invalid_input(_: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)
    # The input itself is left out of the details: it can be a whole document.
    details = [{"field": ".".join(str(p) for p in e["loc"][1:]), "problem": e["msg"]} for e in error.errors()]
    first = details[0] if details else {"field": "", "problem": "The request is not valid."}
    message = f"{first['field']}: {first['problem']}" if first["field"] else first["problem"]
    return _error(422, "invalid_input", message, details)


async def _http_error(_: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)
    code = {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "http_error")
    return _error(error.status_code, code, str(error.detail))


async def _unexpected(_: Request, error: Exception) -> JSONResponse:
    log.error("Unexpected error", exc_info=error)
    return _error(500, "internal_error", "Something went wrong on the server. Its log has the details.")


app = create_app()
