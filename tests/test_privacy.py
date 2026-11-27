"""What the program hands to the AI about other people: a name and a role, nothing else.

myClub's participant page carries more for each person (member id, a link to their
contact details, a photo, a shirt number). These tests pin that none of it is passed on.
The fixture page has all of those, with placeholder values.
"""

import json
from datetime import date

import httpx
import pytest

from fake_myclub import EMAIL, PASSWORD, FakeMyClub, fixture
from myclub_mcp import server
from myclub_mcp.client import MyClubClient

EVENT = 10857073
TODAY = date(2026, 11, 27)
STATUSES = ("yes", "queue", "no", "unanswered")
# Present in tests/fixtures/indications.html for every person; must never reach the output.
NOT_PASSED_ON = ("/flow/contacts", "data-member-id", "contact", "avatar", ".jpg", "2000", "1000001")


@pytest.fixture
def client():
    site = FakeMyClub()
    site.pages["/flow/events/10857074/indications"] = fixture("indications.html")
    return MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))


def people(result: dict) -> list[dict]:
    return [person for status in STATUSES for person in result[status]]


def test_the_fixture_page_really_holds_the_extra_data():
    page = fixture("indications.html")
    for marker in ("data-member-id", "data-contact-url", "avatar", "contact-competition-number"):
        assert marker in page


def test_a_participant_is_a_name_and_a_role_and_nothing_else(client):
    result = server.get_participants(client, EVENT)
    assert set(result) == {"event_id", "counts", *STATUSES}
    assert people(result)
    for person in people(result):
        assert set(person) == {"name", "role"}


def test_nothing_else_from_the_participant_page_is_in_the_answer(client):
    text = json.dumps(server.get_participants(client, EVENT), ensure_ascii=False)
    for marker in NOT_PASSED_ON:
        assert marker not in text


def test_the_overview_passes_on_no_more_than_the_single_list(client):
    result = server.attendance_overview(client, "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    listed = [row["participants"] for row in result["events"] if row["participants"]]
    assert listed
    for participants in listed:
        for person in people(participants):
            assert set(person) == {"name", "role"}


def test_an_event_row_has_only_the_documented_fields(client):
    result = server.list_events(client, "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    assert result["events"]
    for event in result["events"]:
        assert set(event) == {
            "id", "date", "weekday", "time", "name", "group", "venue", "category",
            "in_count", "kind", "my_status", "priced", "price", "spots_left",
        }
