"""How the member's own answer shows in the in/out buttons."""

import httpx
import pytest

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp.client import MyClubClient
from myclub_mcp.parse import parse_event_details


def practice(buttons):
    return make_fixtures.event(1, 1796133600, "ti 1.12.", "16:00 - 18:00", "Treenit", "Ryhmä", "Sali",
                               make_fixtures.amount(10), buttons)


def parsed(buttons):
    (event,) = parse_event_details(practice(buttons))
    return event.kind, event.my_status


def test_unanswered():
    assert parsed(make_fixtures.rsvp(1)) == ("rsvp", "unanswered")


def test_marked_in_as_seen_on_the_live_site():
    assert parsed(make_fixtures.rsvp(1, "in")) == ("rsvp", "in")


def test_marked_out_mirror_image():
    assert parsed(make_fixtures.rsvp(1, "out")) == ("rsvp", "out")


def test_marked_in_does_not_depend_on_the_out_buttons_colour():
    html = make_fixtures.rsvp(1, "in").replace("btn btn-light", "btn btn-secondary")
    assert parsed(html) == ("rsvp", "in")


def test_both_buttons_claiming_to_be_chosen_is_unknown():
    html = make_fixtures.rsvp(1, "in").replace('data-indication="no"', 'data-indication="no_response"')
    assert parsed(html) == ("rsvp", "unknown")


def test_unexpected_indication_value_is_not_an_in_out_event():
    html = make_fixtures.rsvp(1).replace('data-indication="yes"', 'data-indication="maybe"')
    assert parsed(html) == ("none", "n/a")


def test_buttons_in_the_wrong_order_are_unknown():
    html = make_fixtures.rsvp(1)
    first, second = html.split("</a>")[0] + "</a>", html.split("</a>")[1] + "</a>"
    swapped = html.replace(first + second, second.replace('<div class="btn-group">', "") + first)
    assert parsed(swapped)[1] in ("unknown", "n/a")


def test_script_requests_ask_for_javascript():
    site = FakeMyClub()
    client = MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))
    client.get("/flow/events/10857073/edit", {"indication": "yes"}, attendance_event_id=10857073, script=True)
    headers = site.headers[-1]
    assert headers["accept"].startswith("text/javascript")
    assert headers["x-requested-with"] == "XMLHttpRequest"
    assert site.edits == [(10857073, "yes")]


def test_edit_is_refused_by_the_gate_for_any_other_event():
    from myclub_mcp.gate import BlockedRequest

    site = FakeMyClub()
    client = MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))
    with pytest.raises(BlockedRequest):
        client.get("/flow/events/10857073/edit", {"indication": "yes"}, attendance_event_id=10857074, script=True)
    with pytest.raises(BlockedRequest):
        client.get("/flow/events/10857073/edit", {"indication": "yes"}, script=True)
    assert site.edits == []
