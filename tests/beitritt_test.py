# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""/beitreten: from the application to the leistungschat."""

from __future__ import annotations

from datetime import datetime
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from telebot.apihelper import ApiTelegramException

from leistungsbot.db_applications import Status
from leistungsbot.handlers import beitritt
from tests import support

APPLICANT = 77
ADMINS = [1, 2, 3, 4]
LINK = "https://t.me/+geheim"


@pytest.fixture
def club(live):
    """Four admins, a bot that is one too, and somebody from outside"""
    set_admins(live, ADMINS)
    live.strangers.add(APPLICANT)
    live.bot.create_chat_invite_link.return_value.invite_link = LINK
    return live


def set_admins(app, user_ids) -> None:
    people = [MagicMock(user=MagicMock(id=i, is_bot=False)) for i in user_ids]
    bot = MagicMock(user=MagicMock(id=support.BOT_USER_ID, is_bot=True))
    app.bot.get_chat_administrators.return_value = [*people, bot]


def write(app, text, user_id=APPLICANT):
    return support.send_command(
        app,
        text,
        user_id=user_id,
        chat_id=user_id,
        chat_type="private",
        username=None,
    )


def apply(app, text="I bin da Franz", user_id=APPLICANT) -> None:
    write(app, "/beitreten", user_id)
    write(app, text, user_id)


def vote(app, user_id, approve=1, key=1) -> None:
    support.press(
        app,
        {"🍻apply": [key, approve]},
        user_id=user_id,
        chat_id=support.LEISTUNGSADMIN_ID,
    )


def approve(app) -> None:
    for admin in ADMINS[:3]:
        vote(app, admin)


def knock(app, user_id=APPLICANT, chat_id=support.LEISTUNGSCHAT_ID) -> None:
    """Somebody follows a link and asks to be let in"""
    user = MagicMock(id=user_id, full_name="Franz")
    request = MagicMock(from_user=user)
    request.chat.id = chat_id
    app.bot.process_new_chat_join_request([request])


def status(app, user_id=APPLICANT) -> Status | None:
    application = app.db.getLastApplication(user_id)
    return application and application["status"]


def sent_to(app, chat_id) -> list[str]:
    return [
        call.args[1]
        for call in app.bot.send_message.call_args_list
        if call.args[0] == chat_id
    ]


def post(app) -> str:
    """What the message in the admin group says by now"""
    return app.bot.edit_message_text.call_args.args[0]


def decided_days_ago(app, days) -> None:
    app.db.cursor().execute(
        'UPDATE "applications" SET "decided" = ?;',
        (datetime.now() - timedelta(days=days),),
    )


# --- applying -----------------------------------------------------------


@pytest.mark.parametrize("start", ["/beitreten", "/start beitreten"])
def test_an_application_reaches_the_admin_group(club, start):
    write(club, start)
    write(club, "I bin <b>da Franz")

    (text,) = sent_to(club, support.LEISTUNGSADMIN_ID)
    assert f"tg://user?id={APPLICANT}" in text
    assert "I bin &lt;b&gt;da Franz" in text
    assert "3 vo 4 Admins" in text
    assert status(club) is Status.OPEN
    support.assert_no_dev_error(club)


def test_an_applicant_is_not_a_member_yet(club):
    apply(club)
    approve(club)

    assert club.db.getMembers() == []


def test_it_is_for_private_chats(club):
    support.send_command(club, "/beitreten")
    support.send_command(club, "I bin da Franz")

    support.assert_said(club, "privat")
    assert club.db.getOpenApplications() == []


def test_who_is_in_the_chat_need_not_apply(club):
    club.strangers.clear()

    write(club, "/beitreten")

    support.assert_said(club, "eh scho dabei")
    assert support.state_of(club, APPLICANT, APPLICANT) is None


def test_cancel_sends_nothing(club):
    write(club, "/beitreten")
    write(club, "/cancel")
    write(club, "Doch ned")

    assert status(club) is None


def test_one_application_at_a_time(club):
    apply(club)
    apply(club)

    support.assert_said(club, "liegt scho bei de Admins")
    assert len(club.db.getOpenApplications()) == 1


def test_a_long_text_can_be_shortened(club):
    apply(club, "x" * (beitritt.MAX_LENGTH + 1))
    assert status(club) is None

    write(club, "x" * beitritt.MAX_LENGTH)
    assert status(club) is Status.OPEN


def test_anything_but_text_is_answered(club):
    write(club, "/beitreten")
    photo = support.make_message(
        "",
        user_id=APPLICANT,
        chat_id=APPLICANT,
        chat_type="private",
    )
    photo.content_type = "photo"
    support.send(club, photo)

    support.assert_said(club, "nur an Text")


def test_a_text_that_looks_like_a_date_stays_a_text(club):
    apply(club, "2027-01-01")

    assert "2027-01-01" in sent_to(club, support.LEISTUNGSADMIN_ID)[0]
    support.assert_no_dev_error(club)


def test_an_application_nobody_saw_does_not_block_the_next(club):
    club.bot.get_chat_administrators.side_effect = RuntimeError("timeout")
    apply(club)
    support.assert_said(club, "An error occurred")
    assert status(club) is None

    club.bot.get_chat_administrators.side_effect = None
    apply(club)
    assert status(club) is Status.OPEN


# --- voting -------------------------------------------------------------


def test_half_is_not_a_majority(club):
    apply(club)
    vote(club, 1)
    vote(club, 2)

    assert status(club) is Status.OPEN
    assert "Dafia (2)" in post(club)
    assert support.last_markup_or_none(club) is not None
    club.bot.create_chat_invite_link.assert_not_called()


def test_a_majority_lets_somebody_in(club):
    apply(club)
    approve(club)

    assert status(club) is Status.APPROVED
    assert "angnommen" in post(club)
    edit = club.bot.edit_message_text.call_args
    assert edit.kwargs["reply_markup"] is None
    assert LINK in sent_to(club, APPLICANT)[-1]
    (link,) = club.bot.create_chat_invite_link.call_args_list
    assert link.args == (support.LEISTUNGSCHAT_ID,)
    assert link.kwargs["creates_join_request"] is True
    assert type(link.kwargs["expire_date"]) is int
    assert club.db.getAdminLog(1)[0]["action"] == "beitritt"
    support.assert_no_dev_error(club)


def test_voting_twice_counts_once(club):
    apply(club)
    for _ in range(3):
        vote(club, 1)

    assert status(club) is Status.OPEN
    assert "Dafia (1)" in post(club)


def test_changing_ones_mind(club):
    apply(club)
    vote(club, 1, approve=0)
    vote(club, 1)
    vote(club, 2)
    vote(club, 3)

    assert status(club) is Status.APPROVED


def test_it_is_over_once_a_majority_is_out_of_reach(club):
    apply(club)
    vote(club, 1, approve=0)
    assert status(club) is Status.OPEN
    vote(club, 2, approve=0)

    assert status(club) is Status.REJECTED
    assert "leida" in sent_to(club, APPLICANT)[-1]
    club.bot.create_chat_invite_link.assert_not_called()
    support.assert_no_dev_error(club)


def test_the_applicant_hears_of_it_when_the_edit_fails(club):
    apply(club)
    club.bot.edit_message_text.side_effect = RuntimeError("timeout")
    approve(club)

    assert LINK in sent_to(club, APPLICANT)[-1]


def test_a_button_without_an_application(club):
    vote(club, 1)

    support.assert_said(club, "gibts nimma")
    support.assert_no_dev_error(club)


def test_a_late_vote_changes_nothing(club):
    apply(club)
    approve(club)
    vote(club, 4, approve=0)

    assert status(club) is Status.APPROVED
    assert len(club.db.getApplicationVotes(1)) == 3
    club.bot.create_chat_invite_link.assert_called_once()


def test_only_admins_vote(club):
    apply(club)
    club.plebs.add(5)
    vote(club, 5)

    support.assert_said(club, "nicht für den Pöbel")
    assert club.db.getApplicationVotes(1) == []


def test_a_former_admins_vote_does_not_count(club):
    apply(club)
    vote(club, 1)
    vote(club, 2)
    set_admins(club, [2, 3, 4, 5])
    vote(club, 3)

    assert status(club) is Status.OPEN
    vote(club, 4)
    assert status(club) is Status.APPROVED


def test_admins_outside_the_admin_group_have_no_vote(club):
    """They never see the application"""
    set_admins(club, [*ADMINS, 90, 91, 92])
    club.strangers.update({90, 91, 92})
    apply(club)

    assert "3 vo 4 Admins" in sent_to(club, support.LEISTUNGSADMIN_ID)[0]
    approve(club)
    assert status(club) is Status.APPROVED


def test_fewer_admins_can_make_it_a_majority(club):
    apply(club)
    vote(club, 1)
    vote(club, 2)
    set_admins(club, [1, 2, 3])
    support.send_command(club, "/antraege", user_id=1)

    assert status(club) is Status.APPROVED
    assert LINK in sent_to(club, APPLICANT)[-1]
    support.assert_said(club, "kane offenen")


def test_nothing_is_decided_without_admins(club):
    apply(club)
    set_admins(club, [])
    support.send_command(club, "/antraege", user_id=1)

    assert status(club) is Status.OPEN
    support.assert_said(club, "An error occurred")


@pytest.mark.parametrize(
    "description, known",
    [
        ("Bad Request: user not found", True),
        ("Bad Request: PARTICIPANT_ID_INVALID", True),
        ("Bad Request: member list is inaccessible", False),
    ],
)
def test_not_knowing_who_is_an_admin_is_an_error(club, description, known):
    """Otherwise everybody it does not know lowers the majority"""
    look_up = club.bot.get_chat_member.side_effect

    def chat_member(chat_id, user_id):
        if chat_id == support.LEISTUNGSADMIN_ID and user_id == 4:
            raise ApiTelegramException(
                "getChatMember",
                None,
                {"error_code": 400, "description": description},
            )
        return look_up(chat_id, user_id)

    club.bot.get_chat_member.side_effect = chat_member
    apply(club)

    assert status(club) is (Status.OPEN if known else None)
    if known:
        assert "2 vo 3" in sent_to(club, support.LEISTUNGSADMIN_ID)[0]
    else:
        support.assert_said(club, "An error occurred")


def test_an_application_nobody_decides_can_be_replaced(club):
    apply(club)
    club.db.cursor().execute(
        'UPDATE "applications" SET "created" = ?;',
        (datetime.now() - timedelta(days=31),),
    )
    apply(club, "I bins nuamoi")

    assert [a["text"] for a in club.db.getOpenApplications()] == [
        "I bins nuamoi",
    ]
    assert club.db.getApplication(1)["status"] is Status.LAPSED
    vote(club, 1)
    assert "obglaufn" in post(club)


def test_open_applications_can_be_posted_again(club):
    apply(club)
    support.send_command(club, "/antraege", user_id=1)

    assert len(sent_to(club, support.LEISTUNGSADMIN_ID)) == 2
    support.assert_said(club, "Offene Anträge in da Admin-Gruppn: 1")

    approve(club)
    support.send_command(club, "/antraege", user_id=1)
    support.assert_said(club, "kane offenen")


def test_the_list_is_not_for_everybody(club):
    club.plebs.add(5)
    support.send_command(club, "/antraege", user_id=5)

    support.assert_said(club, "nicht für den Pöbel")


# --- the way in ---------------------------------------------------------


def test_an_approved_applicant_becomes_a_member(club):
    apply(club)
    approve(club)
    knock(club)

    club.bot.approve_chat_join_request.assert_called_once_with(
        support.LEISTUNGSCHAT_ID,
        APPLICANT,
    )
    assert [m["user_id"] for m in club.db.getMembers()] == [APPLICANT]
    assert status(club) is Status.JOINED


def test_nobody_else_gets_in(club):
    apply(club)
    knock(club)
    knock(club, user_id=78)
    approve(club)
    knock(club, user_id=78)
    knock(club, chat_id=-5)

    club.bot.approve_chat_join_request.assert_not_called()


def test_an_approval_is_good_for_one_time(club):
    apply(club)
    approve(club)
    knock(club)
    knock(club)

    club.bot.approve_chat_join_request.assert_called_once()
    write(club, "/beitreten")
    support.assert_said(club, "wer di kennt")


def test_an_approval_runs_out(club):
    apply(club)
    approve(club)
    decided_days_ago(club, 31)
    knock(club)

    club.bot.approve_chat_join_request.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("read timed out"),
        ApiTelegramException(
            "approveChatJoinRequest",
            None,
            {"error_code": 400, "description": "USER_ALREADY_PARTICIPANT"},
        ),
    ],
)
def test_somebody_who_is_in_despite_an_error(club, error):
    apply(club)
    approve(club)
    club.strangers.clear()
    club.bot.approve_chat_join_request.side_effect = error
    knock(club)

    assert status(club) is Status.JOINED
    support.assert_no_dev_error(club)


def test_a_door_that_does_not_open_is_reported(club):
    apply(club)
    approve(club)
    club.bot.approve_chat_join_request.side_effect = ApiTelegramException(
        "approveChatJoinRequest",
        None,
        {"error_code": 400, "description": "CHAT_ADMIN_REQUIRED"},
    )
    knock(club)

    assert status(club) is Status.APPROVED
    assert "Beitrittsanfragen" in sent_to(club, support.LEISTUNGSADMIN_ID)[-1]


def test_a_former_member_returns(club):
    key = club.db.rememberMember(APPLICANT, "Franz")
    club.db.setMemberLeft(key, True)
    club.banned.add(APPLICANT)

    apply(club)
    approve(club)
    knock(club)

    club.bot.unban_chat_member.assert_called_once_with(
        support.LEISTUNGSCHAT_ID,
        APPLICANT,
        only_if_banned=True,
    )
    assert len(club.db.getMembers()) == 1


def test_a_link_that_failed_is_available_later(club):
    club.bot.create_chat_invite_link.side_effect = RuntimeError("no rights")
    apply(club)
    approve(club)
    assert "Nutzer einzuladen" in sent_to(club, support.LEISTUNGSADMIN_ID)[-1]
    assert status(club) is Status.APPROVED

    club.bot.create_chat_invite_link.side_effect = None
    write(club, "/beitreten")
    assert LINK in sent_to(club, APPLICANT)[-1]


def test_a_ban_that_stayed_is_lifted_later(club):
    club.banned.add(APPLICANT)
    club.bot.unban_chat_member.side_effect = RuntimeError("no rights")
    apply(club)
    approve(club)
    assert "Sperren" in sent_to(club, support.LEISTUNGSADMIN_ID)[-1]
    club.bot.create_chat_invite_link.assert_not_called()

    club.bot.unban_chat_member.side_effect = None
    write(club, "/beitreten")
    assert club.bot.unban_chat_member.call_count == 2
    assert LINK in sent_to(club, APPLICANT)[-1]


def test_a_ban_after_the_approval_stays(club):
    apply(club)
    approve(club)
    club.banned.add(APPLICANT)
    write(club, "/beitreten")

    support.assert_said(club, "wieder gsperrt")
    club.bot.unban_chat_member.assert_not_called()
    club.bot.create_chat_invite_link.assert_called_once()


def test_who_was_let_in_before_the_vote_is_a_member_after_it(club):
    apply(club)
    club.strangers.clear()
    approve(club)

    assert status(club) is Status.JOINED
    assert len(club.db.getMembers()) == 1
    club.bot.create_chat_invite_link.assert_not_called()
    support.assert_no_dev_error(club)


@pytest.mark.parametrize("chat_id", [support.LEISTUNGSCHAT_ID, -5])
def test_somebody_an_admin_let_in(club, chat_id):
    apply(club)
    approve(club)
    message = support.make_message("", user_id=1, chat_id=chat_id)
    message.content_type = "new_chat_members"
    message.new_chat_members = [MagicMock(id=APPLICANT), MagicMock(id=78)]
    support.send(club, message)

    there = chat_id == support.LEISTUNGSCHAT_ID
    assert status(club) is (Status.JOINED if there else Status.APPROVED)
    assert len(club.db.getMembers()) == there
    support.assert_no_dev_error(club)


def test_after_a_no_there_is_a_pause(club):
    apply(club)
    vote(club, 1, approve=0)
    vote(club, 2, approve=0)
    write(club, "/beitreten")
    support.assert_said(club, "erst vor Kurzem")

    decided_days_ago(club, 31)
    apply(club)
    assert status(club) is Status.OPEN


def test_whoever_may_press_the_button_has_a_vote(club):
    """What an owner has decided in the console goes for this as well"""
    club.helper.db.setAccess(1, False)
    club.helper.db.setAccess(5, True)
    # not in the admin group, so they never see what it is about
    club.helper.db.setAccess(APPLICANT, True)

    assert club.chat_admins() == {2, 3, 4, 5}
