# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The list of places a leistungstag can go."""

from __future__ import annotations

from datetime import datetime

from leistungsbot.BotHelper import LeistungsTyp
from leistungsbot.states import LeistungsState


class LocationHandlers:
    """The list of places a leistungstag can go."""

    def add_location(self, message):
        try:
            self.bot.set_state(
                message.from_user.id,
                LeistungsState.searchLocation,
                message.chat.id,
            )
            self.bot.send_message(
                message.chat.id,
                "Schick dei location idee muaz",
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def remove_location_handler(self, message):
        try:
            if not self.helper.sender_has_permission(message):
                self.bot.reply_to(
                    message,
                    "Diese Funktion ist nicht für den Pöbel gedacht.",
                )
                return

            self.bot.set_state(
                message.from_user.id,
                LeistungsState.removeLocation,
                message.chat.id,
            )
            self.bot.reply_to(
                message,
                "Welche Location willst löschen?",
                reply_markup=self.helper.location_keyboard(),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def remove_location(self, message):
        try:
            if not self.helper.remove_location(message.text):
                self.bot.reply_to(message, "De Location kenn i ned.")
                return
            self.helper.log_action(
                message.from_user,
                "remove_location",
                location=message.text,
            )
            self.bot.reply_to(message, "Hab de location murz destroyed!")
        except Exception as error:
            self.helper.report_error(message, error)

    def search_location(self, message):
        try:
            self.process_search_location(
                message,
                message.chat.id,
                message.text.strip(),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def rate_location_handler(self, message):
        try:
            if message.chat.type != "private":
                self.helper.bot.reply_to(
                    message,
                    "Und wenn ma des ned im Gruppenchat machen, du Bauernschädl?",
                )
            else:
                leistungstag = self.helper.db.getLeistungsTags(
                    LeistungsTyp.NORMAL,
                    max_results=1,
                    before=datetime.now(),
                )[0]
                self.start_rating(message, message.chat.id, leistungstag)
        except Exception as error:
            self.helper.report_error(message, error)

    def rate_location(self, message):
        try:
            # the text can be anything, the keyboard is only a suggestion
            if message.text.strip() not in self.helper.rating_choices():
                self.bot.send_message(
                    message.chat.id,
                    "Des is ka Bewertung. Nimm ans von de Knöpf do.",
                    reply_markup=self.helper.rating_keyboard(),
                )
                return
            rating = self.helper.get_rating(message.text)
            # the one that was asked about, see `start_rating`
            leistungstag = self.context_of(message).leistungstag
            self.helper.db.rememberMember(
                message.from_user.id,
                message.from_user.full_name,
            )
            try:
                self.helper.db.rateLocationKey(
                    leistungstag["location"],
                    message.from_user.id,
                    rating,
                )
            except BaseException:
                self.bot.send_message(
                    message.chat.id,
                    "WAHLBETRUG!! Du host schomoi obgstimmt.",
                )
            self.bot.delete_state(message.from_user.id)
        except Exception as error:
            self.helper.report_error(message, error)

    def show_locations(self, message):
        try:
            markup = self.helper.virgine_location_button()
            if not markup.keyboard:
                # telegram turns down a keyboard without buttons
                self.bot.reply_to(
                    message,
                    "De Listn is laa. Wast wos? /add_location",
                )
                return
            self.bot.reply_to(
                message,
                "Des san de nächsten Locations",
                reply_markup=markup,
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def press_upvote(self, call, key) -> bool:
        db = self.helper.db
        if db.getLocationInfoByKey(key) is None:
            self.bot.send_message(
                call.message.chat.id,
                "Des Lokal gibts nimma auf da Listn.",
            )
            return False
        member = db.rememberMember(
            call.from_user.id,
            call.from_user.full_name,
        )
        db.toggleLocationVote(key, member)
        self.bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=self.helper.upvote_button(key),
        )
        return True

    def process_search_location(self, update, chat_id, query):
        """! Runs a google search and offers what came back

        @param update The message or button press that asked for the search,
                      so the pickled results can be filed under whoever will
                      have to be cleaned up after (#97)
        @param chat_id Where to answer
        @param query What to look for
        """
        finds, rand_id = self.helper.search_location(query)
        self.remember_scratch(update, rand_id)
        if finds < 1:
            # nothing to pick from, so nothing will ever consume the pickle
            self.helper.discard_rand_file(rand_id)
            self.forget_scratch(update, rand_id)
            self.bot.send_message(
                chat_id,
                f'Wenn i nach "{query}" suach find i nix...vielleicht verschriebn?',
            )
        elif finds == 1:
            self.helper.approve_location(chat_id, rand_id, 0)
        elif finds > 1:
            self.bot.send_message(
                chat_id,
                "Suach da aus wost willst, oda schick ma wos aunders",
                reply_markup=self.helper.search_location_button(rand_id),
            )
