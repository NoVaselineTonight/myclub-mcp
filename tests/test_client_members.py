"""Which member of the login the session acts as must never be a guess."""

import httpx
import pytest

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp.client import MemberNotChosen, MyClubClient
from myclub_mcp.parse import PageChanged


def make_client(site, tmp_path=None):
    return MyClubClient(
        "lepy",
        lambda: (EMAIL, PASSWORD),
        cookie_path=(tmp_path / "cookies.json") if tmp_path else None,
        transport=httpx.MockTransport(site),
    )


def test_until_a_member_is_chosen_every_call_is_refused_without_a_request():
    site = FakeMyClub()
    site.add_member(1000002, "Testi Lapsi")
    client = make_client(site)
    with pytest.raises(MemberNotChosen):
        client.get("/flow/events")
    sent = len(site.requests)
    for _ in range(3):
        with pytest.raises(MemberNotChosen):
            client.get("/flow/events/10857073/edit", {"indication": "yes"}, attendance_event_id=10857073, script=True)
    assert len(site.requests) == sent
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
