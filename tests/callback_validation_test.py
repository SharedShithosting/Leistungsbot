# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Callback data is client input, and some of it used to become a path (#106)."""

from __future__ import annotations

import pytest

from tests import support

EVIL = "../../../tmp/evil"


@pytest.mark.parametrize(
    "data",
    [
        {"🍻search": [EVIL, 0]},
        {"🍻search": ["/tmp/evil", 0]},
        {"🍻search": [12345, "0"]},
        {"🍻search": [12345, -1]},
        {"🍻search": 12345},
        {"🍻select": [EVIL, -1]},
        {"🍻select": [EVIL, 0]},
        {"🍻select": [True, 0]},
        {"🍻select": [9999, 0]},
        {"🍻publish": EVIL},
        {"🍻publish": None},
    ],
)
def test_a_forged_scratch_id_never_reaches_the_disk(app, data, monkeypatch):
    opened = []
    monkeypatch.setattr(
        app.helper,
        "get_full_temp_file_handle",
        lambda *args: opened.append(args),
    )

    support.press(app, data)

    assert opened == []
    app.bot.answer_callback_query.assert_called_once()
    support.assert_no_dev_error(app)


def test_the_helper_refuses_a_path_on_its_own(app):
    with pytest.raises(ValueError, match="scratch"):
        app.helper.get_full_temp_file(EVIL)


def test_an_id_the_bot_handed_out_still_works(app):
    _, rand_id = app.helper.search_location("Bar")

    support.press(app, {"🍻search": [rand_id, 1]})

    support.assert_no_dev_error(app)
    app.bot.send_venue.assert_called_once()


def test_the_sender_is_not_told_what_went_wrong(app):
    """The exception carries paths, which made it a file existence oracle."""
    support.press(app, {"🍻search": [12345, 0]})

    told = [args[1] for name, args, _ in app.outbox if name == "reply_to"]
    assert told and not any("12345" in text for text in told)
    support.assert_said(app, "12345_leistung")  # the devs still hear it
