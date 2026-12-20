"""Routing (ADR-0061): the Track an Assessment gets from a Project's Tracks, the checks of a
Track list, and the rules that can never match. Unit tests: the module reads no database.
"""

import pytest

from cdeck.board.errors import InvalidInput
from cdeck.board.routing import (
    CATCH_ALL_NAME,
    FIXED_FIRST,
    Assessment,
    NeverMatches,
    TrackRule,
    never_matches,
    new_project_tracks,
    route,
    validate_tracks,
)

KINDS = {"technical", "human", "design"}
AREAS = {"auth", "docs", "finance"}


def rule(name: str, workflow: str = "wf", kinds=None, efforts=None, areas=None) -> TrackRule:
    return TrackRule(
        name,
        workflow,
        None if kinds is None else frozenset(kinds),
        None if efforts is None else frozenset(efforts),
        None if areas is None else frozenset(areas),
    )


def listed(*middle: TrackRule, catch_all: str = "human") -> list[TrackRule]:
    return [FIXED_FIRST, *middle, rule(CATCH_ALL_NAME, catch_all)]


def task(kind: str = "technical", effort: str = "small", *areas: str) -> Assessment:
    return Assessment(kind, effort, frozenset(areas))


def refused(tracks: list[TrackRule]) -> InvalidInput:
    with pytest.raises(InvalidInput) as raised:
        validate_tracks(tracks, KINDS, AREAS)
    return raised.value


# --- Routing --------------------------------------------------------------------------------


def test_a_new_project_has_the_fixed_rule_and_a_catch_all_of_human() -> None:
    tracks = new_project_tracks()

    assert tracks == [FIXED_FIRST, rule(CATCH_ALL_NAME, "human")]
    validate_tracks(tracks, KINDS, AREAS)
    assert route(task(), tracks).track.workflow == "human"


@pytest.mark.parametrize(
    ("assessment", "name", "place"),
    [
        (task("technical", "trivial"), "quick", 1),
        (task("technical", "small"), "mid", 2),
        (task("technical", "large"), "default", 4),
        (task("design", "trivial"), "quick", 1),  # `quick` names no Kind, so it comes first
        (task("technical", "small", "auth"), "mid", 2),  # `mid` comes before `auth-work`
        (task("design", "large", "auth"), "auth-work", 3),
        (task("design", "large", "docs"), "default", 4),
    ],
)
def test_the_first_rule_in_list_order_that_matches_wins(assessment, name, place) -> None:
    tracks = listed(
        rule("quick", efforts={"trivial"}),
        rule("mid", kinds={"technical"}, efforts={"small"}),
        rule("auth-work", areas={"auth"}),
        catch_all="wf",
    )

    routed = route(assessment, tracks)

    assert (routed.track.name, routed.place) == (name, place)


def test_a_part_left_out_matches_anything() -> None:
    tracks = listed(rule("by-kind", kinds={"design"}))

    assert route(task("design", "large", "auth", "docs"), tracks).track.name == "by-kind"
    assert route(task("design", "trivial"), tracks).track.name == "by-kind"
    assert route(task("technical", "trivial"), tracks).track.name == CATCH_ALL_NAME


def test_every_part_of_a_rule_must_match() -> None:
    tracks = listed(rule("both", kinds={"design"}, efforts={"large"}, areas={"auth"}))

    assert route(task("design", "large", "auth"), tracks).track.name == "both"
    assert route(task("technical", "large", "auth"), tracks).track.name == CATCH_ALL_NAME
    assert route(task("design", "small", "auth"), tracks).track.name == CATCH_ALL_NAME
    assert route(task("design", "large", "docs"), tracks).track.name == CATCH_ALL_NAME


def test_several_areas_match_a_rule_if_any_one_is_in_its_set() -> None:
    tracks = listed(rule("money", areas={"finance", "auth"}))

    assert route(task("technical", "small", "docs", "auth"), tracks).track.name == "money"
    assert route(task("technical", "small", "docs"), tracks).track.name == CATCH_ALL_NAME


def test_a_task_with_no_areas_does_not_match_a_rule_that_names_areas() -> None:
    tracks = listed(rule("money", areas={"finance"}))

    assert route(task("technical", "small"), tracks).track.name == CATCH_ALL_NAME


def test_a_human_kind_goes_to_the_fixed_rule_first() -> None:
    tracks = listed(rule("quick", efforts={"trivial"}), catch_all="wf")

    routed = route(task("human", "trivial"), tracks)

    assert (routed.track.name, routed.track.workflow, routed.place) == ("human", "human", 0)


def test_the_catch_all_takes_what_no_rule_matches_and_gives_the_place_of_the_last() -> None:
    tracks = listed(rule("quick", efforts={"trivial"}), catch_all="fallback")

    routed = route(task("technical", "large"), tracks)

    assert (routed.track.workflow, routed.place) == ("fallback", 2)


def test_a_list_without_a_catch_all_gives_no_track() -> None:
    with pytest.raises(ValueError):
        route(task(), [FIXED_FIRST])


# --- Validation -----------------------------------------------------------------------------


def test_a_list_with_a_catch_all_workflow_of_its_own_is_valid() -> None:
    validate_tracks(
        listed(rule("quick", efforts={"trivial"}), catch_all="triage-more"), KINDS, AREAS
    )


@pytest.mark.parametrize(
    "tracks",
    [
        [],
        [rule(CATCH_ALL_NAME, "human")],  # the fixed rule removed
        [rule(CATCH_ALL_NAME, "human"), FIXED_FIRST],  # moved to the end
        [rule("quick", efforts={"trivial"}), FIXED_FIRST, rule(CATCH_ALL_NAME)],  # moved down
        [rule("human", "human", kinds={"design"}), rule(CATCH_ALL_NAME)],  # another condition
        [rule("human", "wf", kinds={"human"}), rule(CATCH_ALL_NAME)],  # another Workflow
        [rule("human", "human", kinds={"human"}, efforts={"small"}), rule(CATCH_ALL_NAME)],
        [rule("other", "human", kinds={"human"}), rule(CATCH_ALL_NAME)],  # renamed
        [FIXED_FIRST],  # no catch-all after it
    ],
)
def test_a_list_must_begin_with_the_fixed_rule(tracks) -> None:
    assert refused(tracks).reason == "tracks_first_rule"


@pytest.mark.parametrize(
    "last",
    [
        rule("quick", efforts={"trivial"}),  # the catch-all removed
        rule(CATCH_ALL_NAME, "human", kinds={"design"}),  # another condition
        rule(CATCH_ALL_NAME, "human", efforts={"small"}),
        rule(CATCH_ALL_NAME, "human", areas={"auth"}),
        rule("other", "human"),  # renamed
        rule(CATCH_ALL_NAME, " "),  # no Workflow
    ],
)
def test_a_list_must_end_in_the_catch_all(last) -> None:
    assert refused([FIXED_FIRST, last]).reason == "tracks_catch_all"


def test_a_catch_all_that_is_moved_up_is_refused() -> None:
    tracks = [FIXED_FIRST, rule(CATCH_ALL_NAME), rule("quick", efforts={"trivial"})]

    assert refused(tracks).reason == "tracks_catch_all"


def test_a_catch_all_in_the_middle_is_refused() -> None:
    tracks = listed(rule("everything", "wf"))

    assert refused(tracks).reason == "track_no_condition"


def test_a_middle_rule_must_have_a_workflow() -> None:
    assert (
        refused(listed(rule("quick", "", efforts={"trivial"}))).reason == "track_workflow_missing"
    )


def test_a_duplicate_track_name_is_refused() -> None:
    tracks = listed(rule("quick", efforts={"trivial"}), rule("quick", efforts={"small"}))

    assert refused(tracks).reason == "track_name_taken"


@pytest.mark.parametrize("name", ["human", CATCH_ALL_NAME])
def test_a_rule_can_not_take_the_name_of_the_fixed_rule_or_the_catch_all(name) -> None:
    assert refused(listed(rule(name, efforts={"trivial"}))).reason == "track_name_taken"


@pytest.mark.parametrize(
    "name", ["Quick", "1st", "has space", "-x", "", "triage", "untriaged", "a" * 25]
)
def test_a_badly_formed_or_reserved_track_name_is_refused(name) -> None:
    assert refused(listed(rule(name, efforts={"trivial"}))).reason == "track_name_invalid"


@pytest.mark.parametrize(
    "bad",
    [
        rule("a", kinds={"nope"}),
        rule("a", kinds={"design", "nope"}),
        rule("a", efforts={"huge"}),
        rule("a", areas={"nope"}),
    ],
)
def test_a_kind_effort_or_area_that_does_not_exist_is_refused(bad) -> None:
    error = refused(listed(bad))

    assert error.reason == "track_value_unknown"
    assert "nope" in str(error) or "huge" in str(error)


def test_a_part_that_names_nothing_is_refused() -> None:
    assert refused(listed(rule("a", kinds=set()))).reason == "track_part_empty"


# --- Rules that can never match -------------------------------------------------------------


def test_a_rule_that_a_rule_above_it_catches_is_reported_with_that_rule() -> None:
    tracks = listed(
        rule("any-small", efforts={"small"}),
        rule("small-design", kinds={"design"}, efforts={"small"}),
        rule("large", efforts={"large"}),
    )

    assert never_matches(tracks) == [NeverMatches(place=2, caught_by=1)]


def test_the_first_rule_above_that_catches_it_is_the_one_named() -> None:
    tracks = listed(
        rule("a", efforts={"small", "large"}),
        rule("b", efforts={"small", "large", "trivial"}),
        rule("c", efforts={"small"}),
    )

    assert never_matches(tracks) == [NeverMatches(3, 1)]


def test_a_rule_with_a_part_left_out_is_not_caught_by_one_that_has_the_part() -> None:
    tracks = listed(
        rule("small", efforts={"small"}),
        rule("design", kinds={"design"}),  # also matches large design
    )

    assert never_matches(tracks) == []


def test_a_rule_with_a_part_left_out_catches_one_that_names_it() -> None:
    tracks = listed(
        rule("design", kinds={"design"}), rule("design-large", kinds={"design"}, efforts={"large"})
    )

    assert never_matches(tracks) == [NeverMatches(2, 1)]


def test_areas_are_contained_when_every_area_of_the_rule_is_in_the_one_above() -> None:
    tracks = listed(
        rule("money", areas={"finance", "auth"}),
        rule("finance-only", areas={"finance"}),
        rule("finance-docs", areas={"finance", "docs"}),  # docs is not above
    )

    assert never_matches(tracks) == [NeverMatches(2, 1)]


def test_a_rule_for_the_human_kind_is_caught_by_the_fixed_rule() -> None:
    tracks = listed(rule("humans", kinds={"human"}, efforts={"small"}))

    assert never_matches(tracks) == [NeverMatches(1, 0)]


def test_the_fixed_rule_and_the_catch_all_are_never_reported() -> None:
    tracks = listed(rule("small", efforts={"small"}))

    assert never_matches(tracks) == []
    assert never_matches(new_project_tracks()) == []
