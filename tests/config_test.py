# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""What somebody sees who starts the bot without a working config (#54).

The config is read once, at import, and the other tests rely on theirs. So
this runs the module again under another name instead of touching that one.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
from types import SimpleNamespace

import pytest

from leistungsbot import leistungs_config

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


@pytest.fixture
def start(tmp_path, monkeypatch, capsys):
    def start(env_file=None, config=None):
        for key in list(os.environ):
            if key.startswith("LEISTUNGSBOT"):
                monkeypatch.delenv(key)
        # where confuse looks for a config nobody mentioned
        monkeypatch.setenv("LEISTUNGSBOTDIR", str(tmp_path / "nothing"))
        if env_file:
            monkeypatch.setenv("LEISTUNGSBOT_CONFIG_FILE", str(env_file))

        spec = importlib.util.spec_from_file_location(
            "a_config_of_its_own",
            leistungs_config.__file__,
        )
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        code = 0
        try:
            fresh.set_args(
                argparse.Namespace(config=config and str(config)),
            )
        except SystemExit as stopped:
            code = stopped.code
        return SimpleNamespace(
            code=code,
            stderr=capsys.readouterr().err,
            config=fresh.config,
        )

    return start


def test_a_missing_key_is_named(tmp_path, start):
    file = tmp_path / "bot.yml"
    file.write_text(COMPLETE.replace("bot_token", "bot_tokn"))

    result = start(env_file=file)

    assert result.code == 1
    assert "bot_token" in result.stderr
    assert str(file) in result.stderr


def test_a_missing_file_is_named(tmp_path, start):
    result = start(env_file=tmp_path / "gone.yml")

    assert result.code == 1
    assert "gone.yml" in result.stderr


def test_an_unset_variable_is_mentioned(start):
    result = start()

    assert result.code == 1
    assert "LEISTUNGSBOT_CONFIG_FILE is not set" in result.stderr


def test_a_file_from_the_command_line_is_enough(tmp_path, start):
    file = tmp_path / "bot.yml"
    file.write_text(COMPLETE)

    result = start(config=file)

    assert result.code == 0, result.stderr
    assert result.config["bot_token"] == "1:x"
