# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""Looking back at the leistungstage that already happened."""

from __future__ import annotations


class HistoryHandlers:
    """Looking back at the leistungstage that already happened."""

    def history(self, message):
        try:
            self.process_history(message)
        except Exception as error:
            self.helper.report_error(message, error)

    def search_history(self, message):
        try:
            query = message.text.partition(" ")[2].strip()
            if query:
                lines = self.found_locations(query)
            else:
                lines = [
                    f"{visit['date'].strftime(self.helper.dateformat)} "
                    f"{visit['name']}"
                    for visit in self.helper.db.getVisits()
                    if visit["date"]
                ] or ["Do woa nu nix."]
            self.helper.send_lines(message.chat.id, lines)
        except Exception as error:
            self.helper.report_error(message, error)

    def found_locations(self, query: str) -> list[str]:
        """! What is known about the locations with `query` in their name

        Compared in python: sqlite only knows that ä and Ä belong together
        when it was built for it.
        """
        found: dict[str, list[dict]] = {}
        for visit in self.helper.db.getVisits():
            if query.casefold() in visit["name"].casefold():
                found.setdefault(visit["name"], []).append(visit)
        if not found:
            return ["Do woan ma nu nie, und auf da Listn stehts a ned."]

        lines = []
        for name, visits in found.items():
            facts = [
                visit["date"].strftime(self.helper.dateformat)
                for visit in visits
                if visit["date"]
            ] or ["auf da Listn, owa do woan ma nu nie"]
            if visits[0]["rating"] is not None:
                facts.append(f"{visits[0]['rating']:.2f}/5")
            if visits[0]["closed_down"]:
                facts.append("für immer zua")
            lines.append(f"{name}: {', '.join(facts)}")
        return lines

    def process_history(self, message):
        self.bot.send_message(
            message.chat.id,
            "Welche Art von Leistungstag willst da anschaun?",
            reply_markup=self.helper.leistungstag_history_type_button(),
        )
