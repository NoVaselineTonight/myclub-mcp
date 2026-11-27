"""A login that holds several members (a parent and a child).

The program acts as the member that was named, never as a guess: it switches with
the account menu's own link, checks on the page that myClub really switched, and
refuses when it cannot tell whom it is acting as.

Switching has not been seen on the live site; tests/fake_myclub.py models the
assumption. What is tested here is that the program's own checks hold.
"""

import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp import attendance, cli, config, server
from myclub_mcp.attendance import PreviewStore, set_my_attendance
from myclub_mcp.client import MemberNotChosen, MyClubClient, MyClubError
from myclub_mcp.parse import PageChanged, parse_members

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=ZoneInfo("Europe/Helsinki"))
PARENT, CHILD = 1000001, 1000002
A = 10857073  # a plain in/out practice on both members' lists
LIST = ("/flow/events", {"display_mode": "list"})


@pytest.fixture
def site():
    fake = FakeMyClub()
    fake.add_member(CHILD, "Testi Lapsi")
    return fake


def make_client(site, tmp_path=None):
    return MyClubClient(
        "lepy",
        lambda: (EMAIL, PASSWORD),
        cookie_path=(tmp_path / "cookies.json") if tmp_path else None,
        transport=httpx.MockTransport(site),
    )


# -- reading the account menu ---------------------------------------------------


def test_the_current_member_is_the_one_whose_link_is_marked_active():
    html = make_fixtures.list_page([], [(PARENT, "Testi Valmentaja"), (CHILD, "Testi Lapsi")], active=CHILD)
    assert [(m.id, m.name, m.active) for m in parse_members(html)] == [
        (PARENT, "Testi Valmentaja", False),
        (CHILD, "Testi Lapsi", True),
    ]


def test_a_member_listed_twice_is_current_if_either_link_says_so():
    # The live page lists every member in the desktop menu and again in the mobile menu.
    html = (
        '<a href="/flow/select_account?id=5">Testi Jäsen</a>'
        '<a class="active nav-link" href="/flow/select_account?id=5">Testi Jäsen</a>'
    )
    assert [(m.id, m.active) for m in parse_members(html)] == [(5, True)]


# -- choosing whom to act as ------------------------------------------------------


def test_a_login_with_two_members_signs_in_and_knows_both(site):
    client = make_client(site)
    assert [(m.id, m.name) for m in client.members_on_login()] == [(PARENT, "Testi Valmentaja"), (CHILD, "Testi Lapsi")]


def test_nothing_is_read_before_a_member_is_chosen(site):
    client = make_client(site)
    with pytest.raises(MemberNotChosen) as refusal:
        client.get(*LIST)
    assert "Testi Valmentaja" in str(refusal.value)
    assert "Testi Lapsi" in str(refusal.value)
    assert site.count("GET", "/flow/events") == 0


def test_naming_a_member_switches_myclub_to_that_member(site):
    client = make_client(site)
    chosen = client.act_as("Testi Lapsi")
    assert (chosen.id, chosen.name) == (CHILD, "Testi Lapsi")
    assert site.selects == [CHILD]
    assert site.active == CHILD
    assert 'id="events"' in client.get(*LIST)


def test_part_of_the_name_in_any_case_is_enough_when_it_fits_one_member(site):
    assert make_client(site).act_as("lapsi").id == CHILD


def test_a_name_that_fits_several_members_is_refused(site):
    client = make_client(site)
    with pytest.raises(MemberNotChosen) as refusal:
        client.act_as("Testi")
    assert "Testi Valmentaja" in str(refusal.value) and "Testi Lapsi" in str(refusal.value)
    assert site.selects == []


def test_a_name_that_fits_nobody_is_refused(site):
    client = make_client(site)
    with pytest.raises(MemberNotChosen) as refusal:
        client.act_as("Joku Muu")
    assert "Testi Lapsi" in str(refusal.value)
    assert site.selects == []


def test_no_name_on_a_login_with_several_members_is_refused(site):
    client = make_client(site)
    with pytest.raises(MemberNotChosen):
        client.act_as(None)
    assert site.selects == []


def test_the_member_myclub_already_shows_as_current_needs_no_switch(site):
    client = make_client(site)
    assert client.act_as("Valmentaja").id == PARENT
    assert site.selects == []
    assert 'id="events"' in client.get(*LIST)


def test_switching_there_and_back(site):
    client = make_client(site)
    client.act_as("Lapsi")
    client.act_as("Valmentaja")
    assert site.selects == [CHILD, PARENT]
    assert site.active == PARENT


def test_a_login_with_one_member_needs_no_name_and_sends_no_switch():
    site = FakeMyClub()
    client = make_client(site)
    assert client.act_as(None).id == PARENT
    assert 'id="events"' in client.get(*LIST)
    assert site.selects == []


def test_a_login_with_one_member_does_not_act_under_someone_elses_name():
    # "Mark my kid in" on a login that only holds the parent must not mark the parent.
    site = FakeMyClub()
    client = make_client(site)
    with pytest.raises(MemberNotChosen) as refusal:
        client.act_as("Testi Lapsi")
    assert "Testi Valmentaja" in str(refusal.value)


def test_a_switch_myclub_did_not_carry_out_is_refused(site):
    site.ignore_select = True
    client = make_client(site)
    with pytest.raises(PageChanged):
        client.act_as("Lapsi")
    with pytest.raises(MemberNotChosen):
        client.get(f"/flow/events/{A}/edit", {"indication": "yes"}, attendance_event_id=A, script=True)
    assert site.edits == []


def test_after_signing_in_again_the_chosen_member_is_selected_again(site):
    client = make_client(site)
    client.act_as("Lapsi")
    client._http.cookies.clear()  # the session ended; the fake starts a new one as the first member
    client.get(*LIST)
    assert site.active == CHILD
    assert site.selects == [CHILD, CHILD]


def test_a_page_showing_another_member_than_the_chosen_one_stops_everything(site):
    client = make_client(site)
    client.act_as("Lapsi")
    site.activate(PARENT)  # switched somewhere else, behind this program's back
    with pytest.raises(MyClubError):
        client.get(*LIST)
    with pytest.raises(MemberNotChosen):
        client.get(f"/flow/events/{A}/edit", {"indication": "yes"}, attendance_event_id=A, script=True)
    assert site.edits == []


def test_a_login_that_gained_a_member_since_the_session_was_saved_asks_who(tmp_path):
    site = FakeMyClub()
    make_client(site, tmp_path).get(*LIST)  # one member: signs in, saves the session
    site.add_member(CHILD, "Testi Lapsi")
    client = make_client(site, tmp_path)
    with pytest.raises(MemberNotChosen):
        client.get(f"/flow/events/{A}/edit", {"indication": "yes"}, attendance_event_id=A, script=True)
    assert site.edits == []


# -- marking in and out -------------------------------------------------------------


def mark(client, store, **kwargs):
    return set_my_attendance(client, [A], "in", now=NOW, sleep=lambda seconds: None, previews=store, **kwargs)


def test_marking_in_reaches_only_the_member_that_was_named(site):
    client, store = make_client(site), PreviewStore()
    client.act_as("Lapsi")
    mark(client, store)
    result = mark(client, store, confirm=True)
    assert result["changes"][0]["result"] == "applied"
    assert site.edit_members == [CHILD]
    assert site.answers_of(CHILD) == {A: "in"}
    assert site.answers_of(PARENT) == {}


def test_a_preview_shown_for_one_member_does_not_let_a_change_through_for_another(site):
    client, store = make_client(site), PreviewStore()
    client.act_as("Lapsi")
    mark(client, store)
    client.act_as("Valmentaja")
    result = mark(client, store, confirm=True)
    assert result["applied"] is False
    assert site.edits == []


# -- the tools Claude sees ------------------------------------------------------------


@pytest.fixture
def mcp(site, tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLUB_MCP_HOME", str(tmp_path))
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True})
    monkeypatch.setattr(attendance, "DEFAULT_PREVIEWS", PreviewStore())
    monkeypatch.setattr(attendance.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(server.time, "sleep", lambda seconds: None)
    client = make_client(site)
    return server.build_server(lambda: client)


def call(mcp, name, **arguments):
    result = asyncio.run(mcp.call_tool(name, arguments))
    assert result.is_error is False
    return json.loads(result.content[0].text)


DECEMBER = {"start": "2026-12-01", "end": "2026-12-31"}


def test_a_tool_call_that_does_not_say_who_is_answered_with_the_names_to_choose_from(mcp, site):
    with pytest.raises(ToolError) as problem:
        asyncio.run(mcp.call_tool("list_events", DECEMBER))
    assert "Testi Valmentaja" in str(problem.value) and "Testi Lapsi" in str(problem.value)
    assert site.count("GET", "/flow/events") == 0


def test_events_are_read_for_the_named_member_and_the_answer_says_whose_they_are(mcp, site):
    site.activate(CHILD)
    site.set_index([entry for entry in make_fixtures.index_entries() if entry["id"] == A])
    site.activate(PARENT)
    answer = call(mcp, "list_events", member="Lapsi", **DECEMBER)
    assert answer["member"] == "Testi Lapsi"
    assert [event["id"] for event in answer["events"]] == [A]


def test_list_members_names_everyone_on_the_login(mcp):
    assert call(mcp, "list_members")["members"] == ["Testi Valmentaja", "Testi Lapsi"]


def test_an_event_on_one_members_list_is_not_opened_for_the_other(mcp, site):
    site.activate(CHILD)
    site.set_index([])  # the child has no events; the practice is on the parent's list only
    site.activate(PARENT)
    assert call(mcp, "get_participants", event_id=A, member="Valmentaja")["event_id"] == A
    with pytest.raises(ToolError):
        asyncio.run(mcp.call_tool("get_participants", {"event_id": A, "member": "Lapsi"}))
    assert site.count("GET", f"/flow/events/{A}/indications") == 1


def test_the_marking_tool_takes_the_member_too(mcp, site):
    site.add_practices(1, first_id=30000000, month="2099-01-01")  # on the parent's list, far in the future
    site.blocks[30000000] = site.blocks[30000000].replace('data-starts-at="17961', 'data-starts-at="4070908800" x="')
    site.set_index([{"id": 30000000, "name": "Treeni 0", "group": "Ryhmä", "venue": "Sali",
                     "month": "2099-01-01", "event_category": "Harjoitus"}])
    arguments = {"event_ids": [30000000], "status": "in", "member": "Valmentaja"}
    assert call(mcp, "set_my_attendance", **arguments)["member"] == "Testi Valmentaja"
    done = call(mcp, "set_my_attendance", confirm=True, **arguments)
    assert done["changes"][0]["result"] == "applied"
    assert site.edit_members == [PARENT]


def test_a_login_with_one_member_works_without_naming_anyone(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLUB_MCP_HOME", str(tmp_path))
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True})
    monkeypatch.setattr(server.time, "sleep", lambda seconds: None)
    client = make_client(FakeMyClub())
    answer = call(server.build_server(lambda: client), "list_events", **DECEMBER)
    assert len(answer["events"]) > 0
    assert "member" not in answer


# -- the commands a person runs ---------------------------------------------------------


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLUB_MCP_HOME", str(tmp_path))
    store = {}
    monkeypatch.setattr(config.keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(config.keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(config.keyring, "delete_password", lambda s, u: store.pop((s, u), None))
    replies = iter(["", EMAIL, ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))
    monkeypatch.setattr(cli, "read_password", lambda prompt="": PASSWORD)
    return tmp_path


def run(argv, site):
    return cli.main(argv, transport=httpx.MockTransport(site))


def test_logging_in_with_two_members_works_and_says_how_to_choose(home, site, capsys):
    assert run(["login"], site) == 0
    out = capsys.readouterr().out
    assert "Testi Valmentaja" in out and "Testi Lapsi" in out
    assert config.load_config()["email"] == EMAIL


def test_check_asks_which_member_without_printing_names(home, site, capsys):
    run(["login"], site)
    capsys.readouterr()
    assert run(["check"], site) == 1
    out = capsys.readouterr().out
    assert "--member" in out
    assert "Testi" not in out


def test_check_for_a_named_member(home, site, capsys):
    run(["login"], site)
    capsys.readouterr()
    assert run(["check", "--member", "Lapsi"], site) == 0
    assert "6 events" in capsys.readouterr().out
    assert site.active == CHILD
