"""Turn what a person typed into a safe FTS5 query."""

import re

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "me",
        "mean",
        "meaning",
        "means",
        "my",
        "of",
        "on",
        "or",
        "our",
        "should",
        "so",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    ]
)
PIECE = re.compile(r'"([^"]+)"|(\S+)')


def codes(query: str) -> list[str]:
    """Words that mix letters and digits, such as "E-502" or "SH40". They name one exact thing."""
    words = [phrase or word for phrase, word in PIECE.findall(query)]
    return [word for word in words if re.search(r"\d", word) and re.search(r"[^\W\d_]", word)]


def match_expression(query: str) -> str | None:
    """Words joined by OR, so that BM25 decides what matters. Text in double quotes stays together as a phrase.

    Every piece is quoted, which takes away the meaning of FTS5 operators such as NEAR, * and -. A code like "E-417"
    therefore becomes the phrase "e 417". Returns None when there is nothing to search for.
    """
    phrases = [" ".join(re.findall(r"\w+", phrase or word)) for phrase, word in PIECE.findall(query)]
    phrases = [phrase for phrase in phrases if phrase]
    useful = [phrase for phrase in phrases if phrase.lower() not in STOPWORDS] or phrases
    return " OR ".join(f'"{phrase}"' for phrase in dict.fromkeys(useful)) or None
