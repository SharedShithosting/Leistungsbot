# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The photos of a leistungstag.

Two of them are official, the one of the group and the signature of the cook.
An admin sends them to the bot, and the bot posts them. Whatever people post
in the leistungschat during the evening is collected into an album.
"""

from __future__ import annotations

import logging
import threading
from datetime import date
from datetime import datetime
from datetime import timedelta

from telebot.types import InputMediaDocument
from telebot.types import InputMediaPhoto

from leistungsbot import leistungs_config as lc
from leistungsbot.db_memories import ALBUM
from leistungsbot.db_memories import GROUP
from leistungsbot.db_memories import SIGNATURE
from leistungsbot.rows import Leistungstag

OFFICIAL = {
    GROUP: "Gruppenfoto",
    SIGNATURE: "Unterschrift vom Koch",
}

#: The most telegram takes at once
PAGE = 10

#: Two taps on the same button must not post the photo twice
POSTING = threading.Lock()


def image_of(message):
    """! The picture in a message, and whether it was sent as a file

    @returns `None` if there is none
    """
    if message is None:
        return None
    if message.photo:
        # the same picture in several sizes, the biggest one is last
        return message.photo[-1], False
    document = message.document
    if document and (document.mime_type or "").startswith("image/"):
        return document, True
    return None


class FotoHandlers:
    def photo(self, message):
        image = image_of(message)
        if image is None:
            return
        chat = str(message.chat.id)
        if chat == str(lc.config["leistungschat_id"]):
            self.collect_photo(message, *image)
            return
        try:
            if message.chat.type == "private" or (
                # not every picture in there is meant for the bot
                chat == str(lc.config["leistungsadmin_id"])
                and message.reply_to_message
                and message.reply_to_message.from_user
                and message.reply_to_message.from_user.id
                == self.bot.get_me().id
            ):
                self.ask_what_it_shows(message)
        except Exception as error:
            self.helper.report_error(message, error)

    # ─────────────────────────── the official ones ──────────────────────────

    def ask_what_it_shows(self, message) -> None:
        if self.refused(message):
            return
        db = self.helper.db
        today = datetime.combine(date.today(), datetime.min.time())
        latest = db.getLeistungsTags(max_results=1, before=today)
        if not latest:
            self.bot.reply_to(message, "Do woa nu kan Leistungstag.")
            return
        # There may have been two on the same day, and one the day before that
        # is still asked about.
        day = latest[0].date
        candidates = db.getLeistungstageByDate(day) + [
            leistungstag
            for leistungstag in db.getLeistungstageByDate(
                day - timedelta(days=1),
            )
            or []
            if not OFFICIAL.keys()
            <= {photo["kind"] for photo in db.getPhotos(leistungstag.key)}
        ]
        buttons = []
        for leistungstag in candidates:
            key = leistungstag.key
            there = {photo["kind"] for photo in db.getPhotos(key)}
            for kind, name in OFFICIAL.items():
                label = f"{name} austauschn" if kind in there else name
                if len(candidates) > 1:
                    label += f", {db.getLocationName(leistungstag.location)}"
                buttons.append((label, {"🍻foto": [key, kind]}))
        titles = " oda ".join(map(self.helper.title_of, candidates))
        # a reply, because that is where the button finds the photo again
        self.bot.reply_to(
            message,
            f"Wos is des? Es kummt zum {titles}.",
            reply_markup=self.helper.buttons(
                [*buttons, ("Kans von beide", {"🍻foto": None})],
            ),
        )

    def press_foto(self, call, val) -> bool:
        if val is None:
            return False
        key, kind = val
        image = image_of(call.message.reply_to_message)
        if image is None or kind not in OFFICIAL:
            self.bot.send_message(
                call.message.chat.id,
                "I find des Foto nimma, schicks ma nuamoi.",
            )
            return False
        db = self.helper.db
        leistungstag = db.getLeistungstag(key)
        if leistungstag is None:
            self.bot.send_message(
                call.message.chat.id,
                "Den Leistungstag gibts nimma.",
            )
            return False
        file, document = image
        with POSTING:
            answer = "Des hob i scho."
            if (kind, file.file_unique_id) not in {
                (photo["kind"], photo["file_unique_id"])
                for photo in db.getPhotos(key)
            }:
                send = (
                    self.bot.send_document if document else self.bot.send_photo
                )
                send(
                    lc.config["leistungschat_id"],
                    file.file_id,
                    caption=self.photo_caption(kind, leistungstag),
                )
                db.addPhoto(
                    key,
                    kind,
                    file,
                    document,
                    call.from_user.id,
                    datetime.now(),
                )
                self.helper.log_action(
                    call.from_user,
                    "foto",
                    key,
                    photo=OFFICIAL[kind],
                )
                answer = "Is im Leistungschat!"
        self.bot.send_message(call.message.chat.id, answer)
        return False

    def photo_caption(
        self,
        kind: str,
        leistungstag: Leistungstag,
    ) -> str | None:
        if kind == ALBUM:
            return None
        return f"{OFFICIAL[kind]}, {self.helper.title_of(leistungstag)}"

    # ─────────────────────────────── the album ──────────────────────────────

    def collect_photo(self, message, file, document: bool) -> None:
        """! Never answers: nobody has asked the bot for anything"""
        try:
            sent_at = datetime.fromtimestamp(message.date)
            leistungstag = self.helper.db.getLeistungstagAt(sent_at)
            if leistungstag:
                self.helper.db.addPhoto(
                    leistungstag.key,
                    ALBUM,
                    file,
                    document,
                    None if message.sender_chat else message.from_user.id,
                    sent_at,
                    message.message_id,
                )
        except Exception:
            logging.exception("could not put a photo into the album")

    def album(self, message):
        try:
            if self.not_for_here(message, message.from_user):
                return
            number = self.number_of(message, "/album")
            if number is None:
                return
            leistungstag = self.helper.db.getLeistungstagByNumber(number)
            if leistungstag is None:
                self.bot.reply_to(message, "Den Leistungstag gibts ned.")
                return
            self.send_album(message.chat.id, leistungstag.key)
        except Exception as error:
            self.helper.report_error(message, error)

    def press_album(self, call, val) -> bool:
        if self.not_for_here(call.message, call.from_user):
            return True
        key, start = val
        self.send_album(call.message.chat.id, key, start)
        # the history stays as it is, "the next ten" is over
        return start == 0

    def send_album(self, chat_id, key: int, start: int = 0) -> None:
        """! Sends ten photos, and a button for the next ten

        Telegram takes twenty messages a minute in a group, and every photo
        is one.
        """
        photos = self.helper.db.getPhotos(key)
        page = photos[start : start + PAGE]
        if not page:
            self.bot.send_message(chat_id, "Do hob i kane Fotos.")
            return
        leistungstag = self.helper.db.getLeistungstag(key)
        for document in (False, True):
            self.send_photos(
                chat_id,
                [
                    (
                        photo["file_id"],
                        self.photo_caption(photo["kind"], leistungstag),
                    )
                    for photo in page
                    if photo["document"] == document
                ],
                document,
            )
        shown = start + len(page)
        if shown < len(photos):
            self.bot.send_message(
                chat_id,
                f"{shown} von {len(photos)}",
                reply_markup=self.helper.buttons(
                    [("De nächsten", {"🍻album": [key, shown]})],
                ),
            )

    def send_photos(self, chat_id, photos: list, document: bool) -> None:
        """! @param photos (file id, caption), all of the same sort"""
        if len(photos) == 1:
            # a group needs two
            ((file_id, caption),) = photos
            send = self.bot.send_document if document else self.bot.send_photo
            send(chat_id, file_id, caption=caption)
        elif photos:
            media = InputMediaDocument if document else InputMediaPhoto
            self.bot.send_media_group(
                chat_id,
                [
                    media(file_id, caption=caption)
                    for file_id, caption in photos
                ],
            )

    def same_photo(self, message) -> dict | None:
        """! A photo of the album that was posted more than once"""
        image = image_of(message)
        leistungstag = self.helper.db.getLeistungstagAt(
            datetime.fromtimestamp(message.date),
        )
        if image is None or leistungstag is None:
            return None
        for photo in self.helper.db.getPhotos(leistungstag.key):
            if (photo["kind"], photo["file_unique_id"]) == (
                ALBUM,
                image[0].file_unique_id,
            ):
                return photo
        return None

    def forget_photo(self, message):
        """! /vergiss, as a reply to a photo in the leistungschat"""
        try:
            original = self.answered(message)
            if (
                str(message.chat.id) != str(lc.config["leistungschat_id"])
                or original is None
            ):
                self.bot.reply_to(
                    message,
                    "Schick des im Leistungschat ois Antwort auf des Foto, "
                    "des ausm Album soi.",
                )
                return
            db = self.helper.db
            photo = db.getAlbumPhoto(
                original.message_id,
            ) or self.same_photo(original)
            if photo is None:
                answer = "Des is ned im Album."
            elif photo[
                "sender"
            ] != message.from_user.id and not self.helper.sender_has_permission(
                message,
            ):
                answer = "Nur wer des gschickt hot, und de Admins."
            else:
                db.removePhoto(photo["key"])
                answer = "Is ausm Album draußn."
            self.bot.reply_to(message, answer)
        except Exception as error:
            self.helper.report_error(message, error)
