# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Votes, from telegram's update to the database call."""

from __future__ import annotations

from unittest.mock import call

import telebot

from tests import support
from tests.fixtures import TELEGRAM_POLL_ID


def update(option_ids, number=1, **voter) -> telebot.types.Update:
    voter = voter or {
        "user": {
            "id": 42,
            "is_bot": False,
            "first_name": "Alma",
            "last_name": "Huber",
        },
    }
    return telebot.types.Update.de_json(
        {
            "update_id": number,
            "poll_answer": {
                "poll_id": TELEGRAM_POLL_ID,
                "option_ids": option_ids,
                **voter,
            },
        },
    )


def test_yes_no_and_retracted(app, db):
    # threaded, as in production: the order has to survive that
    app.bot.threaded = True

    app.bot.process_new_updates(
        [update([0], 1), update([], 2), update([1], 3)],
    )

    assert db.recordVote.call_args_list == [
        call(TELEGRAM_POLL_ID, 42, "Alma Huber", True),
        call(TELEGRAM_POLL_ID, 42, "Alma Huber", None),
        call(TELEGRAM_POLL_ID, 42, "Alma Huber", False),
    ]


def test_a_vote_in_the_name_of_a_channel_is_ignored(app, db):
    channel = {"id": -100, "type": "channel", "title": "Wirt"}

    stand_in = {"id": 136817688, "is_bot": True, "first_name": "Channel"}

    app.bot.process_new_updates(
        [
            update([0], 1, voter_chat=channel),
            update([0], 2, voter_chat=channel, user=stand_in),
        ],
    )

    db.recordVote.assert_not_called()


def test_a_failing_vote_does_not_cost_the_next_one(app, db, caplog):
    db.recordVote.side_effect = [RuntimeError("locked"), True]

    app.bot.process_new_updates([update([0], 1), update([1], 2)])

    assert db.recordVote.call_count == 2
    assert "could not record a vote" in caplog.text


def test_publishing_stores_the_id_votes_arrive_with(app, db):
    rand_id = app.helper.send_leistungstag(support.GROUP_CHAT_ID, "Bar A")
    db.addLeistungsTag.assert_not_called()

    support.press(app, {"🍻publish": rand_id})

    stored = db.addLeistungsTag.call_args.kwargs["telegram_poll_id"]
    assert stored == TELEGRAM_POLL_ID
