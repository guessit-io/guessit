#!/usr/bin/env python

import pytest
from rebulk.match import Match, Matches

from ...rules.processors import EquivalentHoles, StripSeparators


def _named_words(input_string: str, *names: str | None) -> Matches:
    """The matches of a file name whose words have the given names, a hole for ``None``."""
    matches = Matches(input_string=input_string)
    matches.markers.append(Match(0, len(input_string), name="path", marker=True, input_string=input_string))
    start = 0
    for word, name in zip(input_string.split("."), names, strict=True):
        if name:
            matches.append(Match(start, start + len(word), name=name, value=word, input_string=input_string))
        start += len(word) + 1
    return matches


def test_equivalent_holes_reads_each_value_a_constant_number_of_times(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = 0
    value = Match.value

    def counted(match: Match) -> object:
        nonlocal reads
        reads += 1
        return value.fget(match)  # type: ignore[attr-defined]

    def reads_of(count: int) -> int:
        nonlocal reads
        words = [f"{kind}{number}" for number in range(count) for kind in ("hole", "word")]
        matches = _named_words(".".join(words), *[None, "episode"] * count)
        reads = 0
        assert EquivalentHoles().when(matches, None) == []
        return reads

    monkeypatch.setattr(Match, "value", property(counted, value.fset))  # type: ignore[attr-defined]

    assert reads_of(200) < 2.5 * reads_of(100)


@pytest.mark.parametrize(
    ("input_string", "name", "expected"),
    [
        ("Some.x.SOME", "title", "Some"),
        ("SOME.x.some", "title", "some"),
        ("SOME.x.Some", "release_group", "SOME"),
    ],
)
def test_equivalent_hole_takes_the_name_and_the_casing(input_string: str, name: str, expected: str) -> None:
    matches = _named_words(input_string, name, "other", None)

    (hole,) = EquivalentHoles().when(matches, None)

    assert (hole.span, hole.name, hole.value, hole.tags) == ((6, 11), name, expected, ["equivalent"])
    assert matches.named(name)[0].value == expected


def test_equivalent_holes_leaves_the_other_texts_and_the_ignored_matches() -> None:
    matches = _named_words("Some.other.some", "title", "title", None)
    matches.named("title")[0].tags.append("equivalent-ignore")

    assert EquivalentHoles().when(matches, None) == []


def test_strip_separators() -> None:
    strip_separators = StripSeparators()

    matches = Matches()

    m = Match(3, 11, input_string="pre.ABCDEF.post")

    assert m.raw == ".ABCDEF."
    matches.append(m)

    returned_matches = strip_separators.when(matches, None)
    assert returned_matches == matches

    strip_separators.then(matches, returned_matches, None)

    assert m.raw == "ABCDEF"


def test_strip_separators_keep_acronyms() -> None:
    strip_separators = StripSeparators()

    matches = Matches()

    m = Match(0, 13, input_string=".S.H.I.E.L.D.")
    m2 = Match(0, 22, input_string=".Agent.Of.S.H.I.E.L.D.")

    assert m.raw == ".S.H.I.E.L.D."
    matches.append(m)
    matches.append(m2)

    returned_matches = strip_separators.when(matches, None)
    assert returned_matches == matches

    strip_separators.then(matches, returned_matches, None)

    assert m.raw == ".S.H.I.E.L.D."
    assert m2.raw == "Agent.Of.S.H.I.E.L.D."
