"""Ask the configured language model every question and score what comes back."""

import asyncio
import re
import time
from collections.abc import Sequence
from typing import Any

from app.config import Settings
from app.core.citations import NUMBER_WORDS
from app.schemas import Result
from app.services.answers import NOT_COVERED, Answers
from app.services.llm import LlmClient
from evaluation.bench import Bench, Question


def contains(text: str, expected: str) -> bool:
    """Whether an answer has the expected fact. "a|b" accepts either, and "three" accepts "3"."""
    choices = [
        choice for option in expected.split("|") for choice in (option, NUMBER_WORDS.get(option.lower(), option))
    ]
    return any(re.search(rf"(?<![\w.]){re.escape(choice)}(?!\w|\.\d)", text, re.IGNORECASE) for choice in choices)


async def _ask(bench: Bench, settings: Settings, questions: Sequence[Question]) -> list[tuple[Result, float]]:
    llm = LlmClient(settings)
    answers = Answers(bench.database, bench.library, bench.search, bench.indexer, llm, settings)
    results = []
    try:
        for question in questions:
            started = time.perf_counter()
            result = await answers.answer(question.text)
            if result.kind == "extracts":
                raise SystemExit(f"The language model failed on {question.id}: {result.message}")
            results.append((result, time.perf_counter() - started))
    finally:
        await llm.close()
    return results


def report_answers(bench: Bench, asked: Sequence[Question], repeat: int) -> dict[str, Any]:
    settings = Settings()
    if not settings.llm_configured:
        raise SystemExit("Set SYNAPSE_LLM_BASE_URL and SYNAPSE_LLM_MODEL first.")
    # The random tag in the prompt makes every run a little different, so one pass can mislead.
    questions = [question for question in asked for _ in range(repeat)]
    results = asyncio.run(_ask(bench, settings, questions))
    answered = correct = answerable = stopped = declined = unanswerable = valid = invalid = cautions = 0
    print(f"\nAnswers written by {settings.llm_model}, every question asked {repeat} times\n")
    for question, (result, _) in zip(questions, results, strict=True):
        text = " ".join(statement.text for statement in result.statements)
        valid += sum(len(statement.notes) for statement in result.statements)
        invalid += len(result.removed)
        cautions += sum(bool(statement.caution) for statement in result.statements)
        if question.answerable:
            answerable += 1
            answered += result.kind == "brief"
            right = result.kind == "brief" and all(contains(text, expected) for expected in question.expects)
            correct += right
            verdict = "right" if right else ("incomplete or wrong" if result.kind == "brief" else "declined")
        else:
            unanswerable += 1
            stopped += result.message == NOT_COVERED
            declined += result.kind == "declined"
            verdict = "answered, should decline" if result.kind == "brief" else "right"
        if verdict != "right":
            print(f"  {question.id} {question.kind}: {verdict}. {question.text}\n      {text or result.message}")
    seconds = sorted(duration for _, duration in results)
    print(f"\nanswerable:   {answered}/{answerable} answered, {correct}/{answerable} with every expected fact")
    print(f"unanswerable: {declined}/{unanswerable} declined, {stopped} of them before the model was asked")
    print(f"citations:    {valid}/{valid + invalid} passed the check; {cautions} statements with a doubtful figure")
    print(f"time:         median {seconds[len(seconds) // 2]:.1f} s, longest {seconds[-1]:.1f} s")
    return {
        "model": settings.llm_model,
        "repeat": repeat,
        "answerable": {"questions": answerable, "answered": answered, "with_expected_facts": correct},
        "unanswerable": {"questions": unanswerable, "declined": declined, "declined_before_model": stopped},
        "citations": {"checked": valid + invalid, "valid": valid},
        "statements_with_doubtful_figure": cautions,
        "median_seconds": round(seconds[len(seconds) // 2], 1),
    }
