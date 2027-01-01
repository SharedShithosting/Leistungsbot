# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Becoming a member: the application, the vote of the admins, the way in.

A bot cannot put anybody into a group. An approved applicant gets a link
instead, and that link only leads to a request to join, which the bot accepts
from them and from nobody else. So it does not matter who else gets hold of
the link.
"""

from __future__ import annotations

import html
import logging
import threading
from datetime import datetime
from datetime import timedelta

from telebot.types import LinkPreviewOptions

from leistungsbot import adminlog
from leistungsbot import leistungs_config as lc
from leistungsbot import mentions
from leistungsbot.db_applications import Status
from leistungsbot.states import LeistungsState

#: How long an application may be. Has to fit into one message, together
#: with who voted for what.
MAX_LENGTH = 1000
#: How long a rejected applicant has to wait, an approval is good for, and
#: an application nobody decides stands in the way of the next one
PAUSE = timedelta(days=30)
LINK_VALID = timedelta(days=7)

#: Two admins may press at the same moment. One after the other, so that the
#: message in the admin group ends up showing the later state.
VOTING = threading.Lock()


class BeitrittHandlers:
    # ───────────────────────────── the applicant ────────────────────────────

    def beitreten(self, message):
        try:
            if message.chat.type != "private":
                self.bot.reply_to(
                    message,
                    "Des geht nur privat, schreib mir direkt.",
                )
                return
            self.start_application(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def application_from_link(self, message) -> bool:
        """! Handles `/start beitreten`, for a link on a website"""
        if (
            message.chat.type != "private"
            or message.text.strip() != "/start beitreten"
        ):
            return False
        self.start_application(message)
        return True

    def start_application(self, message) -> None:
        if not self.may_apply(message):
            return
        self.bot.send_message(
            message.chat.id,
            "Servas! Du wüst zum Leistungstag dazua? Schreib mir in ana "
            "Nachricht, wer du bist und wer di kennt. De Admins sehn des "
            "und dein Telegram-Namen und stimmen daun ob. "
            "Mit /cancel losst as bleibn.",
        )
        self.bot.set_state(
            message.from_user.id,
            LeistungsState.applicationMessage,
            message.chat.id,
        )

    def may_apply(self, message) -> bool:
        """! Whether somebody can apply right now, and tells them if not"""
        user_id = message.from_user.id
        last = self.helper.db.getLastApplication(user_id)
        if self.helper.in_the_leistungschat(user_id):
            if last and last["status"] is Status.APPROVED:
                self.helper.db.applicantJoined(last)
            answer = "Du bist eh scho dabei!"
        elif last is None or last["status"] in (
            Status.JOINED,
            Status.LAPSED,
        ):
            return True
        elif last["status"] is Status.OPEN:
            if datetime.now() - last["created"] > PAUSE:
                self.helper.db.decideApplication(last["key"], Status.LAPSED)
                return self.may_apply(message)
            answer = (
                "Dei Antrag liegt scho bei de Admins. "
                "I meld mi, sobald s' obgstimmt hom."
            )
        elif datetime.now() - last["decided"] > PAUSE:
            return True
        elif last["status"] is Status.APPROVED:
            if not last["ban_lifted"] or not self.helper.is_banned(user_id):
                self.send_invitation(last)
                return False
            answer = (
                "Du bist seit deiner Aufnahme wieder gsperrt wordn. "
                "Mit /kontakt kannst de Admins schreibn."
            )
        else:
            again = (last["decided"] + PAUSE).strftime(self.helper.dateformat)
            answer = (
                "De Admins hom erst vor Kurzem Na gsogt. "
                f"Noch dem {again} kannst as nuamoi probiern."
            )
        self.bot.send_message(message.chat.id, answer)
        return False

    def application_message(self, message):
        try:
            if len(message.text) > MAX_LENGTH:
                self.bot.send_message(
                    message.chat.id,
                    f"Des is z'lang, mehr ois {MAX_LENGTH} Zeichen lest "
                    "kana. Probiers nuamoi kürzer.",
                )
                return
            self.bot.delete_state(message.from_user.id, message.chat.id)
            if not self.may_apply(message):
                return
            user = message.from_user
            key = self.helper.db.addApplication(
                user.id,
                user.full_name,
                user.username,
                message.text,
            )
            try:
                self.post_application(key)
            except Exception:
                # nobody could vote on it, and it would block the next one
                self.helper.db.removeApplication(key)
                raise
            self.bot.send_message(
                message.chat.id,
                "Danke, dei Antrag is bei de Admins! "
                "I meld mi, sobald s' obgstimmt hom.",
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def send_invitation(self, application: dict) -> None:
        """! Sends an approved applicant their way into the leistungschat

        With a ban from earlier the link would lead nowhere.
        """
        self.lift_ban(application)
        link = self.bot.create_chat_invite_link(
            lc.config["leistungschat_id"],
            name=f"Antrag {application['key']}",
            # telebot would send a datetime as a fraction, telegram takes
            # whole seconds
            expire_date=int((datetime.now() + LINK_VALID).timestamp()),
            creates_join_request=True,
        )
        self.bot.send_message(
            application["user_id"],
            "Gratuliere, de Admins hom di aufgnommen! 🍻\n"
            f"Do gehts eine: {link.invite_link}\n"
            "Druck auf „Beitritt anfragen“, i loss di daun glei eine. Da "
            f"Link geht {LINK_VALID.days} Tog und nur für di, mit "
            "/beitreten kriagst an neichn.",
        )

    def join_request(self, request) -> None:
        """! Lets approved applicants in

        Everybody else's request stays as it is: the admins may have links
        of their own.
        """
        try:
            if str(request.chat.id) != str(lc.config["leistungschat_id"]):
                return
            user = request.from_user
            application = self.helper.db.getLastApplication(user.id)
            if (
                application is None
                or application["status"] is not Status.APPROVED
                or datetime.now() - application["decided"] > PAUSE
            ):
                return
            try:
                self.bot.approve_chat_join_request(request.chat.id, user.id)
            except Exception:
                # an admin was faster, or it worked and only the answer of
                # telegram got lost
                if not self.helper.in_the_leistungschat(user.id):
                    raise
            self.helper.db.applicantJoined(application)
        except Exception as error:
            logging.exception("could not let somebody in")
            self.tell_the_admins(
                f"{mentions.mention(self.applicant(request.from_user))} wü "
                "eine, oba i kaun de Anfrage ned annehma. Bitte mochts des "
                "söba, im Leistungschat unter de Beitrittsanfragen.",
            )
            self.tell_the_devs(error)

    def newcomers(self, message):
        """! Notices approved applicants whom an admin has let in"""
        try:
            if str(message.chat.id) != str(lc.config["leistungschat_id"]):
                return
            for user in message.new_chat_members:
                application = self.helper.db.getLastApplication(user.id)
                if application and application["status"] is Status.APPROVED:
                    self.helper.db.applicantJoined(application)
        except Exception as error:
            # not `report_error`, which would answer in the leistungschat
            logging.exception("could not write down who joined")
            self.tell_the_devs(error)

    # ────────────────────────────── the admins ──────────────────────────────

    def applications(self, message):
        """! Posts the open applications once more"""
        try:
            if self.refused(message):
                return
            still_open = 0
            for application in self.helper.db.getOpenApplications():
                key = application["key"]
                with VOTING:
                    # there may be fewer admins than at the last vote
                    self.settle(key, self.chat_admins(), message.from_user)
                    application = self.helper.db.getApplication(key)
                if application["status"] is Status.OPEN:
                    still_open += 1
                self.post_application(key)
            self.bot.reply_to(
                message,
                (
                    f"Offene Anträge in da Admin-Gruppn: {still_open}"
                    if still_open
                    else "Es gibt kane offenen Anträge."
                ),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def post_application(self, key: int) -> None:
        application = self.helper.db.getApplication(key)
        still_open = application["status"] is Status.OPEN
        self.bot.send_message(
            lc.config["leistungsadmin_id"],
            self.application_text(application, self.chat_admins()),
            parse_mode=mentions.PARSE_MODE,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
            reply_markup=self.application_buttons(key) if still_open else None,
        )

    def application_buttons(self, key: int):
        return self.helper.buttons(
            [
                ("✅ Aufnehmen", {"🍻apply": [key, 1]}),
                ("❌ Ablehnen", {"🍻apply": [key, 0]}),
            ],
        )

    def chat_admins(self) -> set[int]:
        """! Who has a vote: the human admins of the leistungschat

        And whoever an owner has made one. Only those who are in the admin
        group as well: the others never see an application, and could make a
        majority impossible.
        """
        admins = self.bot.get_chat_administrators(
            lc.config["leistungschat_id"],
        )
        decided = self.helper.db.getAccessList()
        allowed = {a.user.id for a in admins if not a.user.is_bot}
        allowed |= {user_id for user_id, admin in decided.items() if admin}
        allowed -= {user_id for user_id, admin in decided.items() if not admin}
        voters = {
            user_id
            for user_id in allowed
            if self.helper.in_the_chat(lc.config["leistungsadmin_id"], user_id)
        }
        if not voters:
            raise RuntimeError(
                "no admin of the leistungschat is in the admin group",
            )
        return voters

    def votes_that_count(self, key: int, admins: set[int]) -> list[dict]:
        """! Without those of people who are no longer an admin"""
        return [
            vote
            for vote in self.helper.db.getApplicationVotes(key)
            if vote["user_id"] in admins
        ]

    def applicant(self, user) -> dict:
        return {"user_id": user.id, "name": user.full_name}

    def application_text(self, application: dict, admins: set[int]) -> str:
        """! What the admin group sees, as HTML"""
        handle = (
            f"@{application['username']}"
            if application["username"]
            else application["user_id"]
        )
        lines = [
            f"🙋 {mentions.mention(application)} ({handle}) mecht Mitglied "
            "werdn:",
            "",
            html.escape(application["text"]),
            "",
        ]
        votes = self.votes_that_count(application["key"], admins)
        for label, approve in (("✅ Dafia", True), ("❌ Dagegn", False)):
            names = [v["name"] for v in votes if v["approve"] is approve]
            lines.append(
                f"{label} ({len(names)}): "
                f"{html.escape(', '.join(names)) or 'nu neamd'}",
            )
        lines.append("")
        if application["status"] is Status.OPEN:
            lines.append(
                f"Für de Aufnahme brauchts {majority(len(admins))} vo "
                f"{len(admins)} Admins.",
            )
        elif application["status"] is Status.REJECTED:
            lines.append("Des is obglehnt.")
        elif application["status"] is Status.LAPSED:
            lines.append("Der Antrag is obglaufn.")
        else:
            lines.append("Des is angnommen! 🍻")
        return "\n".join(lines)

    def press_apply(self, call, val) -> bool:
        key, approve = val
        with VOTING:
            admins = self.chat_admins()
            application = self.helper.db.getApplication(key)
            if application is None:
                # telegram took the message after all, see
                # `application_message`
                self.bot.reply_to(call.message, "Den Antrag gibts nimma.")
                return False
            if application["status"] is Status.OPEN:
                self.helper.db.voteOnApplication(
                    key,
                    call.from_user.id,
                    call.from_user.full_name,
                    bool(approve),
                )
                # before the edit: that one may fail, and nobody gets to
                # decide a second time
                self.settle(key, admins, call.from_user)
                application = self.helper.db.getApplication(key)
            # There may be a second message about it, see /antraege. On that
            # one the buttons go once somebody presses them.
            still_open = application["status"] is Status.OPEN
            with self.helper.unchanged_is_fine():
                self.bot.edit_message_text(
                    self.application_text(application, admins),
                    call.message.chat.id,
                    call.message.message_id,
                    parse_mode=mentions.PARSE_MODE,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                    reply_markup=(
                        self.application_buttons(key) if still_open else None
                    ),
                )
        return True

    def settle(self, key: int, admins: set[int], user) -> None:
        """! Decides an application if the votes are in

        @param user Whose doing it is, for the admin log
        """
        status = self.outcome(key, admins)
        if status and self.helper.db.decideApplication(key, status):
            self.announce_decision(
                user,
                self.helper.db.getApplication(key),
            )

    def outcome(self, key: int, admins: set[int]) -> Status | None:
        """! What the votes add up to, `None` while it is still undecided

        More than half of all admins, not of those who voted. It is turned
        down as soon as the others can no longer bring that together.
        """
        votes = self.votes_that_count(key, admins)
        in_favour = sum(vote["approve"] for vote in votes)
        against = len(votes) - in_favour
        if in_favour >= majority(len(admins)):
            return Status.APPROVED
        if len(admins) - against < majority(len(admins)):
            return Status.REJECTED
        return None

    def announce_decision(self, user, application: dict) -> None:
        approved = application["status"] is Status.APPROVED
        self.helper.log_action(
            user,
            adminlog.BEITRITT,
            applicant=application["name"],
            approved=approved,
        )
        try:
            if approved and self.helper.in_the_leistungschat(
                application["user_id"],
            ):
                # an admin did not wait for the vote
                self.helper.db.applicantJoined(application)
                self.bot.send_message(
                    application["user_id"],
                    "Gratuliere, de Admins hom di aufgnommen! 🍻",
                )
            elif approved:
                self.send_invitation(application)
            else:
                self.bot.send_message(
                    application["user_id"],
                    "De Admins hom üba dein Antrag obgstimmt, leida is es "
                    "desmoi nix worn.",
                )
        except Exception as error:
            logging.exception("could not tell an applicant")
            hint = (
                "I brauch im Leistungschat des Recht, Nutzer einzuladen, und "
                "wer scho amoi aussegschmissn wordn is, a des zum Sperren. "
                "Waunn des passt, kriagt de Person mit /beitreten an Link "
                "vo mir."
                if approved
                else "Bitte sogts es da Person söba."
            )
            self.tell_the_admins(
                f"I hob {mentions.mention(application)} ned Bescheid gem "
                f"kennan. {hint}",
            )
            self.tell_the_devs(error)

    def lift_ban(self, application: dict) -> None:
        """! Somebody who was removed once could not use the link

        Until it has worked once. Who is banned after that stays banned:
        the vote was before it.
        """
        if application["ban_lifted"]:
            return
        if self.helper.is_banned(application["user_id"]):
            self.bot.unban_chat_member(
                lc.config["leistungschat_id"],
                application["user_id"],
                only_if_banned=True,
            )
        self.helper.db.banLifted(application["key"])

    def tell_the_admins(self, text: str) -> None:
        """! @param text As HTML. Never raises, this is for reporting."""
        try:
            self.bot.send_message(
                lc.config["leistungsadmin_id"],
                text,
                parse_mode=mentions.PARSE_MODE,
            )
        except Exception:
            logging.exception("could not tell the admins")

    def tell_the_devs(self, error: Exception) -> None:
        try:
            self.bot.send_message(
                lc.config["chat_id"],
                f"Hi Devs!!\nHandle This Error plox\n{error}",
            )
        except Exception:
            logging.exception("could not tell the devs")


def majority(admins: int) -> int:
    """! How many it takes to be more than half"""
    return admins // 2 + 1
