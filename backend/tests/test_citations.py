import pytest

from app.core.citations import CheckedAnswer, DraftCitation, DraftStatement, check_answer, find_quote

LEAVE = "Every full-time employee has 27 days of paid annual leave a year. Unused days expire on 31 March."
TRAVEL = (
    "Using your own car is repaid at 0.38 euros a kilometre. The traveller’s limit – 150 euros – includes breakfast."
)


def check(text: str, *citations: tuple[int, str]) -> CheckedAnswer:
    return check_answer([DraftStatement(text, [DraftCitation(*c) for c in citations])], [LEAVE, TRAVEL])


def test_a_good_citation_points_at_the_quoted_words() -> None:
    answer = check("You get 27 days.", (1, "27 days of paid annual leave"))
    (note,) = answer.notes
    assert (LEAVE, TRAVEL)[note.passage][note.start : note.end] == "27 days of paid annual leave"
    assert answer.statements[0].notes == [1]
    assert answer.statements[0].caution == ""
    assert answer.removed == []


@pytest.mark.parametrize(
    ("citation", "reason"),
    [
        ((3, "27 days of paid annual leave"), "not among the 2 passages"),
        ((0, "27 days of paid annual leave"), "not among the 2 passages"),
        ((2, "27 days of paid annual leave"), "not in passage 2"),  # right words, wrong passage
        ((1, "25 days of paid annual leave"), "not in passage 1"),  # one wrong digit
        ((1, "employees receive 27 days off"), "not in passage 1"),  # reworded
        ((1, "a year"), "too short"),
        ((1, ""), "too short"),
    ],
)
def test_a_bad_citation_is_removed_and_explained(citation: tuple[int, str], reason: str) -> None:
    answer = check("You get 27 days.", citation)
    assert answer.statements == []
    assert answer.notes == []
    assert reason in answer.removed[0].reason


def test_a_statement_keeps_its_good_citation_and_loses_the_bad_one() -> None:
    answer = check("You get 27 days.", (1, "27 days of paid annual leave"), (2, "invented words right here"))
    assert answer.statements[0].notes == [1]
    assert len(answer.removed) == 1


def test_a_statement_without_a_source_is_not_shown() -> None:
    answer = check("The office has a swimming pool.")
    assert answer.statements == []
    assert "No source" in answer.removed[0].reason


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        ("the traveller's limit - 150 euros - includes breakfast", True),  # other quotes and dashes
        ("USING YOUR   OWN\ncar", True),  # case and spacing
        ("“Using your own car is repaid.”", True),  # its own quotation marks and final stop
        ("0.38 euros a kilometre.", True),
        ("8 euros a kilometre", False),  # inside a number
        ("50 euros", False),  # inside "150 euros"
        ("sing your own car", False),  # inside a word
        ("...", False),
    ],
)
def test_quotes(quote: str, found: bool) -> None:
    assert (find_quote(quote, TRAVEL) is not None) is found


def test_a_quote_with_characters_that_change_length() -> None:
    """ "ß" becomes two characters when case is ignored, and "…" becomes three. The span must still be right."""
    passage = "Die Straße … ist gesperrt und bleibt es bis Mai."
    span = find_quote("ist GESPERRT und bleibt", passage)
    assert span is not None
    assert passage[span[0] : span[1]] == "ist gesperrt und bleibt"
    span = find_quote("Die STRASSE ... ist", passage)
    assert span is not None
    assert passage[span[0] : span[1]] == "Die Straße … ist"


def test_the_same_note_is_used_twice() -> None:
    quote = [DraftCitation(1, "27 days of paid annual leave")]
    answer = check_answer([DraftStatement("One.", quote), DraftStatement("Two.", quote)], [LEAVE])
    assert len(answer.notes) == 1
    assert [statement.notes for statement in answer.statements] == [[1], [1]]


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("You get 27 days until 31 March.", ""),
        ("You get 28 days.", "28"),
        ("You get twenty-seven days.", ""),  # words are not checked, only digits
        ("The car rate is 0.38.", "0.38"),  # true, but not in the passage that is cited
    ],
)
def test_figures_are_compared_with_the_passage(text: str, missing: str) -> None:
    caution = check(text, (1, "27 days of paid annual leave")).statements[0].caution
    assert missing in caution
    assert bool(missing) == bool(caution)


def test_a_figure_written_as_a_word_in_the_source_counts() -> None:
    answer = check_answer(
        [DraftStatement("Up to 6 days carry over.", [DraftCitation(1, "up to six unused days")])],
        ["You may carry up to six unused days into the next year."],
    )
    assert answer.statements[0].caution == ""


def test_a_figure_is_shown_as_it_was_written() -> None:
    draft = [DraftStatement("Up to 20,000 euros.", [DraftCitation(1, "0.38 euros a kilometre")])]
    assert check_answer(draft, [TRAVEL]).statements[0].caution == (
        "The figure 20,000 does not appear in the cited passage."
    )


def test_a_year_from_the_title_is_not_a_mistake() -> None:
    draft = [DraftStatement("In 2026 the rate is 0.38 euros, not 0.99.", [DraftCitation(1, "0.38 euros a kilometre")])]
    assert "2026" in check_answer(draft, [TRAVEL]).statements[0].caution
    labelled = check_answer(draft, [TRAVEL], ["Travel Policy 2026"]).statements[0]
    assert labelled.caution == "The figure 0.99 does not appear in the cited passage."
    # A quotation has to be in the passage, not in its label.
    quoted = [DraftStatement("It is a policy.", [DraftCitation(1, "Travel Policy 2026")])]
    assert check_answer(quoted, [TRAVEL], ["Travel Policy 2026"]).statements == []
