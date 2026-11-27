"""Which member of the login the session acts as must never be a guess."""

import httpx
import pytest

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp.client import MultipleMembers, MyClubClient
from myclub_mcp.parse import PageChanged

SECOND = '<a href="https://lepy.myclub.fi/flow/select_account?id=1000002">Testi Lapsi</a>'


def make_client(site, tmp_path=None):
    return MyClubClient(
        "lepy",
        lambda: (EMAIL, PASSWORD),
        cookie_path=(tmp_path / "cookies.json") if tmp_path else None,
        transport=httpx.MockTransport(site),
    )


def two_members(site):
    page = make_fixtures.list_page(make_fixtures.index_entries()).replace("<nav>", "<nav>" + SECOND)
    site.pages["/flow/"] = page
    site.pages["/flow/events"] = page


def test_the_refusal_holds_for_every_later_call():
    site = FakeMyClub()
    two_members(site)
    client = make_client(site)
    with pytest.raises(MultipleMembers):
        client.get("/flow/events")
    sent = len(site.requests)
    for _ in range(3):
        with pytest.raises(MultipleMembers):
            client.get("/flow/events/10857073/edit", {"indication": "yes"}, attendance_event_id=10857073, script=True)
    assert len(site.requests) == sent
    assert site.edits == []


def test_refusal_drops_the_session(tmp_path):
    site = FakeMyClub()
    two_members(site)
    client = make_client(site, tmp_path)
    with pytest.raises(MultipleMembers):
        client.get("/flow/events")
    assert not (tmp_path / "cookies.json").exists()
    assert len(client._http.cookies.jar) == 0


def test_members_are_checked_when_the_session_comes_from_the_cookie_file(tmp_path):
    site = FakeMyClub()
    make_client(site, tmp_path).get("/flow/events")  # signs in with one member, saves cookies
    two_members(site)  # the login gains a second member later
    client = make_client(site, tmp_path)
    with pytest.raises(MultipleMembers) as refusal:
        client.get("/flow/events/10857073/edit", {"indication": "yes"}, attendance_event_id=10857073, script=True)
    assert "Testi Lapsi" in str(refusal.value)
    assert site.edits == []


def test_no_member_found_is_a_changed_page_not_a_go_ahead():
    site = FakeMyClub()
    page = make_fixtures.list_page(make_fixtures.index_entries()).replace("select_account", "something_else")
    site.pages["/flow/"] = page
    with pytest.raises(PageChanged):
        make_client(site).get("/flow/events")
    assert site.edits == []


def test_member_check_costs_one_request_per_process():
    site = FakeMyClub()
    client = make_client(site)
    for _ in range(4):
        client.get("/flow/events")
    assert site.count("GET", "/flow/") == 1


def test_signed_out_answer_401_leads_to_one_sign_in_and_retry():
    site = FakeMyClub()
    client = make_client(site)
    client.get("/flow/events")
    posts = site.count("POST")
    client._http.cookies.clear()
    site.signed_out_status = 401
    html = client.get("/flow/events/details", {"ids": "10857073"}, xhr=True)
    assert 'data-event-id="10857073"' in html
    assert site.count("POST") == posts + 1
