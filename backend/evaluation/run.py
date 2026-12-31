"""Measure the system: `uv run python -m evaluation.run`.

    (no option)   retrieval and the similarity threshold, on the reporting questions
    --tune        choose the threshold and compare settings, on the tuning questions only
    --answers     written answers by the configured language model, instead of retrieval; can be joined with --tune

The two sets of questions are in separate files. Nothing is ever chosen by looking at the reporting set.
"""

import argparse
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from app.config import Settings
from app.core.embedding import OnnxEmbedder
from app.core.extracts import candidates
from app.core.metrics import Hits, ndcg_at, recall_at, reciprocal_rank
from app.services.answers import ANSWER_PASSAGES
from app.services.search import Search
from evaluation.answering import report_answers
from evaluation.bench import Bench, Question, open_bench, read_questions

DEPTH = 10
MODES: tuple[Literal["keyword"], Literal["semantic"], Literal["hybrid"]] = ("keyword", "semantic", "hybrid")
RESULTS = Path(__file__).resolve().parents[2] / "docs" / "evaluation-results.json"

MEASURES: dict[str, Callable[[Hits, int], float]] = {
    "recall@1": lambda hits, n: recall_at(hits, n, 1),
    "recall@3": lambda hits, n: recall_at(hits, n, 3),
    "recall@5": lambda hits, n: recall_at(hits, n, 5),
    "recall@10": lambda hits, n: recall_at(hits, n, 10),
    "MRR@10": lambda hits, _: reciprocal_rank(hits),
    "nDCG@10": lambda hits, n: ndcg_at(hits, n, DEPTH),
}
SHORT = ("recall@5", "MRR@10", "nDCG@10")
Scores = dict[str, dict[str, list[float]]]  # mode, measure, one value per question


def score(bench: Bench, questions: Sequence[Question], search: Search | None = None) -> Scores:
    search = search or bench.search
    scores: Scores = {mode: {measure: [] for measure in MEASURES} for mode in MODES}
    for question in questions:
        for mode in MODES:
            ranking = [hit.chunk.id for hit in search.find(question.text, mode, DEPTH)]
            hits = bench.hits(question, ranking)
            for name, measure in MEASURES.items():
                scores[mode][name].append(measure(hits, len(question.evidence)))
    return scores


def difference(a: Sequence[float], b: Sequence[float], rounds: int = 10_000) -> tuple[float, float, float]:
    """Mean of a - b with a 95 % interval from resampling the questions (paired bootstrap)."""
    gaps = np.asarray(a) - np.asarray(b)
    picks = np.random.default_rng(0).integers(0, len(gaps), (rounds, len(gaps)))
    low, high = np.percentile(gaps[picks].mean(axis=1), [2.5, 97.5])
    return float(gaps.mean()), float(low), float(high)


def best_similarity(bench: Bench, question: Question) -> float:
    return bench.search.semantic(question.text, 1)[0][1]


@dataclass(frozen=True, slots=True)
class Gate:
    threshold: float
    answered: int  # answerable questions that pass, which is right
    answerable: int
    declined: int  # unanswerable questions that are stopped, which is right
    unanswerable: int

    @property
    def balanced_accuracy(self) -> float:
        return (self.answered / self.answerable + self.declined / self.unanswerable) / 2


def gate(threshold: float, answerable: Sequence[float], unanswerable: Sequence[float]) -> Gate:
    return Gate(
        threshold,
        sum(value >= threshold for value in answerable),
        len(answerable),
        sum(value < threshold for value in unanswerable),
        len(unanswerable),
    )


def choose_threshold(answerable: Sequence[float], unanswerable: Sequence[float]) -> list[Gate]:
    """Best balanced accuracy among thresholds that stop no answerable question; the first one is chosen.

    A question stopped here never reaches the language model, so a wrong stop cannot be repaired. A wrong pass can: the
    model may still decline. The chosen value lies halfway between the two similarities around the gap, not on either.
    """
    lowest = min(answerable)
    below = max((value for value in unanswerable if value < lowest), default=0.0)
    chosen = round((lowest + below) / 2, 3)
    return [gate(value, answerable, unanswerable) for value in (chosen, *np.arange(0.40, 0.76, 0.05).round(2).tolist())]


def table(rows: Sequence[Sequence[str]]) -> str:
    head, *body = rows
    return "\n".join("| " + " | ".join(row) + " |" for row in [head, ["---"] * len(head), *body])


def report_retrieval(scores: Scores, questions: Sequence[Question]) -> dict[str, Any]:
    print(f"\nRetrieval, {len(questions)} answerable questions\n")
    print(table([["", *MEASURES], *([mode, *(f"{np.mean(v):.3f}" for v in scores[mode].values())] for mode in MODES)]))

    kinds = list(dict.fromkeys(question.kind for question in questions))
    by_kind: dict[str, dict[str, float]] = {}
    for kind in kinds:
        own = [i for i, question in enumerate(questions) if question.kind == kind]
        by_kind[kind] = {mode: float(np.mean([scores[mode]["MRR@10"][i] for i in own])) for mode in MODES}
    print("\nMRR@10 by kind of question\n")
    counts = {kind: sum(question.kind == kind for question in questions) for kind in kinds}
    print(table([["", *MODES], *([f"{k} ({counts[k]})", *(f"{by_kind[k][m]:.3f}" for m in MODES)] for k in kinds)]))

    print("\nDifference in MRR@10, with a 95 % interval\n")
    gaps = {}
    for other in ("keyword", "semantic"):
        mean, low, high = difference(scores["hybrid"]["MRR@10"], scores[other]["MRR@10"])
        gaps[f"hybrid - {other}"] = {"mean": mean, "low": low, "high": high}
        print(f"hybrid - {other}: {mean:+.3f} [{low:+.3f}, {high:+.3f}]")

    print("\nQuestions where hybrid ranks the first evidence lower than the better single method")
    losses = []
    for i, question in enumerate(questions):
        ranks = {mode: scores[mode]["MRR@10"][i] for mode in MODES}
        if ranks["hybrid"] < max(ranks["keyword"], ranks["semantic"]):
            shown = {mode: round(1 / value) if value else None for mode, value in ranks.items()}
            losses.append({"id": question.id, "question": question.text, "rank": shown})
            print(f"  {question.id} {shown} {question.text}")
    return {
        "questions": len(questions),
        "overall": {mode: {name: float(np.mean(v)) for name, v in scores[mode].items()} for mode in MODES},
        "mrr_by_kind": by_kind,
        "difference_mrr": gaps,
        "hybrid_losses": losses,
    }


def report_extracts(bench: Bench, questions: Sequence[Question]) -> dict[str, Any]:
    """Without a language model one sentence of each passage is shown. Is it the one that answers the question?"""
    ways = ("alone", "with title and headings", "both (used)")
    right = dict.fromkeys(ways, 0)
    holding = 0
    missed: list[str] = []
    for question in questions:
        hits = bench.search.find(question.text, "hybrid", ANSWER_PASSAGES, None)
        passages = [(hit.document.title, hit.chunk.heading, hit.chunk.text) for hit in hits]
        evidence = bench.evidence_spans(question)
        for hit, found in zip(hits, candidates(bench.indexer.embedder, question.text, passages), strict=True):
            chunk = bench.passages[hit.chunk.id]
            inside = [
                span
                for span in evidence
                if span.document == chunk.document and chunk.start <= span.start and span.end <= chunk.end
            ]
            if not inside:
                continue
            holding += 1
            picks = (found.spans[int(found.alone.argmax())], found.spans[int(found.placed.argmax())], found.best)
            for way, (start, end) in zip(ways, picks, strict=True):
                # The evidence can stop before the full stop or run over two sentences, so an overlap counts.
                hit_it = any(chunk.start + start < span.end and span.start < chunk.start + end for span in inside)
                right[way] += hit_it
                if way == ways[-1] and not hit_it:
                    missed.append(question.id)
    print("\nThe sentence shown without a language model, in passages that hold the evidence\n")
    rows = [[way, f"{right[way]} of {holding}"] for way in ways]
    print(table([["compared with the question", "right sentence"], *rows]))
    print(f"\nWrong sentence: {', '.join(missed) or 'none'}")
    return {"passages_with_evidence": holding, "right": right, "wrong": missed}


def tune(embedder: OnnxEmbedder) -> None:
    questions = read_questions("tune")
    answerable = [question for question in questions if question.answerable]
    with open_bench(embedder) as bench:
        report_retrieval(score(bench, answerable), answerable)
        report_extracts(bench, answerable)
        values = {question.id: best_similarity(bench, question) for question in questions}
        print("\nFusion: the constant k, and how many results each list contributes\n")
        rows = [["k", "depth", "recall@5", "MRR@10", "nDCG@10"]]
        for k in (5, 10, 20, 60):
            for depth in (10, 20, 50):
                hybrid = score(bench, answerable, Search(bench.database, bench.indexer, k, depth))["hybrid"]
                rows.append([str(k), str(depth), *(f"{np.mean(hybrid[name]):.3f}" for name in SHORT)])
        print(table(rows))
    print("\nBest similarity per question")
    for question in sorted(questions, key=lambda q: values[q.id]):
        print(f"  {values[question.id]:.3f} {question.kind:18} {question.text}")
    gates = choose_threshold([values[q.id] for q in answerable], [values[q.id] for q in questions if not q.answerable])
    print("\nThreshold (the first row is the chosen one)\n")
    rows = [["threshold", "answerable kept", "unanswerable stopped", "balanced accuracy"]]
    for g in gates:
        kept, stopped = f"{g.answered}/{g.answerable}", f"{g.declined}/{g.unanswerable}"
        rows.append([f"{g.threshold:.3f}", kept, stopped, f"{g.balanced_accuracy:.3f}"])
    print(table(rows))

    print("\nPassage size, hybrid search\n")
    rows = [["tokens / overlap", "passages", "recall@5", "MRR@10", "nDCG@10"]]
    for tokens, overlap in ((80, 15), (140, 25), (220, 40), (320, 60)):
        with open_bench(embedder, chunk_tokens=tokens, chunk_overlap=overlap) as bench:
            hybrid = score(bench, answerable)["hybrid"]
            means = [f"{np.mean(hybrid[name]):.3f}" for name in SHORT]
            rows.append([f"{tokens} / {overlap}", str(len(bench.passages)), *means])
    print(table(rows))


def report(embedder: OnnxEmbedder) -> None:
    questions = read_questions("report")
    answerable = [question for question in questions if question.answerable]
    threshold = Settings().min_similarity
    results: dict[str, Any] = {
        "date": datetime.now(UTC).date().isoformat(),
        "embedding_model": embedder.name,
    }
    with open_bench(embedder) as bench:
        results["passages"] = len(bench.passages)
        covered = {question.id: bench.search.is_covered(question.text, threshold) for question in questions}
        results["retrieval"] = report_retrieval(score(bench, answerable), answerable)
        results["extracts"] = report_extracts(bench, answerable)
        values = {question.id: best_similarity(bench, question) for question in questions}
    by_code = [question.id for question in questions if values[question.id] < threshold and covered[question.id]]
    result = gate(threshold, [values[q.id] for q in answerable], [values[q.id] for q in questions if not q.answerable])
    print(f"\nSimilarity threshold {threshold} on the reporting questions")
    print(f"  answerable questions that pass: {result.answered}/{result.answerable}")
    for kind in ("unanswerable-near", "unanswerable-far"):
        own = [values[q.id] for q in questions if q.kind == kind]
        print(f"  {kind} stopped: {sum(value < threshold for value in own)}/{len(own)}")
    for question in answerable:
        if values[question.id] < threshold:
            print(f"  wrongly stopped: {question.id} {values[question.id]:.3f} {question.text}")
    print(f"  let through all the same, because of a code in the question: {', '.join(by_code) or 'none'}")
    results["threshold"] = {
        "value": threshold,
        "answerable_kept": [result.answered, result.answerable],
        "unanswerable_stopped": [result.declined, result.unanswerable],
        "let_through_by_code": by_code,
    }
    save(results)


def save(part: dict[str, Any]) -> None:
    """Retrieval and answers are measured by separate runs, so each replaces only its own part of the file."""
    results = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
    results.update(part)
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"\nWritten to {RESULTS}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tune", action="store_true")
    parser.add_argument("--answers", action="store_true")
    parser.add_argument("--repeat", type=int, default=1, help="with --answers: how often each question is asked")
    options = parser.parse_args()
    embedder = OnnxEmbedder(Settings().model_dir)
    if options.answers:
        with open_bench(embedder) as bench:
            answers = report_answers(bench, read_questions("tune" if options.tune else "report"), options.repeat)
        if not options.tune:
            save({"answers": answers})
    elif options.tune:
        tune(embedder)
    else:
        report(embedder)


if __name__ == "__main__":
    main()
