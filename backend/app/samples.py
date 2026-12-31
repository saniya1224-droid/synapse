"""The fictional company's documents, used by the evaluation and offered to a new user as something to try."""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Sample:
    path: Path
    title: str
    author: str
    written_on: date


def read_samples(folder: Path) -> list[Sample]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return [
        Sample(folder / item["file"], item["title"], item["author"], date.fromisoformat(item["date"]))
        for item in manifest
    ]
