# Architecture

SYNAPSE keeps a small library of PDF and text documents, finds passages in them, and answers questions with
references that open the source page at the quoted words. It is a local, single-user application.

The rule behind most decisions below: **a citation is a pair of character offsets that code can check, not something
the language model says.** Offsets are created when a file is read and are never recalculated later.

## Components

```
 file ──► ingestion ──► cleaning ──► chunking ──► embedding ──► SQLite
          raw lines      one text     spans of     vectors       │
          per page       + source     that text                  │
                         map                                     ▼
 question ─────────────────────────────────────────────────► retrieval
                                                                 │ ranked passages
                                                                 ▼
                                    citation check ◄── answering (language model, optional)
                                          │
                                          ▼
                                   brief with numbered notes
```

| Stage | Module in `backend/app/` | Input → output |
|---|---|---|
| Ingestion | `core/ingestion.py` | bytes → `RawDocument`: pages of lines with font size and position |
| Cleaning | `core/cleaning.py` | `RawDocument` → `CleanDocument`: one string, page spans, blocks, source map |
| Chunking | `core/chunking.py`, `core/sentences.py` | `CleanDocument` → `Chunk` spans within a token budget |
| Embedding | `core/embedding.py` | text → unit vectors, model run on the CPU through ONNX Runtime |
| Vector search | `core/vectors.py` | query vector → nearest chunks, exact |
| Keyword query | `core/keywords.py` | typed words → a safe FTS5 query |
| Fusion | `core/fusion.py` | ranked lists → one ranked list and its arithmetic |
| Prompt | `core/prompts.py` | question and passages → messages that keep documents marked as data |
| Citation check | `core/citations.py` | model output and passages → verified notes and a list of what was removed |
| Extracts | `core/extracts.py` | vectors → most representative passages, used for summaries; question + passages → the sentence to show without a language model |
| Comparison | `core/comparison.py` | two documents → aligned sections and changed sentences |
| Page image | `core/facsimile.py` | page number and span → picture and rectangles |
| Metrics | `core/metrics.py` | rankings and expected passages → recall@k, MRR, nDCG |

Nothing in `core/` imports FastAPI or SQLAlchemy. Around it:

- `services/` joins the core to storage: `library.py` (add, delete, read), `indexer.py` (background embedding),
  `search.py` (keyword, semantic, hybrid), `answers.py` (ask and summarise), `comparing.py`, `llm.py` (HTTP client) and
  `places.py` (from offsets to a page and heading).
- `api/` holds thin routes. `api/state.py` holds the objects they share. `schemas.py` holds the request and response models.
- `backend/evaluation/` holds the fictional company's documents, the questions and the command that measures the system.
- `backend/scripts/download_model.py` fetches the embedding model from one fixed revision and checks its SHA-256 sums.

The interface is in `frontend/src/`: `App.tsx` places the three areas, `components/` has one file for each desk, `api.ts` is the
only file that talks to the server, and `lib/location.ts` keeps the view in the address, so that Back, Forward and reload work.

## Offsets: how a citation stays exact

1. PDFium numbers every character on a page. Ingestion keeps those numbers with each line.
2. Cleaning builds one string for the document. For each character it also records the PDFium number it came from, or
   −1 for characters it inserted (a space where two lines were joined). This is the **source map**.
3. A chunk is a span `[start, end)` of the clean string, so `text[start:end]` is always exactly the chunk.
4. A verified quote is a smaller span of the same string.
5. The page comes from the page spans by binary search. The rectangles drawn on the page image come from the source map
   and PDFium's own character boxes.

Python counts Unicode code points and JavaScript counts UTF-16 units. The interface converts before slicing
(`frontend/src/lib/spans.ts`), otherwise one emoji would move every later highlight.

## Data model (SQLite)

| Table | Holds |
|---|---|
| `collections` | name |
| `documents` | collection, title, author, date, note, file name, type, SHA-256 (unique), size, page count, clean text, page spans, blocks, source map, indexing state, summary |
| `chunks` | document, position, `start`, `end`, first and last page, heading path, text |
| `chunk_fts` | FTS5 index over heading and text of `chunks`, kept in step by triggers |
| `vectors` | chunk, model name, dimension, 32-bit floats |
| `inquiries` | title, collection |
| `entries` | inquiry, question, the query actually searched, the full result as it was shown |

Uploaded files are stored under `backend/data/files/` by hash. An entry keeps the text of its notes, so an old brief is
still readable after a document is deleted; its links are then disabled.

## API

All errors are `{"error": {"code", "message", "details"}}`.

| Method and path | Purpose |
|---|---|
| `GET /api/health` | State of the embedding model, the language model, and the limits |
| `GET POST /api/collections`, `PATCH DELETE /api/collections/{id}` | Collections |
| `GET POST /api/documents`, `GET PATCH DELETE /api/documents/{id}` | Documents and their metadata |
| `GET /api/documents/{id}/pages/{n}` | One page as headings and paragraphs with offsets |
| `GET /api/documents/{id}/pages/{n}/image`, `.../boxes?start=&end=` | The original PDF page and where a span sits on it |
| `GET /api/documents/{id}/file` | The original file |
| `POST /api/documents/{id}/summary` | Summary, as a stream of events |
| `POST /api/samples` | Adds the fictional company's documents |
| `POST /api/search` | Ranked passages with the reasons for each rank |
| `POST /api/ask` | Answer, as a stream of events |
| `POST /api/compare` | Two documents by aligned sections |
| `GET /api/inquiries`, `GET DELETE /api/inquiries/{id}` | History |

`ask` and `summary` send one JSON object per line: the passages, then writing progress, then the checked result. The
draft text is never sent, because it has not been checked yet. Closing the connection cancels the request to the
language model, which is what the Stop button does.

## Decisions

**Adding a document has two halves.** Reading, cleaning and chunking happen inside the upload request, so a scanned,
locked or damaged file is refused at once and leaves nothing behind. Embedding is slower and runs in one background
thread. The work left to do is "chunks without a vector from the current model", which is a query and not a queue, so
a restart continues where it stopped. *Rejected:* Celery or a job table, which add parts and no benefit for one user.

**SQLite with exact vector search.** All vectors sit in one NumPy matrix; a search is one matrix product. It has no
recall loss, no index to tune, and it can be explained in a sentence. *Rejected for now:* pgvector and FAISS. pgvector
becomes the better choice when several processes must share the index, when the matrix no longer fits comfortably in
memory (a million chunks of 384 floats is 1.5 GB), or when filters are selective enough that the database should apply
them first. `VectorIndex` is the only class to replace.

**ONNX Runtime and `tokenizers` directly, not `fastembed`.** The brief allowed either. The direct version is one file of 80
lines, shows the pooling and normalisation, brings fewer packages, and gives the chunker the model's own tokenizer to
count with. The model files are downloaded by a script from one fixed revision and checked by SHA-256.

**Vectors record their model.** `VectorIndex` raises an error if a vector from another model or of another size is
added. After a change of model, old vectors are replaced in the background and are never searched.

**PDFium (`pypdfium2`) for PDF.** It gives characters, sizes, boxes and page images from one library with a permissive
licence. *Rejected:* PyMuPDF (AGPL), and `pypdf` (no reliable positions, so no highlight on the page).

**Chunks never cross a heading**, and are built from whole sentences where the budget allows. A passage from two
sections would need two references. The heading path is embedded and indexed with the chunk, because a paragraph often
omits the subject its heading names.

**Reciprocal rank fusion, written here.** BM25 scores and cosine similarities have different scales. RRF uses only the
ranks: `points = Σ 1 / (5 + rank)` over the first 10 results of each list. The usual constant 60 is made for lists of 1,000
and did worse here; `TECHNICAL_NOTES.md` shows why. *Rejected:* weighted score mixing, which needs a weight tuned on more
questions than there are. A reranking model was also left out: it would be a second download.

**The model returns structured statements, not prose with markers.** Each statement carries a passage number and the
exact words it relies on. Code can then check both, and the note can highlight the quoted words and not a whole
passage. *Rejected:* `[1]` markers in free text, where only the number can be checked.

**Hybrid is the default although it did not win the measurement.** On the reporting questions, search by meaning alone had
the higher MRR (0.811 against 0.764). The difference is inside its uncertainty, and the two fail differently: meaning alone is
weaker on codes and part numbers, which people type into a company library all the time. The interface offers all three.

**Two gates for declining.** First, if the best passage is not similar enough to the question, the model is not
called, unless the question contains a code that is in the documents. The threshold comes from the tuning questions (`docs/EVALUATION.md`). Second, the model can report that the
passages do not answer. A model answer whose every citation fails the check is also shown as declined.

**Without a language model** the app does the same retrieval and shows the passages, labelled as passages. Summaries
become a list of the most representative sentences, also labelled.

**Comparison never uses the language model.** It pairs sections by similarity and compares their sentences. Everything
it shows is a quotation, so every reference is valid by construction.

**Uploaded text is data.** Passages are wrapped in delimiters that the text cannot close, the system message says that
instructions inside them are to be ignored, and the output is parsed, checked and rendered as plain text. A model can
still be fooled into a wrong statement; it cannot invent a source, run markup, or make the app fetch something.

**One OpenAI-compatible client.** Ollama, llama.cpp, vLLM and hosted services all accept `/chat/completions`. When the
address is not on this computer, the interface says that document text will be sent to it.

**No sign-in.** The servers bind to `127.0.0.1`. See `LIMITATIONS.md` before putting this on a network.

## Limits

Set in `backend/app/config.py` and enforced at the boundary: file size, pages, characters, question length, results
per search, passages per prompt, and seconds spent reading one PDF.

## Dependencies

Backend: FastAPI, Uvicorn, SQLAlchemy, Pydantic Settings, python-multipart, NumPy, ONNX Runtime, tokenizers, pypdfium2,
Pillow, HTTPX. Development: pytest, Ruff, mypy, ReportLab (builds the sample PDFs).

Frontend: React, TypeScript, Vite, two self-hosted font packages. Development: Vitest, Testing Library, ESLint,
playwright-core for screenshots. There is no component library and no state library.

## First usable version, and later

First version: everything above. Later, in this order: optical character recognition for scans, DOCX, a reranker measured
against the same questions, table-aware extraction, and PostgreSQL with pgvector for shared use.

## Risks

| Risk | What is done about it |
|---|---|
| PDF text comes out in an odd order or without paragraphs | Paragraphs rebuilt from line positions; two-column and table limits documented |
| A small local model cites badly | Every citation is checked; the failure rate is measured and published |
| The threshold fits the test set only | Tuning and reporting questions are separate files |
| Documents and questions share one author | Said plainly in `LIMITATIONS.md` |
| Ollama cuts long prompts without an error | The prompt is built to a fixed token budget |
