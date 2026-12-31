"""Exact nearest-neighbour search over vectors held in memory."""

import threading
from collections.abc import Collection, Sequence

import numpy as np
from numpy.typing import NDArray

from app.core.embedding import Vectors


class ModelMismatch(Exception):
    """Vectors from different models cannot be compared, even when their length happens to match."""


class VectorIndex:
    """All vectors in one matrix. Vectors have length 1, so the dot product is the cosine similarity."""

    def __init__(self, model: str, dimension: int) -> None:
        self.model = model
        self.dimension = dimension
        self._lock = threading.Lock()
        self._chunks: NDArray[np.int64] = np.empty(0, dtype=np.int64)
        self._documents: NDArray[np.int64] = np.empty(0, dtype=np.int64)
        self._matrix: Vectors = np.empty((0, dimension), dtype=np.float32)

    def __len__(self) -> int:
        return len(self._chunks)

    def put(self, model: str, document_id: int, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        """Add the vectors of a document, in place of any it already had."""
        if model != self.model or vectors.ndim != 2 or vectors.shape[1] != self.dimension:
            raise ModelMismatch(
                f"This index holds {self.model} vectors of size {self.dimension}, "
                f"not {model} vectors of shape {vectors.shape}."
            )
        if len(chunk_ids) != len(vectors):
            raise ValueError("Every vector needs a chunk.")
        with self._lock:
            # Arrays are replaced and never changed in place, so a search that is running keeps a consistent view.
            keep = self._documents != document_id
            self._set(
                np.concatenate([self._chunks[keep], np.asarray(chunk_ids, dtype=np.int64)]),
                np.concatenate([self._documents[keep], np.full(len(chunk_ids), document_id, dtype=np.int64)]),
                np.concatenate([self._matrix[keep], vectors.astype(np.float32)]),
            )

    def remove_document(self, document_id: int) -> None:
        with self._lock:
            keep = self._documents != document_id
            self._set(self._chunks[keep], self._documents[keep], self._matrix[keep])

    def search(self, query: Vectors, limit: int, documents: Collection[int] | None = None) -> list[tuple[int, float]]:
        """The `limit` most similar chunks, best first, as (chunk id, cosine similarity)."""
        if query.shape != (self.dimension,):
            raise ModelMismatch(f"The query vector has shape {query.shape}, expected ({self.dimension},).")
        with self._lock:
            chunks, owners, matrix = self._chunks, self._documents, self._matrix
        if documents is not None:
            allowed = np.isin(owners, np.fromiter(documents, dtype=np.int64))
            chunks, matrix = chunks[allowed], matrix[allowed]
        similarities = matrix @ query
        # A stable sort on (-similarity, chunk) keeps ties in the same order every time.
        best = np.lexsort((chunks, -similarities))[:limit]
        return [(int(chunks[i]), float(similarities[i])) for i in best]

    def vectors_of(self, document_id: int) -> tuple[list[int], Vectors]:
        with self._lock:
            chunks, owners, matrix = self._chunks, self._documents, self._matrix
        own = owners == document_id
        return [int(i) for i in chunks[own]], matrix[own]

    def _set(self, chunks: NDArray[np.int64], documents: NDArray[np.int64], matrix: Vectors) -> None:
        self._chunks, self._documents, self._matrix = chunks, documents, matrix
