"""The login questions as a person who has never used a terminal meets them."""

import io
import json

import httpx
import pytest

from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp import attendance, cli, config, connect
from myclub_mcp.prompt import read_secret


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLUB_MCP_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def vault(monkeypatch):
    store = {}
    monkeypatch.setattr(config.keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(config.keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(config.keyring, "delete_password", lambda s, u: store.pop((s, u), None))
    return store


def login(monkeypatch, typed, passwords=(PASSWORD,), site=None):
    """Run `login` with these typed answers; closing the window (end of input) after the last one."""
    replies, secrets = iter(typed), iter(passwords)

    def answer(prompt=""):
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr(cli, "read_password", lambda prompt="": next(secrets))
    return cli.main(["login"], transport=httpx.MockTransport(site or FakeMyClub()))


@pytest.mark.parametrize(
    "typed", ["lepy", "LePy", " lepy ", "lepy.myclub.fi", "https://lepy.myclub.fi", "https://lepy.myclub.fi/flow/events", "lepy/"]
)
def test_the_club_can_be_typed_the_way_people_copy_it(home, vault, monkeypatch, typed):
    assert login(monkeypatch, [typed, EMAIL, ""]) == 0
    assert config.load_config()["club"] == "lepy"


def test_a_mistyped_club_is_asked_again_instead_of_ending_the_installation(home, vault, monkeypatch, capsys):
    assert login(monkeypatch, ["le py", "lepy", EMAIL, ""]) == 0
    assert "not a club name" in capsys.readouterr().out


def test_a_wrong_password_gets_another_try(home, vault, monkeypatch, capsys):
    assert login(monkeypatch, ["", EMAIL, "", EMAIL, ""], passwords=("wrong-pw-987", PASSWORD)) == 0
    out = capsys.readouterr().out
    assert "Sign-in failed" in out and "wrong-pw-987" not in out
    assert vault == {("myclub-mcp", EMAIL): PASSWORD}


def test_three_wrong_passwords_stop_and_save_nothing(home, vault, monkeypatch, capsys):
    assert login(monkeypatch, ["", EMAIL] * 3, passwords=("a1", "b2", "c3")) == 1
    assert vault == {} and not (home / "config.json").exists()
    assert "Nothing was saved" in capsys.readouterr().out


def test_an_empty_email_or_password_is_asked_again_and_nothing_is_sent(home, vault, monkeypatch, capsys):
    site = FakeMyClub()
    assert login(monkeypatch, ["", "", "", EMAIL, ""], passwords=(PASSWORD, PASSWORD), site=site) == 0
    assert "needed" in capsys.readouterr().out
    assert len(site.posts) == 1


def test_closing_the_window_at_a_question_is_a_clean_cancel(home, vault, monkeypatch, capsys):
    assert login(monkeypatch, []) == 1
    assert "Cancelled" in capsys.readouterr().out
    assert not (home / "config.json").exists()


@pytest.mark.parametrize("reply", ["en", "nope", "no thanks", "ei kiitos", "nej", "EI"])
def test_anything_that_reads_as_no_does_not_store_the_password(home, vault, monkeypatch, reply):
    assert login(monkeypatch, ["", EMAIL, reply]) == 0
    assert vault == {}


def test_an_unclear_answer_about_staying_logged_in_is_asked_again(home, vault, monkeypatch, capsys):
    assert login(monkeypatch, ["", EMAIL, "x", "0", "n"]) == 0
    assert vault == {}
    assert "y (yes) or n (no)" in capsys.readouterr().out


def test_a_second_person_logging_in_removes_the_first_persons_stored_password(home, vault, monkeypatch):
    assert login(monkeypatch, ["", "first@example.test", ""]) == 0
    assert login(monkeypatch, ["", "second@example.test", ""]) == 0
    assert vault == {("myclub-mcp", "second@example.test"): PASSWORD}


def test_login_over_a_damaged_setup_file_does_not_switch_marking_back_on(home, vault, monkeypatch, capsys):
    broken = '{"club": "lepy", "email": "a@b.fi" "writes_enabled": false}'  # hand edit, comma missing
    (home / "config.json").write_text(broken, encoding="utf-8")
    assert login(monkeypatch, ["", EMAIL, ""]) == 0
    assert attendance.writes_enabled(config.load_config()) is False
    assert (home / "config.json.damaged").read_text(encoding="utf-8") == broken
    assert "switched OFF" in capsys.readouterr().out


def test_no_credential_store_means_logged_in_without_a_stored_password(home, monkeypatch, capsys):
    def unavailable(service, user, password=None):
        raise config.keyring.errors.NoKeyringError("no backend")

    for name in ("set_password", "get_password", "delete_password"):
        monkeypatch.setattr(config.keyring, name, unavailable)
    assert login(monkeypatch, ["", EMAIL, ""]) == 0
    assert config.load_config()["remember"] is False
    assert "not stored" in capsys.readouterr().out


def test_logout_with_an_unreadable_setup_file_does_not_claim_the_password_is_gone(home, vault, capsys):
    (home / "config.json").write_text("{", encoding="utf-8")
    assert cli.main(["logout"]) == 0
    assert "do not know whose" in capsys.readouterr().out


# -- the password prompt -------------------------------------------------------


def typed_secret(keys, pending=lambda: False):
    queue = iter(keys)
    return read_secret("pw: ", lambda: next(queue), lambda: "", io.StringIO(), pending)


def test_the_letter_a_with_grave_is_a_letter_not_an_arrow_key():
    assert typed_secret(["p", "\xe0", "1", "x", "\r"]) == "p\xe01x"


def test_an_arrow_key_is_still_ignored():
    waiting = iter([True])
    assert typed_secret(["p", "\xe0", "K", "x", "\r"], pending=lambda: next(waiting, False)) == "px"


def test_an_emoji_arrives_whole():
    assert typed_secret(["a", "\ud83d", "\ude00", "\r"]) == "a\U0001f600"


# -- adding the server to Claude desktop ---------------------------------------


def test_a_claude_installed_as_a_windows_app_package_gets_the_entry_too(tmp_path, monkeypatch):
    monkeypatch.delenv("MYCLUB_MCP_CLAUDE_CONFIG", raising=False)
    monkeypatch.setattr(connect.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    packaged = tmp_path / "Local" / "Packages" / "Claude_abc123" / "LocalCache" / "Roaming" / "Claude"
    packaged.mkdir(parents=True)
    usual = tmp_path / "Roaming" / "Claude" / "claude_desktop_config.json"
    assert connect.config_paths() == [usual, packaged / "claude_desktop_config.json"]
    assert cli.main(["connect"]) == 0
    for path in connect.config_paths():
        assert json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["myclub"] == connect.entry()


def test_a_config_file_that_cannot_be_written_is_a_sentence_not_a_crash(tmp_path, monkeypatch, capsys):
    blocked = tmp_path / "a-file"
    blocked.write_text("in the way", encoding="utf-8")
    monkeypatch.setenv("MYCLUB_MCP_CLAUDE_CONFIG", str(blocked / "claude_desktop_config.json"))
    assert cli.main(["connect"]) == 1
    out = capsys.readouterr().out
    assert "could not be written" in out and "by hand" in out


def test_connect_says_so_when_claude_desktop_does_not_seem_to_be_installed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MYCLUB_MCP_CLAUDE_CONFIG", str(tmp_path / "Claude" / "claude_desktop_config.json"))
    assert cli.main(["connect"]) == 0
    assert "does not seem to be installed" in capsys.readouterr().out
