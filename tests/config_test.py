# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What somebody sees who starts the bot without a working config (#54).

In a process of its own each time: the config is read once, at import.
"""

from __future__ import annotations

import os
import subprocess
import sys

COMPLETE = """
google: AIzaFAKE
bot_token: "1:x"
api_hash: x
api_id: 1
chat_id: 1
leistungschat_id: 2
leistungsadmin_id: 3
usernames: [x]
"""

START = (
    "import argparse, sys;"
    "from leistungsbot import leistungs_config as lc;"
    "lc.set_args(argparse.Namespace(config=sys.argv[1] or None));"
    "print('token', lc.config['bot_token'])"
)


def start(tmp_path, env_file=None, config=""):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("LEISTUNGSBOT")
    }
    # where confuse looks for a config nobody mentioned
    env["LEISTUNGSBOTDIR"] = str(tmp_path / "nothing")
    if env_file:
        env["LEISTUNGSBOT_CONFIG_FILE"] = str(env_file)
    return subprocess.run(
        [sys.executable, "-c", START, str(config)],
        env=env,
        capture_output=True,
        text=True,
    )


def test_a_missing_key_is_named(tmp_path):
    file = tmp_path / "bot.yml"
    file.write_text(COMPLETE.replace("bot_token", "bot_tokn"))

    result = start(tmp_path, env_file=file)

    assert result.returncode == 1
    assert "bot_token" in result.stderr
    assert str(file) in result.stderr
    assert "Traceback" not in result.stderr


def test_a_missing_file_is_named(tmp_path):
    result = start(tmp_path, env_file=tmp_path / "gone.yml")

    assert result.returncode == 1
    assert "gone.yml" in result.stderr
    assert "Traceback" not in result.stderr


def test_an_unset_variable_is_mentioned(tmp_path):
    result = start(tmp_path)

    assert result.returncode == 1
    assert "LEISTUNGSBOT_CONFIG_FILE is not set" in result.stderr


def test_a_file_from_the_command_line_is_enough(tmp_path):
    file = tmp_path / "bot.yml"
    file.write_text(COMPLETE)

    result = start(tmp_path, config=file)

    assert result.returncode == 0, result.stderr
    assert "token 1:x" in result.stdout
