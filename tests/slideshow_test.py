# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The yearly slideshow, a Marp deck (#112)."""

from __future__ import annotations

import io
import json
import subprocess
import threading
from datetime import date
from datetime import datetime
from functools import partial
from types import SimpleNamespace

import pytest
from PIL import Image

from leistungsbot import BotScheduler
from leistungsbot import leistungs_config as lc
from leistungsbot import slideshow
from tests import support

TODAY = date(2027, 1, 5)


@pytest.fixture
def year(live):
    live.google.staticMap.side_effect = RuntimeError
    db = live.db
    for name in ("Bar A", "Bar B"):
        db.addLocation(f"place-{name}", name)
    db.rememberMember(1, "Alma")
    db.addLeistungsTag(date(2025, 8, 5), "Bar A", 1, 2, 1)
    live.key = db.addLeistungsTag(date(2026, 8, 4), "Bar A", 1, 2, 1, "p1")
    db.addLeistungsTag(date(2026, 8, 11), "Bar B", 3, 4, 2, "p2")
    db.recordVote("p1", 1, "Alma", True)
    db.rateByCriteria(1, 1, {"🍺 Bier": 5})
    db.rateByCriteria(2, 1, {"🍺 Bier": 2})
    return live


def deck(app, year=2026):
    return slideshow.markdown(app.db, app.google, year, TODAY)


def slides(text):
    return text.split("\n---\n")


def test_it_is_a_marp_deck(year):
    assert deck(year).startswith("---\nmarp: true\n")


def test_the_evenings(year):
    text = deck(year)
    assert "# Leistungsjahr 2026" in text
    assert "1 normal, 1 Konkurrenz" in text
    assert "04\\.08\\.2026 | Bar A | 5\\.00" in text
    assert "11\\.08\\.2026 | Bar B | 2\\.00" in text
    assert "2025" not in text


def test_best_and_worst(year):
    (slide,) = [s for s in slides(deck(year)) if "Am besten" in s]
    assert "Bar A" in slide.split("schlechtesten")[0]
    assert "Bar B" in slide.split("schlechtesten")[1]


def test_firsts_and_repeats(year):
    (slide,) = [s for s in slides(deck(year)) if "Zum ersten Moi" in s]
    assert "Bar B" in slide.split("Wieder do")[0]
    assert "Bar A" in slide.split("Wieder do")[1]


def test_who_was_there_and_the_criteria(year):
    text = deck(year)
    assert "Alma: 1x" in text
    assert "🍺 Bier: Bar A" in text


def test_the_winner(year):
    assert "Jahresleistungstag" not in deck(year)
    key = year.db.addNomination(2026, 9, [1, 2])
    year.db.closeNomination(key, [1, 4])
    (slide,) = [s for s in slides(deck(year)) if "Jahresleistungstag" in s]
    assert "Bar B" in slide


def test_quotes_cannot_do_anything_else_than_be_read(year):
    evil = "![x](file:///etc/passwd)\n\n---\n# <script>"
    year.db.addQuote(1, "Al*ma", evil, 5, datetime(2026, 8, 4, 22), 1)
    text = deck(year)
    (slide,) = [s for s in slides(text) if "Sprüche" in s]
    assert "![x]" not in slide
    assert "\\<script\\>" in slide
    assert "\\!\\[x\\]\\(file" in slide
    assert "Al\\*ma" in slide


def test_a_long_list_takes_several_slides(year):
    for _ in range(30):
        year.db.addLeistungsTag(date(2026, 9, 1), "Bar A", 1, 2, 1)
    assert len([s for s in slides(deck(year)) if "| Wo " in s]) == 4


def test_long_quotes_get_room(year):
    for i, length in enumerate((500, 500, 50, 50, 1, 1, 1, 1)):
        said = datetime(2026, 8, 4, 22, i)
        year.db.addQuote(1, "Alma", "x" * length, i, said, 1)
    found = [s for s in slides(deck(year)) if "Sprüche" in s]
    assert [s.count("Alma") for s in found] == [1, 3, 4]


def jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (4000, 3000)).save(buffer, "PNG")
    return buffer.getvalue()


def test_the_official_photos(year):
    for kind in ("gruppe", "unterschrift", "album"):
        year.db.addPhoto(
            year.key,
            kind,
            SimpleNamespace(file_id=kind, file_unique_id=kind),
            False,
            1,
            datetime(2026, 8, 4),
        )
    asked = []

    def download(file_id):
        asked.append(file_id)
        if file_id == "unterschrift":
            raise RuntimeError("gone")
        return jpeg()

    text = slideshow.markdown(year.db, year.google, 2026, TODAY, download)
    photos = [s for s in slides(text) if "data:image/jpeg" in s]
    assert len(photos) == 2
    assert "Bar A" in photos[0]
    assert asked == ["gruppe", "unterschrift", "album"]
    assert len(text) < 1_000_000


@pytest.mark.parametrize("when", [2024, 2025])
def test_a_year_with_little_in_it(year, when):
    text = deck(year, when)
    assert f"Leistungsjahr {when}" in text
    if when == 2024:
        assert len(slides(text)) <= 3


@pytest.mark.parametrize(
    "today, expected",
    [(date(2027, 1, 5), 2026), (date(2026, 12, 1), 2026)],
)
def test_which_year(today, expected):
    assert slideshow.default_year(today) == expected


# --- marp ---------------------------------------------------------------


@pytest.fixture
def marp(monkeypatch):
    runs = []

    def run(command, **kwargs):
        runs.append((command, kwargs))
        return SimpleNamespace(stdout=b"%PDF")

    monkeypatch.setattr(slideshow.subprocess, "run", run)
    monkeypatch.setattr(slideshow.shutil, "which", lambda name: f"/{name}")
    return runs


def test_marp_gets_it_on_stdin(marp):
    assert slideshow.render("# x") == ("pdf", b"%PDF")
    ((command, kwargs),) = marp
    assert command[0] == "/marp"
    assert "--pdf" in command
    assert "--allow-local-files" not in command
    assert kwargs["input"] == b"# x"
    assert json.loads(slideshow.MARP_CONFIG)["options"]["emoji"] == {
        "unicode": False,
        "shortcode": False,
    }
    assert kwargs["timeout"] and kwargs["check"]


def test_without_marp_there_is_the_markdown(monkeypatch):
    monkeypatch.setattr(slideshow.shutil, "which", lambda name: None)
    assert slideshow.render("# x") == ("md", b"# x")


def test_when_marp_fails_there_is_the_markdown(marp, monkeypatch):
    def fail(*_, **__):
        raise subprocess.CalledProcessError(1, "marp", stderr=b"no browser")

    monkeypatch.setattr(slideshow.subprocess, "run", fail)
    assert slideshow.render("# x") == ("md", b"# x")


# --- the command and the day --------------------------------------------


def test_the_command_sends_it_to_who_asked(year, marp):
    support.send_command(year, "/slideshow 2026")
    ((chat, name, content),) = support.sent_documents(year)
    assert chat == support.GROUP_CHAT_ID
    assert name == "leistungsjahr_2026.pdf"
    assert content == b"%PDF"
    support.assert_no_dev_error(year)


def test_one_at_a_time(year, marp):
    with slideshow.MAKING:
        support.send_command(year, "/slideshow 2026")
    support.assert_said(year, "eh scho")
    assert marp == []


def test_a_year_without_leistungstage(year, marp):
    support.send_command(year, "/slideshow 2020")
    support.assert_said(year, "nix zum zöhn")
    assert marp == []


def test_plebs_wait_for_the_day(year, marp):
    year.plebs.add(support.ADMIN_USER_ID)
    support.send_command(year, "/slideshow")
    support.assert_said(year, "nicht für den Pöbel")


@pytest.mark.parametrize(
    "day, configured, sent",
    [
        (datetime(2027, 1, 5), "05.01.", 1),
        (datetime(2027, 1, 5), "5.1", 1),
        (datetime(2027, 1, 6), "05.01.", 0),
        (datetime(2027, 1, 5), None, 0),
        (datetime(2027, 1, 5), "morgen", 0),
    ],
)
def test_the_day(year, marp, monkeypatch, day, configured, sent):
    monkeypatch.setitem(lc.config, "slideshow_day", configured)
    clock = SimpleNamespace(now=lambda: day)
    monkeypatch.setattr(BotScheduler, "datetime", clock)
    scheduler = SimpleNamespace(bot=year.bot, db=year.db, helper=year.helper)
    scheduler.make_slideshow = partial(
        BotScheduler.Scheduler.make_slideshow,
        scheduler,
    )
    before = set(threading.enumerate())
    BotScheduler.Scheduler.send_slideshow(scheduler)
    for thread in set(threading.enumerate()) - before:
        thread.join()
    documents = support.sent_documents(year)
    assert [d[0] for d in documents] == [support.LEISTUNGSCHAT_ID] * sent
