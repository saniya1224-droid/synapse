"""The services of one running application, and how a route reaches them."""

from dataclasses import dataclass, field
from typing import Annotated, cast

from fastapi import Depends, Request

from app.config import Settings
from app.core.embedding import Embedder
from app.database import Database
from app.errors import AppError
from app.services.answers import Answers
from app.services.comparing import Comparer
from app.services.indexer import Indexer
from app.services.library import Library
from app.services.llm import LlmClient
from app.services.search import Search


@dataclass(frozen=True, slots=True)
class Ready:
    """Everything that needs the embedding model."""

    indexer: Indexer
    search: Search
    answers: Answers
    comparer: Comparer


@dataclass(slots=True)
class Services:
    settings: Settings
    database: Database
    library: Library
    llm: LlmClient
    ready: Ready | None = None
    problem: str = field(default="")

    def start(self, embedder: Embedder) -> None:
        indexer = Indexer(self.database, embedder)
        search = Search(self.database, indexer)
        answers = Answers(self.database, self.library, search, indexer, self.llm, self.settings)
        indexer.start()
        self.ready = Ready(indexer, search, answers, Comparer(self.library, indexer))


def get_services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def get_library(services: Annotated[Services, Depends(get_services)]) -> Library:
    return services.library


def get_ready(services: Annotated[Services, Depends(get_services)]) -> Ready:
    if services.ready is None:
        raise AppError(503, "embedding_model_missing", services.problem)
    return services.ready


ServicesDep = Annotated[Services, Depends(get_services)]
LibraryDep = Annotated[Library, Depends(get_library)]
ReadyDep = Annotated[Ready, Depends(get_ready)]
