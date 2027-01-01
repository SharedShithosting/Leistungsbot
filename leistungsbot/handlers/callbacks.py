# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The single entry point for every inline button the bot sends."""

from __future__ import annotations

import json
from datetime import datetime

from leistungsbot import adminlog
from leistungsbot import leistungs_config as lc
from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.BotHelper import is_scratch_id
from leistungsbot.leistungs_returns import LeistungsReturnCodes
from leistungsbot.states import LeistungsState

#: The buttons only an administrator of the leistungschat may press.
#:
#: Mirrors `Commands.Access.ADMIN` on the command that offers the button:
#: everything reached from /leistungspoll, /purge, /closepoll, /sendreminder
#: or /message. The public flows - adding a location, the history, the
#: ratings, and the cancel button - are deliberately not in here.
#:
#: Written without the 🍻 prefix, `callback_query` strips it before matching.
ADMIN_CALLBACKS = frozenset(
    {
        "publish",
        "purge_type",
        "dry_purge",
        "purge",
        "open",
        # the "Nö" next to the open polls, /message's do-not-reply-to-a-poll
        "no",
        "closed",
        "poll_date",
        "open_hours_checked",
        "reserved",
        "noshow",
        "noshow_more",
        "noshow_done",
        "member",
        "role",
        "role_to",
        "suggest",
        "suggest_more",
        "winner",
        "apply",
        "foto",
    },
)

#: Buttons with a method of their own, called with the callback and the value.
#: It returns whether the keyboard stays.
METHODS = {
    "reserved": "press_reserved",
    "noshow": "press_noshow",
    "noshow_more": "press_noshow_more",
    "noshow_done": "press_noshow_done",
    "member": "press_member",
    "role": "press_role",
    "role_to": "press_role_to",
    "rate": "press_rate",
    "stars": "press_stars",
    "rated": "press_rated",
    "upvote": "press_upvote",
    "suggest": "press_suggest",
    "suggest_more": "press_suggest_more",
    "winner": "press_winner",
    "apply": "press_apply",
    "foto": "press_foto",
    "album": "press_album",
    "quotes": "press_quotes",
    "unquote": "press_unquote",
    "paid": "press_paid",
    "unpaid": "press_unpaid",
}

#: What the admin log calls a published leistungstag: the command behind it
PUBLISHED_BY = {
    LeistungsTyp.NORMAL: "leistungspoll",
    LeistungsTyp.KONKURENZ: "konkurrenzpoll",
    LeistungsTyp.ZUSATZ: "zusatzpoll",
    LeistungsTyp.JAHRES: adminlog.JAHRESLEISTUNGSTAG,
}


def names_a_scratch_file(cmd: str, val) -> bool:
    """! Whether a button that needs a scratch file carries a possible one

    True for every other button. See `is_scratch_id`.
    """
    if cmd == "publish":
        return is_scratch_id(val)
    if cmd not in ("search", "select"):
        return True
    return (
        isinstance(val, list)
        and len(val) == 2
        and is_scratch_id(val[0])
        and type(val[1]) is int
        # -1 is "not my location", which only `select` offers
        and val[1] >= (-1 if cmd == "select" else 0)
    )


class CallbackHandlers:
    """The single entry point for every inline button the bot sends."""

    def log_button(self, call, action: str, key: int, **details) -> None:
        """! Logs what a button did to the leistungstag `key`"""
        leistungstag = self.helper.db.getLeistungstag(key)
        self.helper.log_action(
            call.from_user,
            action,
            key,
            location=self.helper.db.getLocationName(leistungstag["location"]),
            **details,
        )

    def end_search(self, call) -> None:
        """! Ends the search of whoever pressed, and no other conversation"""
        who = (call.from_user.id, call.message.chat.id)
        if self.bot.get_state(*who) == LeistungsState.searchLocation.name:
            self.bot.delete_state(*who)

    def ask_which_leistungstag(self, call, question: str, markup) -> None:
        # telegram turns down a keyboard without buttons
        if not markup.keyboard:
            question, markup = "So an Leistungstag hots nu kan gem.", None
        self.bot.send_message(
            call.message.chat.id,
            question,
            reply_markup=markup,
        )

    def press_message(self, call, key: int | None) -> None:
        """! Sends what /message was given, as a reply to `key` or to nothing"""
        original = call.message.reply_to_message
        self.process_generic_leistungsmessage(original, key)
        self.helper.log_action(
            call.from_user,
            "message",
            key,
            text=original.text.strip().split(maxsplit=1)[1],
        )

    def presser_has_permission(self, call) -> bool:
        """! Whether the person who pressed the button may go on

        The presser is `call.from_user`. `call.message` is the message the
        inline keyboard sits on, and the bot sent that one - handing it to
        `sender_has_permission` asks whether the *bot* is an administrator
        of the leistungschat. It is, in the usual setup, so that check said
        yes to everybody. See #99.

        Refuses out loud, so a button that does nothing does not look like a
        bot that is broken.
        """
        if self.helper.user_has_permission(call.from_user.id):
            return True
        self.bot.reply_to(
            call.message,
            "Diese Funktion ist nicht für den Pöbel gedacht.",
        )
        return False

    def unhandled_callback(self, call):
        """! Reports a button press nothing else claimed

        Registered last and without a filter, so it only sees what neither
        the calendar nor `Helper.filter` took - callback data that is not
        the bot's own `{"🍻cmd": value}` json.

        Until #82 `callback_query` was that catch-all by accident: its
        filter evaluated to `None` and telebot dropped it. Giving the filter
        back its `return` would have made a foreign callback disappear
        without a word, so the reporting moved here instead of going away.
        """
        try:
            self.bot.answer_callback_query(call.id, "Copy that")
            self.bot.send_message(
                lc.config["chat_id"],
                f"Hi Devs!!\nHandle this callback\n{call.data}",
            )
        except Exception as error:
            self.helper.report_error(call.message, error)

    def callback_query(self, call):
        try:
            data = json.loads(call.data)
            if len(data) == 0:
                self.bot.answer_callback_query(
                    call.id,
                    "SHHEEEEESH des hod ned funktioniert",
                )
                return
            cmd = [*data][0].replace("🍻", "")
            val = [*data.values()][0]
            self.bot.answer_callback_query(call.id, "Copy that")
            if cmd in ADMIN_CALLBACKS and not self.presser_has_permission(
                call,
            ):
                # the keyboard stays: somebody who may press it still can
                return
            if not names_a_scratch_file(cmd, val):
                self.bot.reply_to(call.message, "Den Knopf kenn i ned.")
                return
            if cmd in METHODS:
                if getattr(self, METHODS[cmd])(call, val):
                    return
            elif cmd == "search":
                self.helper.approve_location(
                    call.message.chat.id,
                    val[0],
                    val[1],
                )
            elif cmd == "select":
                if val[1] < 0:
                    if (self.helper.get_rand_len(val[0])) == 1:
                        self.bot.send_message(
                            call.message.chat.id,
                            "Daun füg a boa mehr infos zu deiner Suche dazua...",
                        )
                    else:
                        self.bot.send_message(
                            call.message.chat.id,
                            "Daun probiern mas numoi...",
                            reply_markup=self.helper.restore_search_location_button(
                                val[0],
                            ),
                        )
                else:
                    res = self.helper.add_location(
                        val[0],
                        val[1],
                        call.from_user.id,
                    )
                    # add_location consumed the scratch file
                    self.forget_scratch(call, val[0])
                    self.end_search(call)
                    if res == LeistungsReturnCodes.DB_DUPLICATE:
                        self.bot.send_message(
                            call.message.chat.id,
                            "Des isch scho drin, du deppata!",
                        )
                    else:
                        self.bot.send_message(
                            call.message.chat.id,
                            "Passt, de Location is jetzt auf da Listn!",
                        )
            elif cmd == "cancel":
                # call.from_user, not call.message.from_user: the message
                # the button sits on was sent by the bot
                self.process_cancel(call.message, call.from_user.id)
            elif cmd == "publish":
                location, typ, when = self.helper.publish_leistungstag(val)
                self.helper.log_action(
                    call.from_user,
                    PUBLISHED_BY[typ],
                    location=location,
                    date=when.strftime(self.helper.dateformat),
                )
                # publish_leistungstag consumed the scratch file
                self.forget_scratch(call, val)
                self.bot.send_message(
                    call.message.chat.id,
                    "Hauma so veröffentlicht",
                )
            elif cmd == "q":
                self.process_search_location(call, call.message.chat.id, val)
            elif cmd == "history_type":
                self.ask_which_leistungstag(
                    call,
                    "Welchen Leistungstag willst da anschaun?",
                    self.helper.leistungstag_history_button(LeistungsTyp(val)),
                )
            elif cmd == "purge_type":
                self.ask_which_leistungstag(
                    call,
                    "Welchen Leistungstag willst löschen?",
                    self.helper.leistungstag_dry_purge_button(
                        LeistungsTyp(val),
                    ),
                )
            elif cmd == "history":
                self.helper.send_history_info(
                    call.message.chat.id,
                    val,
                )
            elif cmd == "dry_purge":
                self.helper.send_purge_info(
                    call.message.chat.id,
                    val,
                )
            elif cmd == "purge":
                # read now, there is nothing left to read afterwards
                doomed = self.helper.db.getLeistungstag(val)
                location = self.helper.db.getLocationName(doomed["location"])
                deleted = self.helper.purge_leistungstag(val)
                self.helper.log_action(
                    call.from_user,
                    "purge",
                    val,
                    location=location,
                    date=doomed["date"].strftime(self.helper.dateformat),
                )
                if deleted:
                    self.bot.send_message(
                        call.message.chat.id,
                        "zack und weg ises",
                    )
                else:
                    self.bot.send_message(
                        call.message.chat.id,
                        "De Nachrichtn muast leida manuell löschen",
                    )
            elif cmd == "location":
                self.helper.send_location_info2(call.message.chat.id, val)
            elif cmd == "open":
                if (
                    self.bot.get_state(
                        call.from_user.id,
                        call.message.chat.id,
                    )
                    == LeistungsState.remindePoll.name
                ):
                    if self.process_reminder(
                        call.message,
                        val,
                        call.from_user.id,
                    ):
                        self.log_button(call, "sendreminder", val)
                elif (
                    self.bot.get_state(
                        call.from_user.id,
                        call.message.chat.id,
                    )
                    == LeistungsState.closePoll.name
                ):
                    self.process_closepoll(
                        call.message,
                        val,
                        user_id=call.from_user.id,
                    )
                    self.log_button(call, "closepoll", val)
                elif (
                    self.bot.get_state(
                        call.from_user.id,
                        call.message.chat.id,
                    )
                    == LeistungsState.sneakyClosePoll.name
                ):
                    self.process_closepoll(
                        call.message,
                        val,
                        True,
                        user_id=call.from_user.id,
                    )
                    self.log_button(call, "sneaky_closepoll", val)
                elif (
                    self.bot.get_state(
                        call.from_user.id,
                        call.message.chat.id,
                    )
                    == LeistungsState.genericLeistungsmessage.name
                ):
                    self.press_message(call, val)
                else:
                    # The keyboard says which poll, the state said what to
                    # do with it - and since #17 a later command ends the
                    # conversation, so the button can outlive its meaning.
                    # Silence here looked like a broken button.
                    self.bot.reply_to(
                        call.message,
                        "I waß nimma, wos i mit dem Poll soi. "
                        "Fang nu amoi vo vorn au.",
                    )
            elif cmd == "closed":
                self.bot.reply_to(
                    call.message,
                    "Der Poll is scho closed. Willst wirklich on den reminden?",
                    reply_markup=self.helper.confirm_leistungstag_button(
                        val,
                    ),
                )
            elif cmd == "no":
                self.press_message(call, val)
            elif cmd == "poll_date":
                if val:
                    if self.poller_of(call):
                        self.check_open_hours_before_sending(
                            call,
                            datetime.strptime(
                                val,
                                self.helper.dateformat,
                            ).date(),
                        )
                else:
                    self.helper.pick_date(call.message.chat.id)
            elif cmd == "open_hours_checked":
                self.process_check_open_hours(call, val)
            else:
                self.bot.send_message(
                    lc.config["chat_id"],
                    f"Hi Devs!!\nHandle this callback\n{cmd}",
                )
            # a double tap finds them gone already
            with self.helper.unchanged_is_fine():
                self.bot.edit_message_reply_markup(
                    call.message.chat.id,
                    call.message.message_id,
                )
        except Exception as error:
            self.helper.report_error(call.message, error)
