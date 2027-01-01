# Limitations

## What the checks do not prove

- **A verified citation is not a verified answer.** The check proves that the quoted words are in the document. Whether the
  statement follows from them is left to the reader. In the tuning run the test model misread a list of approval limits and
  quoted it correctly, three times out of three.
- The threshold on similarity stops questions about something else entirely. It does not stop questions that sound like the
  documents but are not answered in them. Those depend on the language model.
- Without a language model, the sentence picked from a passage is often not the one that answers the question: 12 of 38 were wrong on the
  reporting questions, although the passage held the answer. The app calls them sentences from the documents, not an answer.
- A document can try to give the language model orders. The attack in the tests cannot invent a source or run anything in the
  browser, but a model can still be persuaded to write something false next to a real quotation.

## What the evaluation does not show

- The 15 documents, 5,800 words in total, were written for this project by the same author as the questions. The company does not
  exist. Real documents are longer, less tidy and contradict each other more.
- There are 36 answerable reporting questions. The differences between the search methods are small compared with the uncertainty.
- One rule, the exception for codes, was added after a reporting question showed the fault. That question is no longer an
  independent test.
- Written answers were measured with one small local model, `qwen3-vl:4b-instruct`. Whether an answer is right is judged by
  looking for expected facts in it, which cannot see an additional false statement.
- Most sections in the samples are short, so the measurement says nothing about the best passage size for long sections.

## Reading files

- Scanned PDFs are refused, because there is no optical character recognition. When only some pages have no text, the document is
  accepted and its record lists those pages.
- Tables come out as lines of text. In two-column pages the order depends on the PDF.
- A PDF of one page keeps its header, because there is no second page to compare with.
- A line that is repeated at the same height next to the footer is taken for a part of the footer.
- Headings are recognised by size and weight in PDFs, and by Markdown marks, numbers, capitals or short lines in text files. Unusual
  layouts confuse this. The passages remain correct, but their heading path is then wrong.
- PDFs are read by PDFium inside the server process. The time is limited, but a file that crashes PDFium would crash the server. A
  service for strangers would need a separate process.
- Only PDF and TXT. No DOCX, HTML or email.
- The embedding model was trained on English.

## Search

- Vectors are searched exactly and kept in memory: about 1.5 KB for each passage. This is fine for tens of thousands of passages.
  `ARCHITECTURE.md` says when PostgreSQL with pgvector becomes the better choice.
- Stemming and the list of filler words are English.
- Changing a title computes the vectors of that document again, because the title is part of what was embedded.

## Answers

- A follow-up question is rewritten by the language model before the search. A small model sometimes leaves out what "it" refers to.
  The interface shows what was searched for.
- Answers can vary slightly between runs, even at temperature 0, because the tags around the passages have a random name.
- The size of a prompt is estimated with the tokenizer of the embedding model plus 35 percent. A model with a very different
  tokenizer could need a smaller `SYNAPSE_LLM_CONTEXT_TOKENS`.
- The minimum similarities for comparing documents were set by hand on one pair, the travel policies of 2024 and 2026. They were not
  measured on other documents.

## Running it

- There are no accounts. Everybody who can reach the API can read and delete everything, so it listens on `127.0.0.1` only. Do not put it on a
  network as it is.
- One process. Two API processes on the same data folder would each keep their own index.
- The tables are created on the first start. There are no migrations: a later version with other tables would need them.
- Developed and used on Windows 11 with Chrome. On Linux and macOS only the automatic tests have run, nobody has used it there. Other browsers, real phones and
  screen readers have not been tried.
