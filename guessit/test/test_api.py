#!/usr/bin/env python
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pytest_mock import MockerFixture
from rebulk import Rebulk

from .. import api
from ..api import GuessitException, default_api, guessit, properties, suggested_expected
from ..options import ConfigurationException
from ..rules import rebulk_builder

__location__ = os.path.realpath(os.path.join(os.getcwd(), os.path.dirname(__file__)))


def test_default() -> None:
    ret = guessit("Fear.and.Loathing.in.Las.Vegas.FRENCH.ENGLISH.720p.HDDVD.DTS.x264-ESiR.mkv")
    assert ret
    assert "title" in ret


def test_forced_unicode() -> None:
    ret = guessit("Fear.and.Loathing.in.Las.Vegas.FRENCH.ENGLISH.720p.HDDVD.DTS.x264-ESiR.mkv")
    assert ret
    assert "title" in ret
    assert isinstance(ret["title"], str)


def test_forced_binary() -> None:
    ret = guessit(b"Fear.and.Loathing.in.Las.Vegas.FRENCH.ENGLISH.720p.HDDVD.DTS.x264-ESiR.mkv")
    assert ret
    assert "title" in ret
    assert isinstance(ret["title"], bytes)


def test_pathlike_object() -> None:
    path = Path("Fear.and.Loathing.in.Las.Vegas.FRENCH.ENGLISH.720p.HDDVD.DTS.x264-ESiR.mkv")
    ret = guessit(path)
    assert ret
    assert "title" in ret


def test_none_input() -> None:
    with pytest.raises(TypeError) as excinfo:
        guessit(None)  # type: ignore[arg-type]
    assert "None" in str(excinfo.value)


def test_unicode_japanese() -> None:
    ret = guessit("[阿维达].Avida.2006.FRENCH.DVDRiP.XViD-PROD.avi")
    assert ret
    assert "title" in ret


def test_unicode_japanese_options() -> None:
    ret = guessit("[阿维达].Avida.2006.FRENCH.DVDRiP.XViD-PROD.avi", options={"expected_title": ["阿维达"]})
    assert ret
    assert "title" in ret
    assert ret["title"] == "阿维达"


def test_forced_unicode_japanese_options() -> None:
    ret = guessit("[阿维达].Avida.2006.FRENCH.DVDRiP.XViD-PROD.avi", options={"expected_title": ["阿维达"]})
    assert ret
    assert "title" in ret
    assert ret["title"] == "阿维达"


def test_website_requires_domain_extension() -> None:
    assert "website" not in guessit("Movie.2010.www.example.-GRP.avi")
    assert guessit("Movie.2010.www.example.org-GRP.avi")["website"] == "www.example.org"


def test_properties() -> None:
    props = properties()
    assert "video_codec" in props


def test_public_api_is_exported_from_the_package() -> None:
    import guessit as pkg

    expected = {
        "GUESSIT_SCHEMA",
        "ConfigurationException",
        "GuessItApi",
        "Size",
        "guessit",
        "properties",
        "suggested_expected",
    }
    assert expected <= set(pkg.__all__)
    for name in expected:
        assert hasattr(pkg, name), f"guessit.{name} is not exported"


def test_import_leaves_rebulk_match_unchanged() -> None:
    # Start with a fresh interpreter since the test suite already imports guessit.
    script = """
from rebulk.match import Match

before = vars(Match).copy()
import guessit
assert vars(Match) == before
"""
    subprocess.run([sys.executable, "-c", script], check=True)


def test_list_value_not_mutated_between_guesses() -> None:
    # Regression for #822: a config pattern with a list value (compound edition)
    # used to be aliased into the result and mutated in place, leaking state into
    # later guesses. Parsing a variant that adds another edition must not pollute
    # the shared value.
    assert guessit("ultimate collector edition")["edition"] == ["Ultimate", "Collector"]
    assert guessit("ultimate collectors edition dc")["edition"] == ["Ultimate", "Collector", "Director's Cut"]
    assert guessit("ultimate collector edition")["edition"] == ["Ultimate", "Collector"]


def test_title_rule_tags_not_mutated_between_guesses() -> None:
    """
    The tags TitleFromPosition puts on the title hole must be a copy of the rule's own list.

    The rule instance lives in the cached rebulk and is shared by every guessit() call. When the
    hole aliases ``match_tags`` instead of copying it, ``PreferTitleWithYear`` (which appends
    ``equivalent-ignore`` to the title matches it demotes) extends that shared list in place, so
    it grows at every parse and every later title is born already tagged ``equivalent-ignore`` --
    a tag the processors act upon. A yaml corpus entry cannot catch this: each entry parses a
    single string, while the leak only shows up on the parses that follow.
    """
    from ..rules.properties.title import TitleFromPosition

    api.reset()
    options = {"excludes": ["alternative_title"]}
    for _ in range(3):
        assert guessit("Movies/Foo (2019)/Foo.2019.1080p.BluRay.x264-GRP.mkv", options)["title"] == "Foo"

    assert default_api.rebulk is not None
    title_rule = next(
        rule
        for rule in default_api.rebulk.effective_rules(default_api.effective_options)
        if isinstance(rule, TitleFromPosition)
    )
    assert title_rule.match_tags == ["title"]
    api.reset()


def test_exception() -> None:
    with pytest.raises(GuessitException) as excinfo:
        guessit(object())  # type: ignore[arg-type]
    assert "An internal error has occurred in guessit" in str(excinfo.value)
    assert "Guessit Exception Report" in str(excinfo.value)
    assert "Please report at https://github.com/guessit-io/guessit/issues" in str(excinfo.value)


@pytest.mark.parametrize("option", ["expected_title", "expected_group"])
@pytest.mark.parametrize("value", ["re:ze(ro", "re:a{99999999999}"])
def test_invalid_expected_regex(option: str, value: str) -> None:
    with pytest.raises(ConfigurationException) as excinfo:
        guessit("x s01e01.mkv", {option: [value]})
    assert option in str(excinfo.value)
    assert value in str(excinfo.value)


def test_expected_title_starting_with_regex_prefix() -> None:
    assert guessit("Re:Zero.S01E01.mkv", {"expected_title": ["re:re:zero"]})["title"] == "Re:Zero"


def test_suggested_expected() -> None:
    with open(os.path.join(__location__, "suggested.json"), encoding="utf-8") as f:
        content = json.load(f)
    actual = suggested_expected(content["titles"])
    assert actual == content["suggested"]


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"output_input_string": True}, ["The 100", "Open Season 2", "11.22.63"]),
        ({"excludes": ["type"]}, ["The 100", "Open Season 2", "11.22.63"]),
        ({"output_input_string": True, "excludes": ["type"]}, ["The 100", "Open Season 2", "11.22.63"]),
        ({"includes": ["title"]}, []),
        ({"includes": ["title", "season", "episode"]}, ["The 100", "Open Season 2", "11.22.63"]),
        ({"excludes": ["title"]}, ["Normal Movie Title", "The 100", "Open Season 2", "11.22.63"]),
    ],
)
def test_suggested_expected_ignores_type_and_input_string_keys(options: dict[str, Any], expected: list[str]) -> None:
    titles = ["Normal Movie Title", "The 100", "Open Season 2", "11.22.63"]
    assert suggested_expected(titles, options) == expected


def test_suggested_expected_with_output_input_string_in_config_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "guessit.options.json").write_text(json.dumps({"output_input_string": True}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    custom_api = api.GuessItApi()
    assert custom_api.suggested_expected(["Normal Movie Title", "The 100"]) == ["The 100"]


def test_should_rebuild_rebulk_on_advanced_config_change(mocker: MockerFixture) -> None:
    api.reset()
    rebulk_builder_spy = mocker.spy(api, "rebulk_builder")

    string = "some.movie.trfr.mkv"

    result1 = default_api.guessit(string)

    assert result1.get("title") == "some movie trfr"
    assert "subtitle_language" not in result1

    rebulk_builder_spy.assert_called_once_with(mocker.ANY)
    rebulk_builder_spy.reset_mock()

    result2 = default_api.guessit(string, {"advanced_config": {"language": {"subtitle_prefixes": ["tr"]}}})

    assert result2.get("title") == "some movie"
    assert str(result2.get("subtitle_language")) == "fr"

    rebulk_builder_spy.assert_called_once_with(mocker.ANY)
    rebulk_builder_spy.reset_mock()


def test_should_not_rebuild_rebulk_on_same_advanced_config(mocker: MockerFixture) -> None:
    api.reset()
    rebulk_builder_spy = mocker.spy(api, "rebulk_builder")

    string = "some.movie.subfr.mkv"

    result1 = default_api.guessit(string)

    assert result1.get("title") == "some movie"
    assert str(result1.get("subtitle_language")) == "fr"

    rebulk_builder_spy.assert_called_once_with(mocker.ANY)
    rebulk_builder_spy.reset_mock()

    result2 = default_api.guessit(string)

    assert result2.get("title") == "some movie"
    assert str(result2.get("subtitle_language")) == "fr"

    assert rebulk_builder_spy.call_count == 0
    rebulk_builder_spy.reset_mock()


def _mood_builder(config: dict[str, Any]) -> Rebulk:
    mood = Rebulk().string("Pilot", name="mood", value="Hopeful")
    return rebulk_builder(config).rebulk(mood)


def test_configure_with_a_rules_builder_after_a_first_call_uses_it() -> None:
    custom_api = api.GuessItApi()
    builds: list[dict[str, Any]] = []

    def builder(config: dict[str, Any]) -> Rebulk:
        builds.append(config)
        return _mood_builder(config)

    options = {"no_user_config": True}
    custom_api.guessit("Show.Pilot.mkv", options)
    custom_api.configure(options, rules_builder=builder)
    assert len(builds) == 1
    assert custom_api.guessit("Show.Pilot.mkv", {**options, "show_property": "mood"})["mood"] == "Hopeful"

    advanced = {**options, "advanced_config": {"language": {"subtitle_prefixes": ["tr"]}}}
    custom_api.guessit("Show.Pilot.mkv", advanced)
    assert len(builds) == 2
    assert custom_api.guessit("Show.Pilot.mkv", {**advanced, "show_property": "mood"})["mood"] == "Hopeful"
    assert len(builds) == 2


def test_reset_clears_a_rules_builder_given_to_configure() -> None:
    custom_api = api.GuessItApi()
    options = {"no_user_config": True}
    custom_api.configure(options, rules_builder=_mood_builder)
    assert custom_api.guessit("Show.Pilot.mkv", {**options, "show_property": "mood"})["mood"] == "Hopeful"

    custom_api.reset()
    with pytest.raises(ConfigurationException, match="unknown property: 'mood'"):
        custom_api.guessit("Show.Pilot.mkv", {**options, "show_property": "mood"})


def test_same_rules_builder_given_twice_builds_rules_once() -> None:
    custom_api = api.GuessItApi()
    builds: list[dict[str, Any]] = []

    def builder(config: dict[str, Any]) -> Rebulk:
        builds.append(config)
        return _mood_builder(config)

    options = {"no_user_config": True}
    custom_api.configure(options, rules_builder=builder)
    custom_api.configure(options, rules_builder=builder)
    assert len(builds) == 1


def test_split_words_backward_compatible() -> None:
    from ..rules.properties.episodes import _split_words

    # A flat list of strings stays valid: every word is word-first, none number-first.
    assert _split_words(["season", "saison"]) == (["season", "saison"], [])

    # Object entries carry an optional numfirst flag.
    words, numfirst = _split_words([{"value": "temporada", "numfirst": True}, {"value": "season"}])
    assert words == ["temporada", "season"]
    assert numfirst == ["temporada"]

    # Mixed list, as produced when a user's string list is merged into the default objects.
    words, numfirst = _split_words([{"value": "сезон", "numfirst": True}, "kausi"])
    assert words == ["сезон", "kausi"]
    assert numfirst == ["сезон"]


def test_episode_words_accept_legacy_string_list() -> None:
    api.reset()
    # A user config may still provide season_words as a plain list of strings; it is
    # merged into the object-based default config and must keep working end to end.
    config = {"advanced_config": {"episodes": {"season_words": ["kausi"]}}}
    assert guessit("Sarja Kausi 2", config).get("season") == 2
    assert guessit("Vikings 3 Temporada 720p", config).get("season") == 3
    api.reset()


def test_title_articles_overridable() -> None:
    api.reset()
    # A lone-article title swallows the following property word only for words in
    # advanced_config.title.articles. "das" is not a default article, so adding it
    # via config must make it behave like "the".
    assert guessit("Das.Collector.2009.mkv").get("title") == "Das"
    config = {"advanced_config": {"title": {"articles": ["das"]}}}
    assert guessit("Das.Collector.2009.mkv", config).get("title") == "Das Collector"
    api.reset()


def test_title_stop_words_overridable() -> None:
    api.reset()
    # A trailing Title-Case country is kept in the title when cropping it would leave
    # the title ending on a stop-word. "beyond" is not a default stop-word, so the
    # country is dropped by default and kept once it is added via config.
    default = guessit("Life.Beyond.Us.1080p.mkv")
    assert default.get("title") == "Life Beyond"
    assert str(default.get("country")) == "US"
    config = {"advanced_config": {"title": {"title_stop_words": ["beyond"]}}}
    overridden = guessit("Life.Beyond.Us.1080p.mkv", config)
    assert overridden.get("title") == "Life Beyond Us"
    assert overridden.get("country") is None
    api.reset()


def test_other_art_keywords_overridable() -> None:
    api.reset()
    # An artwork keyword filename is reclassified as `other` only for the keywords in
    # advanced_config.other.art. "myart" is not a default keyword, so it stays a title
    # until it is added via config.
    assert guessit("Show/myart.jpg").get("other") is None
    config = {"advanced_config": {"other": {"art": {"myart": "Poster"}}}}
    assert guessit("Show/myart.jpg", config).get("other") == "Poster"
    api.reset()


def test_alternating_options_merge_each_option_set_once(mocker: MockerFixture) -> None:
    """Switching back to an option set already seen reuses its effective options instead of merging again."""
    api.reset()
    option_sets = [{"type": "movie"}, {"type": "episode"}, None]
    for options in option_sets:
        guessit("Show.12.mkv", options)

    merge_options = mocker.spy(api, "merge_options")
    for _ in range(3):
        for options in option_sets:
            guessit("Show.12.mkv", options)
    assert merge_options.call_count == 0
    api.reset()


def test_effective_options_cache_reset_on_force_and_bounded(mocker: MockerFixture) -> None:
    custom_api = api.GuessItApi()
    custom_api.configured_cache_size = 2
    for title in ("a", "b", "c"):
        custom_api.guessit("Show.12.mkv", {"expected_title": [title]})
    assert len(custom_api._configured) == 2

    merge_options = mocker.spy(api, "merge_options")
    custom_api.guessit("Show.12.mkv", {"expected_title": ["a"]})
    assert merge_options.call_count == 2

    custom_api.configure({"expected_title": ["b"]}, force=True)
    assert len(custom_api._configured) == 1


def test_concurrent_calls_keep_their_own_options() -> None:
    """A call must match with its own options even when another thread configures different ones meanwhile."""
    from concurrent.futures import ThreadPoolExecutor

    api.reset()
    name = "Show.12.mkv"
    option_sets = [{"type": "movie"}, {"type": "episode"}, {"type": "movie", "expected_title": ["Show 12"]}]
    expected = [dict(guessit(name, options)) for options in option_sets]
    assert expected[0] != expected[1]

    def parse(index: int) -> tuple[int, dict[str, object]]:
        return index % len(option_sets), dict(guessit(name, option_sets[index % len(option_sets)]))

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(parse, range(400)))
    for option_set_index, result in results:
        assert result == expected[option_set_index]
    api.reset()


def test_rule_sets_cache_bounded() -> None:
    """Option sets with a different advanced_config each hold a rule set; only the most recent ones are kept."""
    custom_api = api.GuessItApi()
    custom_api.rule_set_cache_size = 2
    for article in ("w1", "w2"):
        custom_api.guessit("Show.12.mkv", {"advanced_config": {"title": {"articles": [article]}}})
        custom_api.guessit("Show.12.mkv", {"type": "movie", "advanced_config": {"title": {"articles": [article]}}})
    assert len(custom_api._configured) == 4

    custom_api.guessit("Show.12.mkv", {"advanced_config": {"title": {"articles": ["w3"]}}})
    assert len({id(configured.rebulk) for configured in custom_api._configured.values()}) == 2
    assert len(custom_api._configured) == 3


def test_effective_options_cache_disabled(mocker: MockerFixture) -> None:
    custom_api = api.GuessItApi()
    custom_api.configured_cache_size = 0
    custom_api.guessit("Show.12.mkv", {"type": "movie"})

    merge_options = mocker.spy(api, "merge_options")
    assert custom_api.guessit("Show.12.mkv", {"type": "movie"})["type"] == "movie"
    assert len(custom_api._configured) == 0
    assert merge_options.call_count == 2


def test_only_a_range_of_a_plausible_length_is_expanded() -> None:
    assert guessit("Show.EP001-EP250.mkv")["episode"] == list(range(1, 251))
    assert guessit("Show.EP01-EP20231105.mkv")["episode"] == [1, 20231105]

    options = {"advanced_config": {"episodes": {"max_expanded_range": 3}}}
    assert guessit("Show.EP01-EP04.mkv", options)["episode"] == [1, 2, 3, 4]
    assert guessit("Show.EP01-EP05.mkv", options)["episode"] == [1, 5]


@pytest.mark.parametrize("name", ["Show.US.S01E01.mkv", "Show UK S01E01.mkv", "Us.2019.mkv"])
@pytest.mark.parametrize("spaces", [" ", "  ", "     "])
def test_country_after_leading_whitespace(name: str, spaces: str) -> None:
    assert guessit(spaces + name) == guessit(name)


def test_lone_variant_rule_reads_requires_other_language_from_config() -> None:
    api.reset()
    # A lone VQ is dropped because its config entry sets requires_other_language.
    assert "language_variant" not in guessit("Movie.VQ.2020.mkv")
    # The rule has no hard-coded token: the flag on another variant drops it alone too...
    config = {"advanced_config": {"language_variant": {"VFF": {"requires_other_language": True}}}}
    assert "language_variant" not in guessit("Movie.VFF.2020.mkv", config)
    # ...but keeps it next to another language tag.
    assert guessit("Movie.VFF.ENG.2020.mkv", config).get("language_variant") == "VFF"
    # Clearing the flag keeps a lone VQ.
    config = {"advanced_config": {"language_variant": {"VQ": {"requires_other_language": False}}}}
    assert guessit("Movie.VQ.2020.mkv", config).get("language_variant") == "VQ"
    api.reset()


@pytest.fixture
def lowest_int_digits_limit() -> Iterator[None]:
    """The lowest limit Python accepts for the digits of an integer: the time to guess a longer name adds up."""
    if not hasattr(sys, "set_int_max_str_digits"):
        pytest.skip("this version of Python has no limit")
    limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(640)
    yield
    sys.set_int_max_str_digits(limit)


@pytest.mark.usefixtures("lowest_int_digits_limit")
@pytest.mark.parametrize("digits", [101, 641])
@pytest.mark.parametrize("options", [{}, {"type": "episode"}], ids=["inferred", "episode"])
@pytest.mark.parametrize(
    ("name", "counter"),
    [
        ("Show.S01E{}.mkv", "episode"),
        ("Show.S{}E01.mkv", "season"),
        ("Show.1x{}.mkv", "episode"),
        ("Show.Episode.{}.mkv", "episode"),
        ("Show.S01E01v{}.mkv", "version"),
        ("[Group] Show 5v{} [1080p].mkv", "version"),
        ("Show 01 of {}.mkv", "episode_count"),
        ("Show.CD{}.mkv", "cd"),
        ("[Group] Show OP{} [1080p].mkv", "credits_number"),
        ("[Group] Show NCED1v{} [1080p].mkv", "version"),
        ("Show.{}GB.mkv", "size"),
        ("Show.{}kbps.mkv", "audio_bit_rate"),
        ("[{}] Show - 05 [1080p].mkv", "release_group"),
        ("Show.x{}.mkv", "bonus"),
    ],
)
def test_number_with_too_many_digits_is_not_a_counter(
    name: str, counter: str, options: dict[str, str], digits: int
) -> None:
    guess = guessit(name.format("1" * digits), options)

    assert guess["title"]
    assert counter not in guess


@pytest.mark.usefixtures("lowest_int_digits_limit")
def test_repack_with_too_many_digits_counts_for_one() -> None:
    assert guessit("Show.S01E01.REPACK" + "1" * 641 + ".mkv")["proper_count"] == 1
    assert guessit("Show.S01E01.REPACK3.mkv")["proper_count"] == 3


def test_counter_of_the_most_digits_is_read() -> None:
    number = "1" * 100

    assert guessit(f"Show.S01E{number}.mkv")["episode"] == int(number)
    assert guessit(f"[Group] Show 5v{number} [1080p].mkv")["version"] == int(number)


@pytest.mark.usefixtures("lowest_int_digits_limit")
@pytest.mark.parametrize("name", ["Show.Season.1.{}.mkv", "Show.Seasons.1-{}.mkv", "Show.Season.1.to.{}.mkv"])
def test_season_before_a_number_with_too_many_digits_is_read(name: str) -> None:
    assert guessit(name.format("1" * 641))["season"] == 1
