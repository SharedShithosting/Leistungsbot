# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Rating a location by several criteria at once (#124)."""

from __future__ import annotations

from datetime import date

import pytest

from leistungsbot import kriterien
from leistungsbot import leistungs_config as lc
from leistungsbot.leistungs_statistik import collect
from tests import support

ME = support.ADMIN_USER_ID


@pytest.fixture
def evening(live, monkeypatch):
    monkeypatch.setitem(
        lc.config,
        "rating_criteria",
        ["🍺 Bier", "🍽 Essen", "🧾 Service"],
    )
    live.db.addLocation("place-a", "Bar A")
    live.key = live.db.addLeistungsTag(date(2026, 8, 4), "Bar A", 1, 2, 1)
    live.location = live.db.getLocationKey("Bar A")
    support.send_command(
        live,
        "/rate_location",
        chat_type="private",
        chat_id=ME,
    )
    return live


def press(app, data, user_id=ME):
    support.press(
        app,
        data,
        user_id=user_id,
        chat_id=user_id,
        chat_type="private",
    )
    support.assert_no_dev_error(app)


def stars(app, criterion, count):
    press(app, {"🍻stars": [app.key, criterion, count]})


def done(app, user_id=ME):
    press(app, {"🍻rated": app.key}, user_id)


def overall(app):
    return app.db.getUserLocationRating("Bar A", ME)


def test_there_is_a_default_set():
    assert len(kriterien.criteria()) == 5
    assert kriterien.criteria()[0].endswith("Bier")


def test_one_message_with_one_row_each(evening):
    markup = support.last_markup(evening)
    assert [len(row) for row in markup.keyboard] == [6, 6, 6, 1]
    assert [b.text for b in markup.keyboard[0]] == [
        "🍺 Bier",
        "1",
        "2",
        "3",
        "4",
        "5",
    ]


def test_what_was_pressed_shows(evening):
    stars(evening, 1, 4)
    args, kwargs = evening.bot.edit_message_text.call_args
    assert "🍺 Bier: –" in args[0]
    assert "🍽 Essen: 🌕🌕🌕🌕🌑" in args[0]
    assert kwargs["reply_markup"].keyboard[1][4].text == "✓ 4"
    assert overall(evening) is None


def test_the_overall_rating_is_the_mean(evening):
    stars(evening, 0, 5)
    stars(evening, 1, 3)
    stars(evening, 2, 2)
    done(evening)

    support.assert_said(evening, "Danke, dei Bewertung")
    assert overall(evening)["rating"] == pytest.approx(10 / 3)
    assert evening.db.getCriteriaRatings(evening.location) == {
        "🍺 Bier": (5, 1),
        "🍽 Essen": (3, 1),
        "🧾 Service": (2, 1),
    }


def test_only_some_criteria(evening):
    stars(evening, 0, 5)
    stars(evening, 1, 1)
    stars(evening, 1, 1)  # the same again takes it back
    done(evening)

    assert overall(evening) == {"rating": 5}
    assert evening.db.getCriteriaRatings(evening.location) == {
        "🍺 Bier": (5, 1),
    }


def test_nothing_at_all_is_no_rating(evening):
    done(evening)
    support.assert_said(evening, "Ans braucht i scho")
    assert overall(evening) is None


def test_twice_is_called_out(evening):
    stars(evening, 0, 5)
    done(evening)
    stars(evening, 0, 1)
    done(evening)
    support.assert_said(evening, "WAHLBETRUG")
    assert overall(evening) == {"rating": 5}
    assert evening.db.getCriteriaRatings(evening.location)["🍺 Bier"] == (5, 1)


def test_an_old_rating_counts_as_overall(evening):
    evening.db.rememberMember(2, "Alma")
    evening.db.rateLocation("Bar A", 2, 1)
    stars(evening, 0, 5)
    done(evening)
    assert evening.db.getLocationRating(evening.location) == (3, 2)
    assert evening.db.getCriteriaRatings(evening.location)["🍺 Bier"] == (5, 1)


def test_a_stranger_does_not_rate(evening):
    evening.strangers.add(9)
    press(evening, {"🍻stars": [evening.key, 0, 5]}, user_id=9)
    done(evening, user_id=9)
    support.assert_said(evening, "nur für Leit")
    assert evening.db.getLocationRating(evening.location) == (0, 0)


@pytest.mark.parametrize("value", [[1, 7, 3], [1, 0, 6], [1, -1, 3], [1, 0]])
def test_a_button_that_does_not_exist(evening, value):
    press(evening, {"🍻stars": value})
    evening.bot.edit_message_text.assert_not_called()


def test_a_double_tap_does_not_look_like_a_loss(evening):
    stars(evening, 0, 5)
    done(evening)
    evening.bot.edit_message_text.reset_mock()
    done(evening)
    evening.bot.edit_message_text.assert_not_called()
    support.assert_not_said(evening, "Ans braucht i scho")
    support.assert_said(evening, "eh scho obgstimmt")


def test_what_was_forgotten_is_asked_again(evening):
    """The moons are not written down before the end"""
    stars(evening, 0, 5)
    evening.user_context.clear()
    done(evening)
    assert "🍺 Bier: –" in evening.bot.edit_message_text.call_args.args[0]


def test_what_is_still_to_come_has_no_rating(evening):
    evening.key = evening.db.addLeistungsTag(
        date(2126, 1, 1),
        "Bar A",
        1,
        2,
        1,
    )
    stars(evening, 0, 5)
    done(evening)
    assert overall(evening) is None


def test_a_purged_leistungstag_is_not_rated(evening):
    stars(evening, 0, 5)
    evening.db.removeLeistungstag(evening.key)
    done(evening)
    support.assert_said(evening, "gibts nimma")


def test_two_people_do_not_mix(evening):
    evening.db.rememberMember(5, "Alma")
    stars(evening, 0, 5)
    press(evening, {"🍻stars": [evening.key, 0, 1]}, user_id=5)
    done(evening)
    assert overall(evening) == {"rating": 5}


def test_the_history_shows_them(evening):
    stars(evening, 0, 4)
    done(evening)
    support.press(evening, {"🍻history": evening.key})
    support.assert_said(evening, "🍺 Bier: 4\\.00")


def test_the_best_beer(evening):
    evening.db.addLocation("place-b", "Bar B")
    evening.db.addLeistungsTag(date(2026, 8, 11), "Bar B", 1, 2, 1)
    other = evening.db.getLocationKey("Bar B")
    evening.db.rememberMember(ME, "Test")
    evening.db.rateByCriteria(evening.location, ME, {"🍺 Bier": 3})
    evening.db.rateByCriteria(other, ME, {"🍺 Bier": 5, "🍽 Essen": 1})

    best = collect(evening.db, 2026, date(2026, 9, 1)).best_by_criterion

    assert best["🍺 Bier"].name == "Bar B"
    assert best["🍽 Essen"].name == "Bar B"
    assert list(best) == ["🍺 Bier", "🍽 Essen"]
    support.send_command(evening, "/statistik 2026")
    support.assert_said(evening, "🍺 Bier: Bar B 5.00")
