# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The jobs that run on a timer, without waiting for the timer.

`Scheduler` had no tests at all, which is how it shipped registering a job
for a method that did not exist - every start of the bot died with
`AttributeError: 'Scheduler' object has no attribute 'send_backup'` before
it ever reached telegram. `test_every_scheduled_job_is_callable` is the
guard for that whole class of mistake; the rest drive the jobs directly.

The background thread is not started here: `run_continuously` is patched
out, because a real one would keep ticking through the rest of the suite.
"""

from __future__ import annotations

from datetime import datetime
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
import schedule as schedule_module

from leistungsbot import leistungs_config as lc
from leistungsbot.BotHelper import Helper
from leistungsbot.BotScheduler import Scheduler
from tests import support


@pytest.fixture
def scheduler(monkeypatch, db):
    """A Scheduler with its jobs registered but no thread running."""
    # the schedule module keeps its jobs in a module level singleton, so a
    # second Scheduler would otherwise inherit the first one's
    schedule_module.clear()
    monkeypatch.setattr(
        Scheduler,
        "run_continuously",
        lambda self: MagicMock(),
    )

    bot = MagicMock(name="bot")
    helper = MagicMock(name="helper")
    helper.db = db
    helper.remind.side_effect = lambda *args: Helper.remind(helper, *args)
    helper.bot = bot
    scheduler = Scheduler(bot, helper)
    yield scheduler
    schedule_module.clear()


def leistungstag(date, poll_id=555, location=1, key=1):
    return {"date": date, "poll_id": poll_id, "location": location, "key": key}


# --- the registration itself -------------------------------------------


def test_every_scheduled_job_is_callable(scheduler):
    """The bug that started this file: a job pointing at nothing."""
    for job in scheduler.schedule.get_jobs():
        assert callable(job.job_func)


def test_every_scheduled_job_belongs_to_the_scheduler(scheduler):
    for job in scheduler.schedule.get_jobs():
        # schedule wraps the callable in a functools.partial and runs
        # update_wrapper over it, which copies __name__ but not __self__
        bound = getattr(job.job_func, "func", job.job_func)
        assert (
            getattr(bound, "__self__", None) is scheduler
        ), f"{job.job_func} is not a method of the Scheduler"


def test_the_expected_jobs_are_registered(scheduler):
    names = {job.job_func.__name__ for job in scheduler.schedule.get_jobs()}
    assert names == {
        "send_reminder",
        "send_reservation",
        "close_previous",
        "send_backup",
        "check_locations_monthly",
        "ask_for_no_shows",
        "ask_for_ratings",
        "ask_for_photos",
        "remind_of_fees",
        "send_slideshow",
    }


# --- send_reminder ------------------------------------------------------


def test_reminder_goes_out_two_days_before(scheduler, db):
    in_two_days = (datetime.now() + timedelta(days=2)).date()
    db.getOpenLeistungsTag.return_value = [leistungstag(in_two_days)]

    scheduler.send_reminder()

    scheduler.bot.send_message.assert_called_once()
    args, kwargs = scheduler.bot.send_message.call_args
    assert args[0] == support.LEISTUNGSCHAT_ID
    assert "Übermorgen" in args[1]
    assert kwargs["reply_to_message_id"] == 555


@pytest.mark.parametrize("days", [0, 1, 3, 7])
def test_no_reminder_on_any_other_day(scheduler, db, days):
    when = (datetime.now() + timedelta(days=days)).date()
    db.getOpenLeistungsTag.return_value = [leistungstag(when)]

    scheduler.send_reminder()

    scheduler.bot.send_message.assert_not_called()


def test_no_open_leistungstag_is_quiet(scheduler, db):
    db.getOpenLeistungsTag.return_value = []

    scheduler.send_reminder()

    scheduler.bot.send_message.assert_not_called()


# --- send_reservation ---------------------------------------------------


def test_reservation_nag_goes_out_the_day_before(scheduler, db):
    tomorrow = (datetime.now() + timedelta(days=1)).date()
    db.getClosedLeistungsTag.return_value = [leistungstag(tomorrow)]

    scheduler.send_reservation()

    scheduler.bot.forward_message.assert_called_once()
    said = scheduler.bot.send_message.call_args.args[1]
    assert "reserviert" in said


def test_reservation_nag_carries_the_phone_number(scheduler, db):
    tomorrow = (datetime.now() + timedelta(days=1)).date()
    db.getClosedLeistungsTag.return_value = [leistungstag(tomorrow)]

    scheduler.send_reservation()

    said = scheduler.bot.send_message.call_args.args[1]
    assert "+43 1" in said


def test_no_reservation_nag_for_a_later_leistungstag(scheduler, db):
    later = (datetime.now() + timedelta(days=5)).date()
    db.getClosedLeistungsTag.return_value = [leistungstag(later)]

    scheduler.send_reservation()

    scheduler.bot.forward_message.assert_not_called()


# --- close_previous -----------------------------------------------------


def test_a_forgotten_leistungstag_is_closed(scheduler, db):
    db.getLeistungsTags.return_value = [leistungstag(datetime.now().date())]

    scheduler.close_previous()

    db.closeLeistungstag.assert_called_once_with(1)
    scheduler.bot.stop_poll.assert_called_once_with(
        support.LEISTUNGSCHAT_ID,
        555,
    )


def test_closing_tells_the_admins(scheduler, db):
    db.getLeistungsTags.return_value = [leistungstag(datetime.now().date())]

    scheduler.close_previous()

    args = scheduler.bot.send_message.call_args.args
    assert args[0] == support.LEISTUNGSADMIN_ID
    assert "Bar A" in args[1]


def test_nothing_to_close_is_quiet(scheduler, db):
    db.getLeistungsTags.return_value = []

    scheduler.close_previous()

    db.closeLeistungstag.assert_not_called()
    scheduler.bot.stop_poll.assert_not_called()


# --- send_backup --------------------------------------------------------


def test_backup_goes_to_the_configured_chat(scheduler, monkeypatch):
    monkeypatch.setitem(lc.config, "backupchat_id", -4242)

    scheduler.send_backup()

    scheduler.helper.send_backup.assert_called_once_with(-4242)


def test_no_backup_chat_means_no_backup(scheduler):
    """A deployment that never asked for this must not start posting its
    database somewhere."""
    assert not lc.config.get("backupchat_id")

    scheduler.send_backup()

    scheduler.helper.send_backup.assert_not_called()


# --- staying alive ------------------------------------------------------


def test_a_failing_job_is_reported_and_keeps_its_schedule(scheduler, db):
    """An exception used to end the scheduler thread, and every job with it."""
    db.getOpenLeistungsTag.side_effect = RuntimeError("no database")
    job = next(
        job
        for job in scheduler.schedule.get_jobs()
        if job.job_func.__name__ == "send_reminder"
    )

    job.run()

    assert "no database" in scheduler.bot.send_message.call_args.args[1]
    assert job.next_run > datetime.now()


# --- check_locations (#120) ---------------------------------------------


@pytest.fixture
def places(scheduler, db, monkeypatch):
    monkeypatch.setattr("leistungsbot.BotScheduler.time.sleep", MagicMock())
    db.getLocations.return_value = [
        {
            "key": 1,
            "name": "Bar A",
            "google-place-id": "place-a",
            "closed_down": 0,
        },
        {
            "key": 2,
            "name": "Bar B",
            "google-place-id": "place-b",
            "closed_down": 1,
        },
    ]
    status = {"place-a": "OPERATIONAL", "place-b": "CLOSED_PERMANENTLY"}
    scheduler.helper.google.getBusinessStatus.side_effect = status.get
    return status


def test_nothing_changed_is_quiet(scheduler, db, places):
    scheduler.check_locations()

    db.setLocationClosedDown.assert_not_called()
    scheduler.bot.send_message.assert_not_called()


def test_a_place_that_closed_for_good_is_marked(scheduler, db, places):
    places["place-a"] = "CLOSED_PERMANENTLY"

    scheduler.check_locations()

    db.setLocationClosedDown.assert_called_once_with(1, True)
    args = scheduler.bot.send_message.call_args.args
    assert args[0] == support.LEISTUNGSADMIN_ID
    assert "Bar A" in args[1]


def test_a_place_that_reopened_comes_back(scheduler, db, places):
    places["place-b"] = "OPERATIONAL"

    scheduler.check_locations()

    db.setLocationClosedDown.assert_called_once_with(2, False)


@pytest.mark.parametrize("status", ["CLOSED_TEMPORARILY", None])
def test_anything_else_changes_nothing(scheduler, db, places, status):
    places["place-a"] = places["place-b"] = status

    scheduler.check_locations()

    db.setLocationClosedDown.assert_not_called()


def test_one_google_error_does_not_end_the_check(scheduler, db, places):
    scheduler.helper.google.getBusinessStatus.side_effect = [
        RuntimeError("quota"),
        "OPERATIONAL",
    ]

    scheduler.check_locations()

    db.setLocationClosedDown.assert_called_once_with(2, False)


def test_the_check_only_runs_on_the_first_of_the_month(scheduler, monkeypatch):
    check = MagicMock()
    monkeypatch.setattr(scheduler, "check_locations", check)
    today = MagicMock()
    monkeypatch.setattr("leistungsbot.BotScheduler.datetime", today)

    today.now.return_value = datetime(2026, 8, 2)
    scheduler.check_locations_monthly()
    check.assert_not_called()

    today.now.return_value = datetime(2026, 8, 1)
    scheduler.check_locations_monthly()
    check.assert_called_once_with()
