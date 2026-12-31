"""Download the embedding model: `uv run python -m scripts.download_model`.

Two files, about 67 MB, from one fixed revision. Each is checked against a SHA-256 before it is put in place, so a
changed or damaged file is never loaded.
"""

import hashlib
import sys
from pathlib import Path

import httpx

from app.config import Settings

REPOSITORY = "Qdrant/bge-small-en-v1.5-onnx-Q"
REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
FILES = {
    "model_optimized.onnx": "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
}


def sha256_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download(name: str, expected: str, folder: Path) -> None:
    target = folder / name
    if target.exists() and sha256_of(target) == expected:
        print(f"{name}: already here")
        return
    partial = target.with_suffix(target.suffix + ".part")
    url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with partial.open("wb") as file:
            for block in response.iter_bytes(1 << 20):
                file.write(block)
    actual = sha256_of(partial)
    if actual != expected:
        partial.unlink()
        raise SystemExit(f"{name}: checksum does not match, so the file was deleted.\n  got {actual}")
    partial.replace(target)
    print(f"{name}: downloaded, {target.stat().st_size / 1e6:.1f} MB")


def main() -> None:
    folder = Settings().model_dir
    folder.mkdir(parents=True, exist_ok=True)
    print(f"{REPOSITORY} (MIT licence) into {folder}")
    try:
        for name, expected in FILES.items():
            download(name, expected, folder)
    except httpx.HTTPError as error:
        sys.exit(f"Download failed: {error}. Run the command again; finished files are kept.")


if __name__ == "__main__":
    main()
