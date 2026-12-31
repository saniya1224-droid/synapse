# Evaluation

What was measured, how, and what came out, including what did not work well. All numbers come from the two commands below
and can be repeated. They were produced on 2026-12-30 on a Windows 11 laptop.

```
cd backend
uv run python -m evaluation.run --tune     # the questions used for choosing settings
uv run python -m evaluation.run            # the questions used for reporting, only with the final settings
```

`--answers --repeat 3` adds written answers and needs a language model. The reporting run writes
[evaluation-results.json](evaluation-results.json), and the test `uv run pytest -m model` checks that its retrieval numbers can be repeated.

## The material

- **Documents.** 15 documents of Tarnholt Instruments, a maker of tide gauges that does not exist: policies, manuals, a board report,
  an API guide, and two versions of the travel policy. 5,801 words, 123 passages, as 9 PDF and 6 TXT files. The sources are in
  `backend/evaluation/sources/`, and `backend/evaluation/build_corpus.py` turns them into the files.
- **Questions.** Each has the document and the exact words that answer it, so it is checked by the text and not by a passage number. Changing the
  passage size does not invalidate the questions.

| Set | Direct | Codes and numbers | Reworded | Needs several places | No answer, close to the subject | No answer, something else | Total |
|---|---|---|---|---|---|---|---|
| Tuning (`questions_tune.json`) | 5 | 3 | 7 | 3 | 6 | 4 | 28 |
| Reporting (`questions_report.json`) | 10 | 6 | 16 | 4 | 9 | 5 | 50 |

A reworded question avoids the words of the document: "Seaweed and mussels have grown over the underwater sensor" for a section on
cleaning.

A passage counts as relevant when it contains the whole quotation that answers the question.

## Retrieval

Reporting questions, the 36 that have an answer:

| | recall@1 | recall@3 | recall@5 | recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|
| Words (BM25) | 0.556 | 0.722 | 0.778 | 0.833 | 0.679 | 0.715 |
| Meaning (vectors) | **0.681** | 0.861 | **0.944** | **1.000** | **0.811** | **0.858** |
| Both (fusion) | 0.583 | **0.889** | 0.917 | 0.972 | 0.764 | 0.813 |

MRR@10 by kind of question:

| | Words | Meaning | Both |
|---|---|---|---|
| Direct (10) | 0.810 | **0.883** | 0.833 |
| Codes and numbers (6) | **1.000** | 0.767 | **1.000** |
| Reworded (16) | 0.397 | **0.766** | 0.574 |
| Several places (4) | **1.000** | 0.875 | **1.000** |

Difference in MRR@10, with a 95 % interval from resampling the questions 10,000 times:

- both − words: +0.085 [+0.022, +0.152]
- both − meaning: −0.047 [−0.156, +0.061]

### What this says

**Hybrid search did not win.** It is better than search by words, and the interval leaves little doubt about that. It is not better than search by meaning. The
measured difference goes the other way, and the interval includes zero.

The reason can be seen in the kinds of question. When a question avoids the words of the document, the list by words is mostly
noise, and fusion gives that noise the same weight as the good list. In 11 of the 36 questions hybrid ranked the evidence lower than the better of
the two methods; 8 of those are reworded questions. For R24, "How do I stop a gauge being ruined in a thunderstorm?", the
passage falls from 5th to 10th place, and for R27, about money back when the online service was down, from 9th place to outside the first ten.

SYNAPSE still uses hybrid as the default, because meaning alone put the right passage lower for codes and part numbers, and people look those up
all the time. That is a judgement and not a result. This set has 16 reworded questions and only 6 with codes; with another mixture the average
would change. The interface lets the reader choose, and shows how each method ranked every result.

## Settings chosen on the tuning questions

**Fusion.** The constant k and the number of results taken from each list, by MRR@10 on 18 questions:

| k | 10 results | 20 results | 50 results |
|---|---|---|---|
| 5 | **0.745** | 0.710 | 0.707 |
| 10 | 0.708 | 0.692 | 0.686 |
| 20 | 0.708 | 0.690 | 0.677 |
| 60 | 0.708 | 0.690 | 0.671 |

`TECHNICAL_NOTES.md`, section 6, explains why a small k fits short lists. On the tuning questions hybrid was also slightly behind search by meaning (0.745 against
0.772).

**Passage size.** 140, 220 and 320 tokens gave the same result (0.745), 80 tokens a lower one (0.704). Nearly all sections in the
samples are shorter than 140 tokens, so this set cannot tell the larger sizes apart. 220 was kept.

**Similarity threshold.** The question is declined without asking the language model when its best passage is below the threshold. For every possible value,
the command computes the share of answerable questions that pass and the share of unanswerable ones that are stopped, and takes the value with the best average
of the two (balanced accuracy). The best value lies between 0.540, "Who is the security officer?", which has no answer, and 0.558, "Which part has the
number AN-15?", which has one. The middle is **0.549**.

| Threshold | Answerable that pass | Unanswerable stopped |
|---|---|---|
| 0.450 | 18 of 18 | 0 of 10 |
| **0.549** | **18 of 18** | **5 of 10** |
| 0.600 | 16 of 18 | 5 of 10 |
| 0.700 | 10 of 18 | 8 of 10 |

No threshold separates the two groups. "Which database does HarbourLink use to store readings?" has no answer in the documents and reaches 0.781, more than
most questions that have one. Similarity says what a passage is about, not whether it answers.

**On the reporting questions**, the threshold stopped 4 of 5 questions about something else, **0 of 9** close to the subject, and wrongly 2 of 36 that have an
answer:

- R12, "What is E-502?", 0.511. A section has that title, but a bare code means little to the embedding model. After seeing this, a rule was added: a
  code in the question that occurs in the documents opens the gate. R12 passes now. Because a reporting question led to the rule, this is a repair and not
  independent evidence that the rule works.
- R18, "Could I spend a month working from my sister's flat in Spain?", 0.541. It stays wrong.

## Sentences shown without a language model

Without a language model the app shows one sentence from each of the six passages. This counts, for every passage that holds the evidence,
whether the sentence shown is the evidence. The same two commands print it.

| Sentence compared with the question | Tuning | Reporting |
|---|---|---|
| by itself | 14 of 17 | 23 of 38 |
| under its title and headings | 15 of 17 | 26 of 38 |
| **sum of both (used)** | **17 of 17** | **26 of 38** |

The first way was used until 2026-12-31. It showed the wrong sentence for the example question on the page: "Up to six unused days may be carried into
the next year" does not say that it is about leave. The sum was chosen on the tuning questions. On the reporting questions it is a little better
than the first way and no better than the second, so the perfect tuning result was partly luck with 17 cases.

**In about one passage in three the wrong sentence is shown.** The right one is close by, and a click opens the page there. A written
answer needs a language model.

## Written answers

Model: `qwen3-vl:4b-instruct` through Ollama, on this computer. Every question was asked three times, because the tags in the prompt have a random name and answers
can vary.

| | Tuning | Reporting |
|---|---|---|
| Answerable questions answered | 48 of 54 | 87 of 108 |
| … with every expected fact | 42 of 54 | 84 of 108 |
| Unanswerable questions declined | 30 of 30 | 42 of 42 |
| … before the model was asked | 15 | 12 |
| Citations that passed the check | 60 of 60 | 96 of 96 |
| Statements with a warning about a figure | 0 | 6 |
| Median time for an answer | 1.4 s | 1.8 s |

"Every expected fact" is checked by looking for words and figures listed with each question. It cannot see an additional false statement.

### What this says

- **The model never answered a question that has no answer.** That is worth more here than answering everything.
- **It is too careful.** 21 of the 108 answers were refusals of questions that the documents answer, all of them for seven reworded questions. One of the seven was stopped by the threshold. For
  the other six the model said that the passages do not answer. For R27 the right passage was not among the six it was given, and for R24 neither; for the
  others it was there and the model did not recognise it.
- **It can leave something out.** R19 asks what happens to holiday that was not taken. The answers say that it can be carried over until 31 March, and leave out that this is
  limited to six days.
- **It can be wrong with a real quotation.** T15 asks who approves a purchase of 7,000 euros. The model picked the wrong line of the list and quoted it exactly. The
  citation check cannot see this.
- **The six warnings about figures** are two sentences on R35, in each of three passes. That question names a purchase of 20,000 euros, and the answer repeats the figure,
  which is not in the document. The warning is literally true and not a mistake of the model. It was kept, because a figure from the question can also be a false
  assumption.
- **Every citation passed.** With this model and its structured output, the check had nothing to remove. That it does remove what is wrong is shown by the tests, which use a stand-in
  that sends false citations on purpose.

## Changes made to the questions

Two labels were corrected before the final runs: T20 asked for something the documents do answer although it was marked as unanswerable, and was replaced; the expected words
of T07 and R21 were widened to accept an equally correct phrase. Both changes were made before the answers to the reporting questions had been seen.

## What this evaluation cannot show

The documents and the questions have the same author, the set is small, and the documents are tidy. The numbers compare the methods with each other on this material. They do
not predict how well SYNAPSE works on somebody else's documents.
