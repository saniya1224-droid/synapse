# SYNAPSE

[![Tests](https://github.com/saniya1224-droid/synapse/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/saniya1224-droid/synapse/actions/workflows/tests.yml)

A reading room for company documents. Add PDF and text files, search them, and ask questions. Every sentence of an answer
points to the words it relies on, and one click opens the page there.

![An answer with two numbered notes, and the policy opened at the quoted sentence](docs/screenshots/answer.png)

## Why

Language models write convincing answers with sources that do not exist or say something else. SYNAPSE does not trust the
model with this. The model has to copy the words it relies on, and the program looks for them in the passage. What cannot be found is removed,
and you are told. If the documents do not answer the question, SYNAPSE says so.

## What it does

- **Reads PDF and TXT** and remembers where every character came from. Page headers go, words split at a line end are joined. Scans,
  locked, damaged and duplicate files are refused with the reason.
- **Finds passages** by their words (BM25), by meaning (a small model on your computer), or both, and shows why each result has its place.
- **Answers with checked notes**, if you connect a language model. Without one you get the closest sentences, and they are labelled as that.
- **Declines** when the documents do not deal with the question.
- **Summarises** a document and **compares** two versions section by section, always with references.
- **Keeps** collections, document details and earlier questions.

| | |
|---|---|
| ![Search results with passage, page, both ranks and the arithmetic](docs/screenshots/search.png) | ![Two versions of a travel policy with the changed words marked](docs/screenshots/compare.png) |
| Results show both ranks and how they were joined | Two versions of a policy, sentence by sentence |
| ![The original PDF page with the quoted sentence marked](docs/screenshots/original-page.png) | ![A question that the documents do not answer](docs/screenshots/declined.png) |
| The same passage on the original PDF page | A question the documents do not answer |

The company in the pictures, Tarnholt Instruments, does not exist. Its documents were written for this project.

## How well it finds things

On 36 questions about the sample documents:

| | recall@5 | MRR@10 |
|---|---|---|
| Words | 0.778 | 0.679 |
| Meaning | 0.944 | 0.811 |
| Both | 0.917 | 0.764 |

Joining both did **not** beat search by meaning alone here. [docs/EVALUATION.md](docs/EVALUATION.md) has all results, the
commands that produce them, and the reasons.

## Run it

You need [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/). It was built and checked with uv 0.12 and Node 24 on Windows 11. uv
downloads Python 3.12 if it is missing.

The commands are the same in PowerShell on Windows and in a shell on Linux or macOS. Use two terminals, both starting in this folder.

Terminal 1, the API. The third command downloads the embedding model once, about 67 MB from Hugging Face, into `backend/models/`:

```
cd backend
uv sync
uv run python -m scripts.download_model
uv run uvicorn app.main:app --host 127.0.0.1 --port 8104
```

Terminal 2, the interface:

```
cd frontend
npm ci
npm run dev
```

Then open <http://127.0.0.1:5104> and choose **Add sample documents**, or start a collection of your own. The API describes itself at
<http://127.0.0.1:8104/docs>.

### The embedding model

It is [Qdrant/bge-small-en-v1.5-onnx-Q](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q), a version of BAAI's `bge-small-en-v1.5` that runs on the
processor. The script takes one fixed revision and checks the files by SHA-256. Without internet access on the target computer, run the script somewhere
else and copy the folder `backend/models/`. Everything after the download works offline.

### Written answers (optional)

SYNAPSE speaks to any server with the OpenAI chat interface. With [Ollama](https://ollama.com/) running on your computer, copy `.env.example`
to `.env` in this folder and set:

```
SYNAPSE_LLM_BASE_URL=http://127.0.0.1:11434/v1
SYNAPSE_LLM_MODEL=qwen3-vl:4b-instruct
```

Use the name of a model you have (`ollama list`), then restart the API. This one was used for the measurements.

If the address is not on your computer, passages of your documents are sent there with every question. The interface says so next to the
button.

## Check it

```
cd backend
uv run pytest
uv run pytest -m model
uv run mypy
uv run ruff check .
uv run python -m evaluation.run
```

```
cd frontend
npm test
npm run typecheck
npm run lint
npm run build
```

With both servers running, `npm run walkthrough` uses every feature in Chrome, and `npm run screenshots` retakes the pictures above.

## Read more

- [ARCHITECTURE.md](ARCHITECTURE.md): how the parts fit together and why
- [TECHNICAL_NOTES.md](TECHNICAL_NOTES.md): the methods, each with the file that implements it
- [docs/EVALUATION.md](docs/EVALUATION.md): what was measured, and what came out
- [TESTING.md](TESTING.md): what is tested against what, and the latest results
- [LIMITATIONS.md](LIMITATIONS.md): what it cannot do, and what the checks do not prove
