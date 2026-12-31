"""Sentence vectors from a small model that runs on the CPU."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime
from numpy.typing import NDArray
from tokenizers import Padding, Tokenizer, Truncation

Vectors = NDArray[np.float32]


class ModelMissing(Exception):
    """The model files have not been downloaded."""


class Embedder(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def dimension(self) -> int: ...
    def count_tokens(self, text: str) -> int: ...
    def embed_passages(self, texts: Sequence[str]) -> Vectors: ...
    def embed_query(self, text: str) -> Vectors: ...


def normalised(vectors: Vectors) -> Vectors:
    lengths = np.linalg.norm(vectors, axis=-1, keepdims=True)
    result: Vectors = vectors / np.maximum(lengths, 1e-12)
    return result


def passage_text(title: str, heading: str, text: str) -> str:
    """What is embedded. A paragraph often leaves out the subject that its title and heading name."""
    return "\n".join(part for part in (title, heading, text) if part)


class OnnxEmbedder:
    """bge-small-en-v1.5. The vector is the output at the first token, scaled to length 1."""

    name = "bge-small-en-v1.5-onnx-Q"
    dimension = 384
    max_tokens = 512
    batch_size = 16
    # The authors trained queries, but not passages, with this sentence in front.
    query_prefix = "Represent this sentence for searching relevant passages: "

    def __init__(self, folder: Path) -> None:
        model, vocabulary = folder / "model_optimized.onnx", folder / "tokenizer.json"
        if not (model.is_file() and vocabulary.is_file()):
            raise ModelMissing(
                "The embedding model has not been downloaded. In the backend folder, run: "
                "uv run python -m scripts.download_model"
            )
        self._tokenizer = Tokenizer.from_file(str(vocabulary)).compile()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 4
        self._session = onnxruntime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False, padding=None, truncation=None))

    def embed_passages(self, texts: Sequence[str]) -> Vectors:
        vectors = np.empty((len(texts), self.dimension), dtype=np.float32)
        # Texts of similar length go together, so little time is spent on padding.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        for at in range(0, len(order), self.batch_size):
            batch = order[at : at + self.batch_size]
            vectors[batch] = self._run([texts[i] for i in batch])
        return vectors

    def embed_query(self, text: str) -> Vectors:
        vector: Vectors = self._run([self.query_prefix + text])[0]
        return vector

    def _run(self, texts: list[str]) -> Vectors:
        encoded = self._tokenizer.encode_batch(texts, padding=Padding(), truncation=Truncation(self.max_tokens))
        ids = np.array([item.ids for item in encoded], dtype=np.int64)
        mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self._session.run(["last_hidden_state"], inputs)[0]
        return normalised(np.asarray(hidden[:, 0], dtype=np.float32))
