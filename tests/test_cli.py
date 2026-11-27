import json

import httpx
import pytest

from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp import cli, config


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLUB_MCP_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def vault(monkeypatch):
    store = {}

    def delete(service, user):
        if (service, user) not in store:
            raise config.keyring.errors.PasswordDeleteError("nothing stored")
        del store[(service, user)]

    monkeypatch.setattr(config.keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(config.keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(config.keyring, "delete_password", delete)
    return store


def answers(monkeypatch, club="", email=EMAIL, password=PASSWORD, remember=""):
    replies = iter([club, email, remember])

    def typed(prompt=""):
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None  # the person closed the window instead of answering again

    monkeypatch.setattr("builtins.input", typed)
    monkeypatch.setattr(cli, "read_password", lambda prompt="": password)


def run(argv, server):
    return cli.main(argv, transport=httpx.MockTransport(server))


def test_login_stores_password_in_keyring_and_not_in_config(home, vault, monkeypatch, capsys):
    answers(monkeypatch)
    assert run(["login"], FakeMyClub()) == 0
    assert vault == {("myclub-mcp", EMAIL): PASSWORD}
    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert len(saved.pop("login_id")) == 16  # new on every login, tells a running server to start afresh
    assert saved == {"club": "lepy", "email": EMAIL, "remember": True}
    assert PASSWORD not in (home / "config.json").read_text(encoding="utf-8")
    assert PASSWORD not in capsys.readouterr().out


@pytest.mark.parametrize("reply", ["n", "N", "no", "ei", "e"])
def test_login_without_staying_logged_in_stores_no_password(home, vault, monkeypatch, reply):
    answers(monkeypatch, remember=reply)
    assert run(["login"], FakeMyClub()) == 0
    assert vault == {}
    assert config.load_config()["remember"] is False
    assert (home / "cookies.json").exists()


@pytest.mark.parametrize("reply", ["", "y", "Y", "yes", "k", "kyllä"])
def test_login_stays_logged_in_by_default(home, vault, monkeypatch, reply):
    answers(monkeypatch, remember=reply)
    assert run(["login"], FakeMyClub()) == 0
    assert vault == {("myclub-mcp", EMAIL): PASSWORD}


def test_login_without_staying_logged_in_removes_an_earlier_stored_password(home, vault, monkeypatch):
    answers(monkeypatch)
    run(["login"], FakeMyClub())
    answers(monkeypatch, remember="n")
    assert run(["login"], FakeMyClub()) == 0
    assert vault == {}


def test_session_from_a_one_time_login_is_usable_without_a_password(home, vault, monkeypatch):
    answers(monkeypatch, remember="n")
    server = FakeMyClub()
    run(["login"], server)
    client = config.default_client(transport=httpx.MockTransport(server))
    assert 'id="events"' in client.get("/flow/events")
    assert server.count("POST") == 1


def test_ended_session_without_a_stored_password_asks_to_log_in_again(home, vault, monkeypatch):
    answers(monkeypatch, remember="n")
    run(["login"], FakeMyClub())
    (home / "cookies.json").unlink()
    client = config.default_client(transport=httpx.MockTransport(FakeMyClub()))
    with pytest.raises(config.SetupNeeded) as exc:
        client.get("/flow/events")
    assert "login" in str(exc.value)


def test_login_keeps_writes_enabled_if_already_set(home, vault, monkeypatch):
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True, "writes_enabled": True})
    answers(monkeypatch)
    assert run(["login"], FakeMyClub()) == 0
    assert config.load_config()["writes_enabled"] is True


def test_login_with_wrong_password_stores_nothing(home, vault, monkeypatch, capsys):
    answers(monkeypatch, password="wrong-pw-987")
    assert run(["login"], FakeMyClub()) == 1
    assert vault == {}
    assert not (home / "config.json").exists()
    assert not (home / "cookies.json").exists()
    assert "wrong-pw-987" not in capsys.readouterr().out


def test_login_rejects_a_club_name_that_is_not_a_subdomain(home, vault, monkeypatch):
    answers(monkeypatch, club="evil.example/x")
    server = FakeMyClub()
    assert run(["login"], server) == 1
    assert server.requests == []
    assert vault == {}


def test_logout_removes_password_and_session_but_keeps_safety_switches(home, vault, monkeypatch, capsys):
    answers(monkeypatch)
    run(["login"], FakeMyClub())
    saved = config.load_config()
    config.save_config({**saved, "writes_enabled": True})
    assert run(["logout"], FakeMyClub()) == 0
    assert vault == {}
    assert not (home / "cookies.json").exists()
    assert config.load_config()["writes_enabled"] is True
    assert "Logged out" in capsys.readouterr().out


def test_logout_when_nothing_is_stored_is_fine(home, vault):
    assert run(["logout"], FakeMyClub()) == 0


def test_logout_sends_nothing_to_myclub(home, vault, monkeypatch):
    answers(monkeypatch)
    server = FakeMyClub()
    run(["login"], server)
    before = len(server.requests)
    run(["logout"], server)
    assert len(server.requests) == before


def test_check_prints_counts_without_names(home, vault, monkeypatch, capsys):
    answers(monkeypatch)
    server = FakeMyClub()
    run(["login"], server)
    capsys.readouterr()
    assert run(["check"], server) == 0
    out = capsys.readouterr().out
    assert "6 events" in out
    assert "9 in" in out
    assert "Pelaaja" not in out
    assert "Testi" not in out


def test_check_capture_writes_pages(home, vault, monkeypatch, tmp_path):
    answers(monkeypatch)
    server = FakeMyClub()
    run(["login"], server)
    target = tmp_path / "caps"
    assert run(["check", "--capture", str(target)], server) == 0
    assert (target / "events_list.html").exists()
    assert (target / "details.html").exists()
    assert (target / "indications.html").exists()


def test_check_without_setup_explains(home, vault, capsys):
    assert run(["check"], FakeMyClub()) == 1
    assert "login" in capsys.readouterr().out


def test_default_client_reads_password_from_keyring(home, vault):
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True, "writes_enabled": False})
    vault[("myclub-mcp", EMAIL)] = PASSWORD
    server = FakeMyClub()
    client = config.default_client(transport=httpx.MockTransport(server))
    assert 'id="events"' in client.get("/flow/events")
    assert (home / "cookies.json").exists()


def test_default_client_without_stored_password_raises(home, vault):
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True, "writes_enabled": False})
    client = config.default_client(transport=httpx.MockTransport(FakeMyClub()))
    with pytest.raises(config.SetupNeeded):
        client.get("/flow/events")
