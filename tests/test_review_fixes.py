"""Regression tests for defects found when the program was reviewed before its first public release."""

import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub, fixture
from myclub_mcp import attendance, cli, config, server
from myclub_mcp.attendance import PreviewStore, set_my_attendance
from myclub_mcp.client import LoginFailed, MyClubClient
from myclub_mcp.parse import PageChanged, parse_event_details, parse_members, parse_participants

HOST = "lepy.myclub.fi"
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=ZoneInfo("Europe/Helsinki"))
TODAY = date(2026, 11, 27)
A, B = 10857073, 10857074


def make_client(site, password=PASSWORD, cookie_path=None):
    return MyClubClient("lepy", lambda: (EMAIL, password), cookie_path=cookie_path, transport=httpx.MockTransport(site))


def attend(client, ids, status="in", *, store, **kwargs):
    return set_my_attendance(client, ids, status, now=NOW, sleep=lambda s: None, previews=store, **kwargs)


def indication_requests(site):
    return [path for _, _, path in site.requests if path.endswith("/indications")]


# -- signing in as someone else on the same computer --------------------------


def test_login_checks_the_new_password_even_when_an_old_session_is_still_valid(tmp_path):
    site = FakeMyClub()
    cookies = tmp_path / "cookies.json"
    make_client(site, cookie_path=cookies).login()
    assert cookies.exists()

    second = make_client(site, password="someone-elses-wrong-password", cookie_path=cookies)
    with pytest.raises(LoginFailed):
        second.login()


def test_login_always_submits_the_credentials_it_was_given(tmp_path):
    site = FakeMyClub()
    cookies = tmp_path / "cookies.json"
    make_client(site, cookie_path=cookies).login()
    make_client(site, cookie_path=cookies).login()
    assert len(site.posts) == 2


# -- money ------------------------------------------------------------------


def priced(text):
    block = make_fixtures.event(1, 1796133600, "ti 1.12.", "16:00 - 18:00", "Treenit", "Ryhmä", "Sali",
                                make_fixtures.amount(3), make_fixtures.rsvp(1), "",
                                f"<div><span>Hinta</span> <span>{text}</span></div>")
    (event,) = parse_event_details(block)
    return event.priced, event.price_text


@pytest.mark.parametrize("text", ["1.000,00 €", "2.000 €", "1,000 €", "10.000 €", "1'000.00 €", "1.250,00 €"])
def test_a_thousands_separator_never_reads_as_free_or_as_a_smaller_price(text):
    # Not understood, so "may cost money": the caller then asks for an explicit yes.
    assert priced(text) == (None, None)


def test_an_event_with_such_a_price_is_not_marked_in_without_a_yes_to_the_charge():
    site = FakeMyClub()
    site.blocks[A] = site.blocks[A].replace("Avaa tapahtumasivu", "Leirimaksu 1.000,00 €")
    client, store = make_client(site), PreviewStore()
    preview = attend(client, [A], store=store)
    assert preview["changes"][0]["action"] == "needs_billing_ok"
    attend(client, [A], store=store, confirm=True)
    assert site.edits == []


# -- preview and confirm ------------------------------------------------------


def test_an_event_moved_or_renamed_after_the_preview_is_shown_again_not_applied():
    site = FakeMyClub()
    client, store = make_client(site), PreviewStore()
    attend(client, [A], store=store)
    site.blocks[A] = make_fixtures.event(
        A, 1798524000, "ti 29.12.", "08:00 - 20:00", "Koko päivän turnaus", "Ryhmä", "Toinen kaupunki",
        make_fixtures.amount(1), make_fixtures.rsvp(A),
    )
    result = attend(client, [A], store=store, confirm=True)
    assert site.edits == []
    assert result["applied"] is False
    assert "changed" in result["note"]
    assert result["changes"][0]["time"] == "08:00 - 20:00"


class RedirectsAfterApplying(FakeMyClub):
    """Applies the change, then answers with a redirect to a page this program refuses to open."""

    def _apply(self, eid, new, request):
        super()._apply(eid, new, request)
        return httpx.Response(302, headers={"location": f"/flow/events/{eid}"})


def test_a_refused_redirect_after_the_change_still_gets_read_back():
    site = RedirectsAfterApplying()
    client, store = make_client(site), PreviewStore()
    attend(client, [A], store=store)
    result = attend(client, [A], store=store, confirm=True)
    assert result["changes"][0]["result"] == "applied"
    assert result["changes"][0]["now"] == "in"
    assert ("GET", HOST, f"/flow/events/{A}") not in site.requests  # the redirect was not followed


# -- reading ------------------------------------------------------------------


@pytest.mark.parametrize("status", [403, 404, 500])
def test_one_participant_list_myclub_refuses_does_not_lose_the_others(status):
    site = FakeMyClub()
    site.overrides[(HOST, f"/flow/events/{B}/indications")] = httpx.Response(status)
    result = server.attendance_overview(make_client(site), "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    first, second = result["events"]
    assert first["participants"]["counts"]["yes"] == 9
    assert second["participants"] is None
    assert str(status) in second["participants_error"]


def test_overview_stops_asking_when_myclub_keeps_failing():
    site = FakeMyClub()
    site.set_index(site.add_practices(6))  # none of these has a participant page: every request is a 404
    result = server.attendance_overview(make_client(site), "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    assert len(result["events"]) == 6
    assert len(indication_requests(site)) == server.OVERVIEW_GIVE_UP_AFTER
    assert all(row["participants"] is None for row in result["events"])
    assert "not tried" in result["events"][-1]["participants_error"]


def test_participants_of_an_event_added_a_moment_ago_can_be_read():
    site = FakeMyClub()
    client = make_client(site)
    server.get_participants(client, A)  # fills the short-lived cache of the member's own event ids
    new = site.add_practices(1, first_id=31000000)
    site.set_index(make_fixtures.index_entries() + new)
    site.pages["/flow/events/31000000/indications"] = fixture("indications.html")
    assert server.get_participants(client, 31000000)["counts"]["yes"] == 9


def test_an_unreadable_link_on_the_home_page_is_not_a_member_and_not_a_crash():
    html = '<a href="http://[oops">x</a><a href="/flow/select_account?id=5">Testi Jäsen</a>'
    assert [(member.id, member.name) for member in parse_members(html)] == [(5, "Testi Jäsen")]


def test_a_session_file_that_cannot_be_written_does_not_fail_the_request(tmp_path):
    in_the_way = tmp_path / "a-file"
    in_the_way.write_text("not a folder", encoding="utf-8")
    client = make_client(FakeMyClub(), cookie_path=in_the_way / "cookies.json")
    assert "data-events" in client.get("/flow/events", {"display_mode": "list"})


# -- myClub in another language -------------------------------------------------


def test_participant_page_in_another_language_says_what_to_do():
    html = fixture("indications.html").replace("Osallistuu (9)", "Deltar (9)")
    with pytest.raises(PageChanged) as problem:
        parse_participants(html, 1)
    assert "Finnish" in str(problem.value)


def test_event_list_in_another_language_says_what_to_do():
    site = FakeMyClub()
    for event_id, block in site.blocks.items():
        site.blocks[event_id] = block.replace("En osallistu", "Deltar inte").replace("Osallistun", "Deltar")
    result = server.list_events(make_client(site), "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    assert {event["my_status"] for event in result["events"] if event["kind"] == "rsvp"} == {"unknown"}
    assert "Finnish" in result["note"]


def test_event_list_in_finnish_has_no_such_note():
    result = server.list_events(make_client(FakeMyClub()), "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    assert result["note"] is None


# -- a server that is already running follows who is logged in -------------------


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


def cli_login(monkeypatch, site, email=EMAIL):
    replies = iter(["", email, ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))
    monkeypatch.setattr(cli, "read_password", lambda prompt="": PASSWORD)
    assert cli.main(["login"], transport=httpx.MockTransport(site)) == 0


def running_server(site):
    return server.client_for_current_login(lambda: config.default_client(httpx.MockTransport(site)))


def test_the_running_server_keeps_one_client_while_nothing_changes(home, vault, monkeypatch):
    site = FakeMyClub()
    cli_login(monkeypatch, site)
    get_client = running_server(site)
    assert get_client() is get_client()


def test_the_running_server_stops_at_once_after_logout(home, vault, monkeypatch):
    site = FakeMyClub()
    cli_login(monkeypatch, site)
    get_client = running_server(site)
    get_client().get("/flow/events")  # the server now holds a live session in memory
    assert cli.main(["logout"], transport=httpx.MockTransport(site)) == 0
    sent_before = len(site.requests)
    with pytest.raises(config.SetupNeeded) as problem:
        get_client()
    assert "logged out" in str(problem.value)
    assert len(site.requests) == sent_before


def test_the_running_server_starts_afresh_when_someone_else_logs_in(home, vault, monkeypatch):
    site = FakeMyClub()
    cli_login(monkeypatch, site, email="first@example.test")
    get_client = running_server(site)
    first = get_client()
    previews = attendance.DEFAULT_PREVIEWS
    attend(first, [A], store=previews)
    cli_login(monkeypatch, site, email="second@example.test")
    second = get_client()
    assert second is not first
    # The first person's preview must not let the second person's confirm through.
    assert attend(second, [A], store=previews, confirm=True)["applied"] is False
    assert site.edits == []


def test_logging_in_again_after_logout_works(home, vault, monkeypatch):
    site = FakeMyClub()
    cli_login(monkeypatch, site)
    cli.main(["logout"], transport=httpx.MockTransport(site))
    cli_login(monkeypatch, site)
    assert "signed_out" not in config.load_config()
    assert 'id="events"' in running_server(site)().get("/flow/events")


# -- a damaged setup gives a sentence, not a crash ---------------------------------


@pytest.mark.parametrize("content", ["", "{", "[]", '{"club": "lepy"}', '{"email": "a@b.fi"}', '{"club": "x/y", "email": "a@b.fi"}'])
def test_a_damaged_setup_file_says_to_log_in_again(home, content):
    (home / "config.json").write_text(content, encoding="utf-8")
    with pytest.raises(config.SetupNeeded) as problem:
        config.load_config()
    assert "damaged" in str(problem.value)
    assert config.how_to_log_in() in str(problem.value)


def test_not_set_up_yet_says_how_to_log_in_on_this_computer(home):
    with pytest.raises(config.SetupNeeded) as problem:
        config.load_config()
    assert config.how_to_log_in() in str(problem.value)


def test_without_the_installers_shortcut_the_full_command_is_given(tmp_path, monkeypatch):
    # python is usually not on PATH for someone who used the installer: name this very python.
    python = tmp_path / "venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(config.sys, "executable", str(python))
    assert f'"{python}" -m myclub_mcp login' in config.how_to_log_in()


def test_with_the_windows_installers_shortcut_it_says_to_double_click_it(tmp_path, monkeypatch):
    python = tmp_path / "venv" / "Scripts" / "python.exe"
    (tmp_path / "login.cmd").write_text("@echo off", encoding="utf-8")
    monkeypatch.setattr(config.sys, "executable", str(python))
    monkeypatch.setattr(config.os, "name", "nt")
    assert "Double-click login.cmd" in config.how_to_log_in()
    assert str(tmp_path) in config.how_to_log_in()


def test_a_credential_store_that_fails_says_to_log_in_again(home, monkeypatch):
    def locked(service, user):
        raise config.keyring.errors.KeyringLocked("locked")

    monkeypatch.setattr(config.keyring, "get_password", locked)
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True})
    client = config.default_client(transport=httpx.MockTransport(FakeMyClub()))
    with pytest.raises(config.SetupNeeded) as problem:
        client.get("/flow/events")
    assert "credential store" in str(problem.value)
