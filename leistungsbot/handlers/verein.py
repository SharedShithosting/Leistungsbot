# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The Verein: its members, its Vorstand and what its admins did."""

from __future__ import annotations

from leistungsbot import adminlog
from leistungsbot.verein import Role

#: How long a text may be that telegram still takes, with room to spare
MAX_TEXT = 4000


class VereinHandlers:
    """The Verein: its members, its Vorstand and what its admins did."""

    def refused(self, message) -> bool:
        """! Whether the sender may not do this, which they are then told"""
        if self.helper.sender_has_permission(message):
            return False
        self.bot.reply_to(
            message,
            "Diese Funktion ist nicht für den Pöbel gedacht.",
        )
        return True

    # ──────────────────────────────── members ───────────────────────────────

    def members(self, message):
        try:
            if self.refused(message):
                return
            text, markup = self.members_list()
            self.bot.send_message(
                message.chat.id,
                text,
                reply_markup=markup,
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def members_list(self):
        """! The text and the keyboard of /mitglieder"""
        db = self.helper.db
        active = db.getMembers()
        former = db.getMembers(left=True)
        if not active and not former:
            return (
                "Nu kane Mitglieder. Des wird wer, der obstimmt, oda dem du "
                "mit /mitglied auf a Nachricht antwortst.",
                None,
            )

        def day(value):
            return value.strftime(self.helper.dateformat)

        lines = [f"Mitglieder ({len(active)})"]
        lines += [
            f"{m['name']}, dabei seit {day(m['joined'])}" for m in active
        ]
        if former:
            lines += ["", f"Ausgetreten ({len(former)})"]
            lines += [
                f"{m['name']}, {day(m['joined'])} bis {day(m['left'])}"
                for m in former
            ]
        markup = self.helper.buttons(
            [(f"➖ {m['name']}", {"🍻member": m["key"]}) for m in active]
            + [(f"➕ {m['name']}", {"🍻member": m["key"]}) for m in former],
        )
        return "\n".join(lines)[:MAX_TEXT], markup

    def press_member(self, call, key) -> bool:
        member = self.helper.db.getMember(key)
        left = member["left"] is None
        self.helper.db.setMemberLeft(key, left)
        self.helper.log_action(
            call.from_user,
            "mitglieder",
            member=member["name"],
            left=left,
        )
        text, markup = self.members_list()
        with self.helper.unchanged_is_fine():
            self.bot.edit_message_text(
                text,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=markup,
            )
        return True

    def add_member(self, message):
        try:
            if self.refused(message):
                return
            original = message.reply_to_message
            if original is None or original.from_user.is_bot:
                self.bot.reply_to(
                    message,
                    "Schick des ois Antwort auf a Nachricht von dem, "
                    "der Mitglied werdn soi.",
                )
                return
            user = original.from_user
            key = self.helper.db.rememberMember(
                user.id,
                user.full_name,
                seen=False,
            )
            self.helper.db.setMemberLeft(key, False)
            self.helper.log_action(
                message.from_user,
                "mitglied",
                member=user.full_name,
            )
            self.bot.reply_to(message, f"{user.full_name} is dabei!")
        except Exception as error:
            self.helper.report_error(message, error)

    # ─────────────────────────────── Vorstand ───────────────────────────────

    def vorstand(self, message):
        try:
            roles = self.helper.db.getRoles()
            lines = ["Da Vorstand vom Leistungstag", ""]
            for role in Role:
                names = ", ".join(roles.get(role, [])) or "nu neamd"
                if role is Role.RECHNUNGSPRUEFER:
                    lines.append("")
                lines.append(f"{role.title}: {names}")
            self.bot.send_message(message.chat.id, "\n".join(lines))
        except Exception as error:
            self.helper.report_error(message, error)

    def set_vorstand(self, message):
        try:
            if self.refused(message):
                return
            self.bot.send_message(
                message.chat.id,
                "Welches Amt wird neich vergeben?",
                reply_markup=self.helper.buttons(
                    [(role.title, {"🍻role": int(role)}) for role in Role],
                ),
            )
        except Exception as error:
            self.helper.report_error(message, error)

    def press_role(self, call, val) -> bool:
        role = Role(val)
        members = self.helper.db.getMembers()
        if not members:
            self.bot.send_message(
                call.message.chat.id,
                "I kenn nu kane Mitglieder, schau amoi in /mitglieder.",
            )
            return False
        holders = self.helper.db.getRoleHolders(role)
        self.bot.send_message(
            call.message.chat.id,
            f"Wer wird {role.title}? Wer ❌ hot, hots jetzt und gibts ob.",
            reply_markup=self.helper.buttons(
                [
                    (
                        f"{'❌ ' if m['key'] in holders else ''}{m['name']}",
                        {"🍻role_to": [val, m["key"]]},
                    )
                    for m in members
                ],
            ),
        )
        return False

    def press_role_to(self, call, val) -> bool:
        role = Role(val[0])
        member = self.helper.db.getMember(val[1])
        name = member["name"]
        if member["left"]:
            self.bot.send_message(
                call.message.chat.id,
                f"{name} is nimma dabei.",
            )
            return False
        has_it = self.helper.db.toggleRole(role, val[1])
        self.helper.log_action(
            call.from_user,
            "set_vorstand",
            role=role.title,
            member=name,
            holds=has_it,
        )
        self.bot.send_message(
            call.message.chat.id,
            (
                f"{name} is jetzt {role.title}."
                if has_it
                else f"{name} is nimma {role.title}."
            ),
        )
        return False

    # ─────────────────────────────── admin log ──────────────────────────────

    def admin_log(self, message):
        try:
            if self.refused(message):
                return
            arguments = message.text.split()[1:] or ["10"]
            if (
                len(arguments) > 1
                or not arguments[0].isdecimal()
                or not 1 <= int(arguments[0]) <= 100
            ):
                self.bot.reply_to(
                    message,
                    "Wia vü Eintrog? Zwischen 1 und 100, "
                    "oiso zum Beispü /adminlog 20",
                )
                return
            entries = self.helper.db.getAdminLog(int(arguments[0]))
            if not self.is_confidential(message.chat):
                # who has paid how much is not for everybody
                for entry in entries:
                    entry["details"].pop("amount", None)
            lines = [
                adminlog.describe(entry, self.helper.dateformat)
                for entry in entries
            ]
            self.helper.send_lines(
                message.chat.id,
                lines or ["Do hot nu neamd wos ogstöht."],
            )
        except Exception as error:
            self.helper.report_error(message, error)
