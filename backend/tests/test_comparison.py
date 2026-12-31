"""The marked words in a pair of sentences."""

import pytest

from app.core.comparison import _different_words


@pytest.mark.parametrize(
    ("left", "right", "removed", "added"),
    [
        ("The limit is 130 euros.", "The limit is 150 euros.", ["130"], ["150"]),
        ("Allowed after eight hours if the head agrees.", "Allowed after eight hours.", ["if the head agrees"], []),
        ("It costs 1,250.50 euros.", "It costs 1,250.75 euros.", ["1,250.50"], ["1,250.75"]),
        ("Use the TG-400 gauge.", "Use the TG-250 gauge.", ["TG-400"], ["TG-250"]),
        ("The same.", "The same.", [], []),
    ],
)
def test_only_what_differs_is_marked(left: str, right: str, removed: list[str], added: list[str]) -> None:
    left_marks, right_marks = _different_words(left, (0, len(left)), right, (0, len(right)))
    assert [left[a:b] for a, b in left_marks] == removed
    assert [right[a:b] for a, b in right_marks] == added
