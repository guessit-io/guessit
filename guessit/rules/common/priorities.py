#!/usr/bin/env python
"""
Priority bands of the rules.

Rebulk runs the rules by decreasing priority, so the bands below are listed in the order they run.
Inside a band, they run by levels: first the rules without a ``dependency`` in the band, then the ones
that only depend on those, and so on. Registration order only sorts the rules of one level. A
``dependency`` on a rule of another band has no effect.
"""

from __future__ import annotations

from typing import Final

from rebulk import POST_PROCESS, PRE_PROCESS

#: Arbitrates between raw matches that still overlap.
#: Before: the patterns only. After: the conflict solver, which keeps one of the overlapping matches.
BEFORE_CONFLICT_SOLVER: Final = PRE_PROCESS + 1

#: Rebulk's conflict solver, then the growth of the matches that fill a bracketed group to its brackets.
#: Before: the arbitration of the overlaps the solver would settle wrongly.
#: After: every rule that expects matches that do not overlap, with spans that include the brackets.
CONFLICT_SOLVER: Final = PRE_PROCESS

#: Reads a season separator as the one between a season and its episode.
#: Before: the conflict solver and the growth to the brackets, whose spans it compares.
#: After: the expansion of the ranges, which consumes the separators.
SEPARATOR_READING: Final = 132

#: Expands the season and episode ranges, and settles the weak matches the validation relies on.
#: Before: the separators that are not a range are renamed.
#: After: the validation, which sees every number of a range and no separator left to expand.
RANGE_EXPANSION: Final = 128

#: Removes the matches that their neighbours, their separators or their position contradict.
#: Before: the ranges are expanded.
#: After: the rules that read the remaining matches as reliable.
VALIDATION: Final = 64

#: Second validation, for the rules that judge a match by neighbours that must be validated themselves.
#: Also renames the ``another`` matches to ``other``: a rule that must see them as ``other`` comes later.
#: Before: the validation.
#: After: the removal of the weak episodes, then the titles, which take the text freed here.
LATE_VALIDATION: Final = 32

#: Removes the weak episodes that follow a technical property.
#: Before: both validations, so that only a real technical property counts.
#: After: the titles, which take the text freed here.
WEAK_EPISODE_REMOVAL: Final = 16

#: Finds titles, episode titles and release groups in the text no match holds, and converts the validated
#: matches (subtitle languages, screen sizes, discs...). Rebulk's default priority.
#: Before: the validations. The other removals that free text for a title are here, and run ahead of the
#: title rules thanks to the dependencies of :class:`TitleFromPosition`.
#: After: the corrections of the titles found here.
MAIN: Final = 0

#: Extends a title or an episode title made of a lone article with the property that follows it.
#: Before: the titles are found.
#: After: the title fallback, which only looks at the parts still without a title.
TITLE_EXTENSION: Final = -32

#: Turns a leading property into the title of a part that has none.
#: Before: every other way to find a title.
#: After: the post-processing, which works on the final titles.
TITLE_FALLBACK: Final = -48

#: Adds, merges and cleans up the matches of the result, then deduces the type and the mimetype.
#: Before: every property is found.
#: After: the filter of the result, which only sees final names.
POST_PROCESSING: Final = POST_PROCESS

#: Removes the matches whose property the ``includes`` and ``excludes`` options leave out.
#: Before: every match is added and renamed, and the type is deduced from all of them.
#: After: nothing, the matches are the result. A rule that adds or renames a match must run earlier.
RESULT_FILTER: Final = POST_PROCESS - 1
