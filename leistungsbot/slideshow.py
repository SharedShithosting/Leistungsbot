# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The yearly slideshow: a deck in Markdown, which Marp turns into a pdf.

All the numbers come from `leistungs_statistik`. A "year" is a calendar year,
like everywhere else in the bot.
"""

from __future__ import annotations

import base64
import io
import logging
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import date
from pathlib import Path

from leistungsbot import diagramme
from leistungsbot import leistungs_statistik
from leistungsbot.db_memories import ALBUM
from leistungsbot.leistungs_statistik import TYPES

HEAD = """---
marp: true
lang: de
paginate: true
style: |
  section { font-size: 28px; }
  section img { display: block; margin: 0 auto; }
  table { font-size: 24px; }
---
"""

#: How much fits onto one slide
ROWS = 9
QUOTES = 5
QUOTED = 600
NAMES = 24

#: Telegram takes files up to 50 MB, and nobody looks at more than that
MAX_PHOTOS = 40
ALBUM_PHOTOS = 2
#: What a photo is shrunk to, a slide is 1280 pixels wide
PHOTO_SIZE = (1280, 1280)

#: Otherwise every emoji is a picture that marp loads from a cdn
MARP_CONFIG = '{"options": {"emoji": {"unicode": false, "shortcode": false}}}'
#: Held while one is made. A browser at a time is enough, and so is one of
#: the two threads that answer people.
MAKING = threading.Lock()
#: Seconds marp gets, browser included
TIMEOUT = 180

PUNCTUATION = re.compile(r"([!-/:-@\[-`{-~])")


def default_year(today: date) -> int:
    """! The last one that is over, or as good as over"""
    return today.year if today.month == 12 else today.year - 1


def plain(text) -> str:
    """! Text from people, so that Markdown sees nothing but text in it"""
    return PUNCTUATION.sub(r"\\\1", " ".join(str(text).split()))


def picture(data: bytes, kind: str, options: str = "") -> str:
    """! Embedded, because marp may not read files while it has our text"""
    encoded = base64.b64encode(data).decode()
    return f"![{options}](data:image/{kind};base64,{encoded})"


def pages(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def shrink(data: bytes) -> bytes:
    from PIL import Image
    from PIL import ImageOps

    # turned the way the phone was held
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    image.thumbnail(PHOTO_SIZE)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=80)
    return buffer.getvalue()


class Deck:
    def __init__(self, db, google, year: int, today: date, download) -> None:
        self.db = db
        self.google = google
        self.year = year
        self.download = download
        self.stats = leistungs_statistik.collect(db, year, today)
        self.visits = leistungs_statistik.visits(db, year, today)

    def slides(self) -> list[str]:
        slides = [self.title()]
        for part in (
            self.evenings,
            self.best_and_worst,
            self.criteria,
            self.pubs,
            self.firsts,
            self.attendance,
            self.photos,
            self.quotes,
            self.winner,
        ):
            slides += part()
        return slides

    def title(self) -> str:
        types = ", ".join(
            f"{count} {TYPES.get(type, 'sonstige')}"
            for type, count in self.stats.by_type.items()
        )
        return (
            "<!-- _class: lead -->\n"
            f"# Leistungsjahr {self.year}\n\n"
            f"{self.stats.total} Leistungstage"
            + (f" ({types})" if types else "")
        )

    def evenings(self) -> list[str]:
        rows = [
            f"| {plain(visit.date.strftime('%d.%m.%Y'))} "
            f"| {plain(visit.name)} "
            f"| {'–' if visit.rating is None else plain(f'{visit.rating:.2f}')} |"
            for visit in self.visits
        ]
        return [
            "\n".join(
                [
                    "## Wo ma woan",
                    "",
                    "| Wann | Wo | Monde |",
                    "| --- | --- | --- |",
                    *page,
                ],
            )
            for page in pages(rows, ROWS)
        ]

    def best_and_worst(self) -> list[str]:
        rated = {
            visit.name: visit.rating
            for visit in self.visits
            if visit.rating is not None
        }
        if len(set(rated.values())) < 2:
            return []

        def line(title, rating):
            names = [plain(n) for n, r in rated.items() if r == rating]
            return f"**{title}:** {', '.join(names)} ({rating:.2f})"

        return [
            "## Die Extreme\n\n"
            + line("Am besten", max(rated.values()))
            + "\n\n"
            + line("Am schlechtesten", min(rated.values())),
        ]

    def criteria(self) -> list[str]:
        best = self.stats.best_by_criterion
        if not best:
            return []
        lines = [
            f"- {plain(name)}: {plain(pub.name)} ({pub.rating:.2f})"
            for name, pub in best.items()
        ]
        return ["\n".join(["## Des Beste in jeder Disziplin", "", *lines])]

    def pubs(self) -> list[str]:
        if not self.visits:
            return []
        try:
            png = diagramme.pub_map(self.visits, self.google)
        except Exception:
            logging.exception("no map for the slideshow")
            return []
        return [f"## De Koartn\n\n{picture(png, 'png', 'h:520')}"]

    def firsts(self) -> list[str]:
        new = dict.fromkeys(v.name for v in self.visits if v.first)
        again = dict.fromkeys(v.name for v in self.visits if not v.first)
        lines = []
        for title, names in (("Zum ersten Moi", new), ("Wieder do", again)):
            if names:
                shown = [plain(name) for name in list(names)[:NAMES]]
                if len(names) > NAMES:
                    shown.append(f"und {len(names) - NAMES} mehr")
                lines += [
                    "",
                    f"**{title} ({len(names)}):** {', '.join(shown)}",
                ]
        return ["\n".join(["## Neich und wieder", *lines])] if lines else []

    def attendance(self) -> list[str]:
        attendance = self.stats.attendance
        if not attendance.regulars:
            return []
        lines = [f"Im Schnitt woan ma {attendance.average:.1f}."]
        if attendance.biggest:
            name, day, people = attendance.biggest
            lines += [
                "",
                f"Am meisten, nämlich {people}, am "
                f"{day.strftime('%d.%m.')} in {plain(name)}.",
            ]
        lines.append("")
        lines += [
            f"- {plain(name)}: {times}x" for name, times in attendance.regulars
        ]
        return ["\n".join(["## Wer do woa", "", *lines])]

    def photos(self) -> list[str]:
        if self.download is None:
            return []
        slides = []
        for visit in self.visits:
            photos = self.db.getPhotos(visit.key)
            album = [p for p in photos if p["kind"] == ALBUM]
            official = [p for p in photos if p["kind"] != ALBUM]
            for photo in official + album[:ALBUM_PHOTOS]:
                if len(slides) >= MAX_PHOTOS:
                    return slides
                try:
                    data = shrink(self.download(photo["file_id"]))
                except Exception:
                    # telegram may have forgotten it, and a file may be too
                    # big or no picture at all
                    logging.exception("no photo %s", photo["key"])
                    continue
                slides.append(
                    f"### {plain(visit.name)}, "
                    f"{plain(visit.date.strftime('%d.%m.'))}\n\n"
                    + picture(data, "jpeg", "h:540"),
                )
        return slides

    def quotes(self) -> list[str]:
        slides: list[list[str]] = []
        room = 0
        for quote in self.db.getQuotesOfYear(self.year):
            room -= len(quote["text"])
            if room < 0 or len(slides[-1]) == QUOTES:
                slides.append([])
                room = QUOTED - len(quote["text"])
            slides[-1].append(
                f"> {plain(quote['text'])}\n> — {plain(quote['name'])}\n",
            )
        return [
            "\n".join(["## Sprüche des Jahres", "", *page]) for page in slides
        ]

    def winner(self) -> list[str]:
        winners = self.db.getNominationWinners(self.year)
        if not winners:
            return []
        return [
            "<!-- _class: lead -->\n## Jahresleistungstag\n\n"
            f"# {', '.join(plain(name) for name in winners)}",
        ]


def markdown(
    db,
    google,
    year: int,
    today: date = None,
    download=None,
) -> str:
    """! The deck about a year

    @param download Turns a telegram file id into the file. Without it there
                    are no photos.
    """
    deck = Deck(db, google, year, today or date.today(), download)
    return HEAD + "\n" + "\n\n---\n\n".join(deck.slides()) + "\n"


def render(text: str) -> tuple[str, bytes]:
    """! Has marp make a pdf out of it

    @returns The file extension and the file, which is the Markdown itself
             when there is no marp, or it did not work out
    """
    marp = shutil.which("marp")
    source = text.encode()
    if marp:
        try:
            with tempfile.TemporaryDirectory() as directory:
                config = Path(directory) / "marp.json"
                config.write_text(MARP_CONFIG)
                result = subprocess.run(
                    [marp, "--pdf", "--config-file", str(config), "-o", "-"],
                    input=source,
                    capture_output=True,
                    check=True,
                    timeout=TIMEOUT,
                    cwd=directory,
                )
            return "pdf", result.stdout
        except subprocess.SubprocessError as error:
            logging.error("marp failed: %s %s", error, error.stderr)
    else:
        logging.warning("marp is not installed, sending the markdown")
    return "md", source
