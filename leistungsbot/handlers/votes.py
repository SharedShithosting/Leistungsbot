# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What people answer to a leistungstag's poll."""

from __future__ import annotations

import logging

from leistungsbot.BotHelper import COMING


class VoteHandlers:
    """What people answer to a leistungstag's poll."""

    def poll_answers(self, answers) -> None:
        """! Writes a batch of votes down, in the order they were cast

        Runs on the thread that polls telegram, so it must not raise: that
        would take the other updates of the same batch down with it.
        """
        for answer in answers:
            try:
                self.poll_answer(answer)
            except Exception:
                logging.exception("could not record a vote")

    def poll_answer(self, answer) -> None:
        # Somebody voting in the name of a channel is nobody in particular.
        # `user` can be a stand-in account then, the same one for everybody.
        if answer.voter_chat is not None or answer.user is None:
            return
        coming = COMING in answer.option_ids if answer.option_ids else None
        self.helper.db.recordVote(
            answer.poll_id,
            answer.user.id,
            answer.user.full_name,
            coming,
        )
