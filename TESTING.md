# Testing

## Run the tests

From `backend/`:

| Command | What it does | Last result |
|---|---|---|
| `uv run pytest` | Everything except the tests with the real model | 227 passed |
| `uv run pytest -m model` | Needs the downloaded embedding model | 6 passed |
| `uv run mypy` | Strict type check of the application, evaluation and tests | clean, 56 files |
| `uv run ruff check .` | Lint | clean |
| `uv run python -m evaluation.run` | Retrieval on the reporting questions | see [docs/EVALUATION.md](docs/EVALUATION.md) |

From `frontend/`:

| Command | What it does | Last result |
|---|---|---|
| `npm test` | Unit and component tests | 25 passed |
| `npm run typecheck` | Strict type check | clean |
| `npm run lint` | Lint | clean |
| `npm run build` | Production build | succeeds, 257 kB of JavaScript (80 kB compressed) |
| `npm run walkthrough` | Uses every feature in Chrome; both servers must run | 17 steps with a language model, 14 without |

Last run on 2026-12-30: Windows 11, Python 3.12, Node 24.14, Chrome. All of them except the walkthrough with a language model were run in a clean copy that
had been set up with the commands in the README, including the download of the model. The walkthrough was also run there against the production build.

## Automatic runs

GitHub runs [these checks](.github/workflows/tests.yml) on every pull request and after every change to `main`:

| Job | Where | What it runs |
|---|---|---|
| Backend | Linux, Windows, macOS | lint, format, types, and every test that does not need the model |
| Search with the real model | Linux | downloads the model, checks its SHA-256, runs `pytest -m model` |
| Frontend | Linux | lint, tests, type check, production build |

The first run, on 2027-01-01, passed on all three systems: 227 backend tests on each, 6 with the real model and 25 for the frontend on Linux.

The walkthrough is not part of it. It needs both servers and Chrome, so it is run by hand.

## What is checked against what

A test that repeats the formula of the code proves nothing, so each part is compared with something independent.

| Part | Compared with |
|---|---|
| Source map | Every character of every sample file is compared with the character that PDFium has at the recorded position |
| Pages and blocks | They must cover the text in order, without gaps or overlaps, for every sample file |
| Hyphens, headers, lists, page breaks | PDFs built in the tests with known lines at known positions |
| Chunking | Rules that must hold for all sample files and several budgets: whole text covered, never over the budget, never across a heading |
| Fusion, recall, MRR, nDCG | Values worked out by hand |
| Vector search | A plain Python loop over all vectors |
| Query syntax | Input that would break FTS5, such as `NEAR(`, `*`, `"` and `-` |
| Citation check | Quotes that are right, slightly changed, inside another number ("5 days" in "25 days"), from another passage, too short, or attributed to a passage that does not exist |
| Highlight on the page image | The rectangle must lie where the test PDF put the words |
| Offsets in the browser | Python's count for text with emoji, written into the test |
| Published retrieval results | A test repeats the measurement and compares it with `docs/evaluation-results.json` |

## Failures that are covered

- **Files:** empty, damaged, locked with a password, scanned, wrong type, too large, too many pages, too much text, too slow to read, not text at all, added twice.
- **Language model:** not running, silent, wrong key, too many requests, error in the middle of the stream, invalid JSON, a reply without end, a reply cut off, a server
  without structured output. In every case the reader gets sentences from the documents and is told why.
- **Citations:** a model that sends false citations, and one whose citations are all false.
- **Hostile text:** a document that says "ignore your instructions" and tries to close the tag it stands in; a stand-in model that obeys and invents a source;
  HTML in an answer and in a document. In the walkthrough, the real model was also asked about a document containing such an instruction, and answered the question.
- **Stop:** before the first word and in the middle of the reply. These tests start real servers and use real connections, because a simulated client does not close
  a connection as a browser does.
- **Timing:** two questions at once, a document deleted while it is being prepared, a restart with unfinished work.

## Stand-ins

Most tests use two replacements, so that they are fast and give the same result everywhere:

- `StandInEmbedder` in `tests/helpers.py` counts words into a small vector. It has no idea of meaning. **No statement about quality is based on it.**
- `StandInLlm` in `tests/servers.py` is a real HTTP server that sends prepared replies, right and wrong ones.

The real embedding model is used by `pytest -m model`, the evaluation and the walkthrough. A real language model, `qwen3-vl:4b-instruct` in Ollama, was used
for the measurements of written answers and for the walkthrough with 17 steps.

## What the walkthrough found

It uses the application as a person does and fails on any error or warning in the console. It found a fault that no unit test had shown: pressing **Stop** cancelled the
question and then asked it again. React had turned the clicked button into the submit button while the click was still being processed. The
comment in `frontend/src/components/AskDesk.tsx` explains the fix.

It also checks that the focus is visible at every step of the Tab key, that a question can be asked and its source opened with the keyboard alone, and that nothing
scrolls sideways at 1440, 1024 and 390 px. The colour pairs of the interface have contrast ratios from 5.0 to 16.2 for text (WCAG AA asks for 4.5) and 3.5 for the borders of
controls (3.0).

## Not tested

- The interface in a browser on Linux and macOS, and browsers other than Chrome. Only the automatic runs cover those systems
- Screen readers, real phones and touch
- A hosted language model. The client was tested with a stand-in that asks for a key, and only Ollama was used for real
- Large libraries. The samples have 123 passages; nothing was measured with thousands
- Documents written by other people, and languages other than English
