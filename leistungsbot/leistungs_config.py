from __future__ import annotations

import argparse
import ipaddress
import os
import sys

import confuse
import platformdirs


class EachOf(confuse.Template):
    """! A list whose items `kind` can read, or just one of them"""

    def __init__(self, kind, name: str) -> None:
        super().__init__()
        self.kind = kind
        self.name = name

    def convert(self, value, view):
        items = value if isinstance(value, (list, tuple)) else [value]
        found = []
        for item in " ".join(map(str, items)).replace(",", " ").split():
            try:
                found.append(self.kind(item))
            except ValueError:
                self.fail(f"{item!r} is not {self.name}", view, True)
        return tuple(found)


template = {
    "sqlite": {
        "path": confuse.Optional(
            str,
            default=str(
                platformdirs.user_data_path("LeistungsBot")
                / "leistungs_db.sqlite",
            ),
        ),
    },
    "google": str,
    "bot_token": str,
    "api_hash": str,
    "api_id": [int, str],
    "chat_id": [int, str],
    "leistungschat_id": [int, str],
    "leistungsadmin_id": [int, str],
    "backupchat_id": confuse.Optional([int, str]),
    # who runs the bot, as telegram user ids
    "owner_ids": confuse.Optional(EachOf(int, "a telegram user id")),
    # the same by name, for as long as there are no ids. Deprecated: somebody
    # else can get hold of a name.
    "usernames": confuse.Optional(confuse.StrSeq(), default=()),
    # whether the bot only stays in the chats it is meant to be in, or in all
    # except for some. See leistungsbot.handlers.gruppen.
    "group_mode": confuse.Optional(
        confuse.Choice(["whitelist", "blacklist"]),
        default="whitelist",
    ),
    # from where the owner console can be opened, like 192.168.0.0/16. From
    # everywhere without it.
    "console_networks": confuse.Optional(
        EachOf(ipaddress.ip_network, "a network"),
    ),
    # how many seats to reserve on top of the yes votes
    "reservation_margin": confuse.Optional(int, default=0),
    # euros per year, without it there are no membership fees
    "membership_fee": confuse.Optional([str, float], default=None),
    # whether members who owe it hear about it in private once a month
    "fee_reminder": confuse.Optional(bool, default=False),
    # without it, leistungsbot.kriterien.DEFAULT
    "rating_criteria": confuse.Optional(confuse.StrSeq(split=False)),
    # the hour at which the evening before is over, for photos and quotes
    "evening_ends": confuse.Optional(int, default=12),
    # day and month, like "05.01.", without it there is only /slideshow
    "slideshow_day": confuse.Optional(str),
    # where the mini app can be reached, an https address. Without it there is
    # no web server.
    "webapp_url": confuse.Optional(str),
    "web_host": confuse.Optional(str, default="127.0.0.1"),
    "web_port": confuse.Optional(int, default=8080),
    # how many of our own reverse proxies a request comes through
    "web_proxies": confuse.Optional(int, default=0),
    # Absent means no calendar is kept, which is what every deployment did
    # before there was one. See leistungsbot.leistungs_calendar.
    "calendar": confuse.Optional(
        {
            "provider": confuse.Optional(str, default="google"),
            "calendar_id": confuse.Optional(str, default=None),
            "credentials": confuse.Optional(str, default=None),
            # no default: an unset zone is answered by TZ, and only then by
            # Europe/Vienna. See leistungs_calendar.default_timezone.
            "timezone": confuse.Optional(str, default=None),
        },
        default=None,
    ),
}

__config = confuse.Configuration("LeistungsBot", __name__)
#: The file LEISTUNGSBOT_CONFIG_FILE names, if it names one
config_file = os.environ.get("LEISTUNGSBOT_CONFIG_FILE")
#: Why that file could not be read. Only `set_args` can tell whether this is
#: a problem: the command line may name another file.
__file_error: confuse.ConfigError | None = None
if config_file:
    try:
        __config.set_file(config_file, base_for_paths=True)
    except confuse.ConfigError as error:
        __file_error = error
__config.set_env()
try:
    config = __config.get(template)  # NOQA
except confuse.ConfigError:
    config = None


def __fail(error: confuse.ConfigError, file: str | None) -> None:
    """! Says what is wrong with the configuration, and ends the program"""
    where = (
        f"Read from: {file}"
        if file
        else "LEISTUNGSBOT_CONFIG_FILE is not set and there is no --config."
    )
    print(
        f"Configuration error: {error}\n{where}\n"
        "Set the key in the config file or as an environment variable, "
        "see BotConfig.example.",
        file=sys.stderr,
    )
    sys.exit(1)


def set_args(namespace: argparse.Namespace, dots: bool = False):
    global config
    file = namespace.config or config_file
    try:
        if namespace.config:
            __config.set_file(
                namespace.config,
                base_for_paths=True,
            )
        elif __file_error:
            raise __file_error
        __config.set_args(namespace, dots)
        config = __config.get(template)  # NOQA
    except confuse.ConfigError as error:
        __fail(error, file)


def __getitem__(self, key):
    return config.get(key)


if __name__ == "__main__":
    print(config["sqlite"]["path"])
