# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The list of locations: searching it, voting on it, being offered from it."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import date
from datetime import datetime

import pytest

from leistungsbot import vorschlag
from leistungsbot.BotHelper import LeistungsTyp
from tests import support
from tests.fixtures import LOCATION_A

ME = support.ADMIN_USER_ID


@pytest.fixture
def pubs(live):
    """A, B and C on the list, and D where the group has been"""
    for name in "ABCD":
        live.db.addLocation(f"place-{name}", f"Bar {name}")
    live.db.addLeistungsTag(
        date(2026, 8, 4),
        "Bar D",
        1,
        2,
        int(LeistungsTyp.NORMAL),
    )
    return live


# --- upvotes (#123) -----------------------------------------------------


def test_a_vote_moves_a_location_up(pubs):
    support.press(pubs, {"🍻upvote": 2})
    support.press(pubs, {"🍻upvote": 2}, user_id=7)
    support.press(pubs, {"🍻upvote": 3})

    support.send_command(pubs, "/show_locations")

    support.assert_no_dev_error(pubs)
    assert support.button_labels(support.last_markup(pubs)) == [
        "Bar B (2 👍)",
        "Bar C (1 👍)",
        "Bar A",
    ]


def test_voting_again_takes_the_vote_back(pubs):
    support.press(pubs, {"🍻location": 1})
    button = support.callback_payloads(support.last_markup(pubs))[0]
    assert button == {"🍻upvote": 1}

    support.press(pubs, button)
    edited = pubs.bot.edit_message_reply_markup.call_args.kwargs
    assert "(1)" in support.button_labels(edited["reply_markup"])[0]

    support.press(pubs, button)
    edited = pubs.bot.edit_message_reply_markup.call_args.kwargs
    assert "(0)" in support.button_labels(edited["reply_markup"])[0]


def test_a_visited_location_has_no_vote_button(pubs):
    pubs.helper.send_location_info2(support.GROUP_CHAT_ID, 4)

    assert support.last_markup_or_none(pubs) is None


def test_voting_for_a_removed_location(pubs):
    pubs.db.toggleLocationVote(1, pubs.db.rememberMember(ME, "Test"))
    pubs.db.removeLocation(1)

    support.press(pubs, {"🍻upvote": 1})

    support.assert_said(pubs, "gibts nimma")
    support.assert_no_dev_error(pubs)


def test_an_empty_list_says_so(live):
    support.send_command(live, "/show_locations")

    support.assert_said(live, "/add_location")
    assert support.last_markup_or_none(live) is None


def test_the_list_remembers_who_added_a_location(live):
    _, rand_id = live.helper.search_location("Bar")

    support.press(live, {"🍻select": [rand_id, 0]})

    (location,) = live.db.getLocations()
    assert location.added_by == ME
    assert location.added_at.date() == date.today()


# --- suggestions (#116) -------------------------------------------------


def candidate(key, votes=0, lat=0.0, added_at=None):
    return replace(
        LOCATION_A,
        key=key,
        name=f"Bar {key}",
        votes=votes,
        lat=lat,
        lng=14.0,
        added_at=added_at,
    )


HERE = replace(LOCATION_A, lat=48.0, lng=14.0)


def keys(locations):
    return [location.key for location in locations]


def test_most_wanted_closest_and_longest_waiting():
    candidates = [
        candidate(1, lat=40, added_at=datetime(2026, 5, 1)),
        candidate(2, lat=41, added_at=datetime(2024, 5, 1)),
        candidate(3, lat=48.1, added_at=datetime(2025, 5, 1)),
        candidate(4, lat=42, votes=3, added_at=datetime(2026, 5, 1)),
    ]

    assert keys(vorschlag.suggest(candidates, HERE)) == [4, 3, 2]


def test_one_location_is_not_offered_twice():
    best = candidate(1, votes=2, lat=48, added_at=datetime(2020, 1, 1))
    candidates = [best, candidate(2), candidate(3), candidate(4)]

    picked = vorschlag.suggest(candidates, HERE, random.Random(1))

    assert picked[0] == best
    assert len(set(keys(picked))) == 3


def test_a_short_or_empty_list():
    assert vorschlag.suggest([], HERE) == []
    assert keys(vorschlag.suggest([candidate(1)], None)) == [1]


def test_rolling_again_gives_something_else():
    candidates = [candidate(key) for key in range(10)]

    first = keys(vorschlag.roll(candidates, random.Random(1)))
    second = keys(vorschlag.roll(candidates, random.Random(2)))

    assert len(set(first)) == len(set(second)) == 3
    assert first != second


@pytest.mark.parametrize(
    ("command", "type"),
    [
        ("/leistungspoll", LeistungsTyp.NORMAL),
        ("/konkurrenzpoll", LeistungsTyp.KONKURENZ),
    ],
)
def test_a_suggestion_leads_to_the_date(pubs, command, type):
    support.send_command(pubs, command)
    offered = [
        payload
        for call in pubs.bot.send_message.call_args_list
        if call.kwargs.get("reply_markup")
        for payload in support.callback_payloads(call.kwargs["reply_markup"])
    ]
    assert [2, int(type)] in [p.get("🍻suggest") for p in offered]

    support.press(pubs, {"🍻suggest": [2, int(type)]})

    support.assert_no_dev_error(pubs)
    support.assert_said(pubs, "Für wann wollen ma pollen?")
    assert support.poller_of(pubs).location == "Bar B"
    assert support.poller_of(pubs).type is type
    assert support.state_of(pubs) is None


def test_the_dice_replace_the_buttons(pubs):
    pubs.db.addLocation("place-E", "Bar E")

    support.press(pubs, {"🍻suggest_more": 1})

    edited = pubs.bot.edit_message_reply_markup.call_args.kwargs
    assert len(support.button_labels(edited["reply_markup"])) == 4


def test_without_locations_the_poll_starts_as_before(live):
    support.send_command(live, "/leistungspoll")

    support.assert_no_dev_error(live)
    support.assert_not_said(live, "wia warats")
    support.assert_said(live, "Schick de nexte location")


def test_a_temporarily_closed_location_is_pointed_out(pubs):
    pubs.helper.google.getBusinessStatus.return_value = "CLOSED_TEMPORARILY"

    support.press(pubs, {"🍻suggest": [1, 1]})

    support.assert_said(pubs, "vorübergehend zua")
    support.assert_said(pubs, "Für wann wollen ma pollen?")


def test_google_being_down_does_not_stop_the_poll(pubs):
    pubs.helper.google.getBusinessStatus.side_effect = RuntimeError("quota")

    support.press(pubs, {"🍻suggest": [1, 1]})

    support.assert_said(pubs, "Für wann wollen ma pollen?")
    support.assert_no_dev_error(pubs)


# --- /suche (#24) -------------------------------------------------------


def test_searching_says_when_it_was(pubs):
    pubs.db.rateLocation("Bar D", pubs.db.rememberMember(ME, "T") and ME, 4)

    support.send_command(pubs, "/suche bar d")

    support.assert_said(pubs, "Bar D: 04.08.2026, 4.00/5")


def test_searching_finds_what_is_only_on_the_list(pubs):
    support.send_command(pubs, "/suche BAR A")

    support.assert_said(pubs, "Bar A: auf da Listn")


def test_searching_for_nothing_known(pubs):
    support.send_command(pubs, "/suche 100%")

    support.assert_said(pubs, "Do woan ma nu nie")


def test_without_a_name_it_is_the_whole_history(pubs):
    pubs.db.addLeistungsTag(date(2026, 8, 11), "Bar D", 1, 2, 2)

    support.send_command(pubs, "/suche")

    support.assert_said(pubs, "04.08.2026 Bar D\n11.08.2026 Bar D")
    support.assert_not_said(pubs, "Bar A")


def test_a_stranger_has_no_say(pubs):
    pubs.strangers.add(ME)

    support.press(pubs, {"🍻upvote": 1})

    support.assert_said(pubs, "nur für Leit ausm Leistungschat")
    # the button stays for everybody else
    pubs.bot.edit_message_reply_markup.assert_not_called()
    assert pubs.db.getMembers() == []


def test_without_a_date_it_has_waited_longest():
    """They were there before the bot wrote that down"""
    candidates = [
        candidate(1, lat=40, added_at=datetime(2026, 5, 1)),
        candidate(2, lat=41),
        candidate(3, lat=42),
    ]

    for seed in range(5):
        picked = vorschlag.suggest(candidates, None, random.Random(seed))
        assert picked[0].key == 2
