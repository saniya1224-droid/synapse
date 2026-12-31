"""Settings, read from the environment or from `.env` in the project folder."""

import ipaddress
from functools import cached_property
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SYNAPSE_", env_file=BACKEND.parent / ".env", extra="ignore")

    data_dir: Path = BACKEND / "data"
    model_dir: Path = BACKEND / "models" / "bge-small-en-v1.5-onnx-Q"
    corpus_dir: Path = BACKEND / "evaluation" / "corpus"

    max_file_mb: int = Field(default=20, ge=1, le=200)
    max_pages: int = Field(default=400, ge=1)
    max_characters: int = Field(default=2_000_000, ge=1_000)
    read_seconds: float = Field(default=30, gt=0)

    chunk_tokens: int = Field(default=220, ge=40, le=500)
    chunk_overlap: int = Field(default=40, ge=0, le=200)

    # Chosen by `evaluation.run --tune`. See docs/EVALUATION.md before changing it.
    min_similarity: float = Field(default=0.549, ge=0, le=1)

    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout: float = Field(default=180, gt=0)
    llm_context_tokens: int = Field(default=4096, ge=2048)
    llm_answer_tokens: int = Field(default=900, ge=200)

    @field_validator("llm_base_url")
    @classmethod
    def _plain_http_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and (urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).hostname):
            raise ValueError("must look like http://127.0.0.1:11434/v1")
        return value

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'synapse.db').as_posix()}"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)

    @cached_property
    def llm_host(self) -> str:
        return urlsplit(self.llm_base_url).hostname or ""

    @property
    def llm_is_local(self) -> bool:
        """True only when the address is this computer. Another machine on the same network is not local."""
        if self.llm_host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.llm_host).is_loopback
        except ValueError:
            return False
