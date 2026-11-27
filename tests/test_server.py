import asyncio
from datetime import date

import httpx
import pytest

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub, fixture
from myclub_mcp import server
from myclub_mcp.client import MyClubClient
from myclub_mcp.server import ToolProblem

TODAY = date(2026, 11, 27)


@pytest.fixture
def site():
    fake = FakeMyClub()
    fake.pages["/flow/events/10857074/indications"] = fixture("indications.html")
    return fake


@pytest.fixture
def client(site):
    return MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))


def events(client, start, end, **kwargs):
    kwargs.setdefault("today", TODAY)
    kwargs.setdefault("sleep", lambda seconds: None)
    return server.list_events(client, start, end, **kwargs)


def indication_requests(site):
    return [path for method, _, path in site.requests if path.endswith("/indications")]


def test_list_events_date_window(client, site):
    result = events(client, "2026-12-01", "2026-12-01")
    assert [e["id"] for e in result["events"]] == [10857073, 10857074]


def test_only_events_of_the_asked_months_are_loaded(client, site):
    events(client, "2026-12-01", "2026-12-01")
    assert site.detail_requests == [[10857073, 10857074, 10848559, 11254915, 11512140]]


def test_group_filter_is_applied_before_loading_details(client, site):
    result = events(client, "2026-12-01", "2026-12-31", group="2015")
    assert [e["id"] for e in result["events"]] == [10857074]
    assert site.detail_requests == [[10857074]]


def test_text_filter_is_case_insensitive_and_applied_before_loading(client, site):
    result = events(client, "2026-12-01", "2026-12-31", text="HEITTOkoulu")
    assert [e["id"] for e in result["events"]] == [11254915]
    assert site.detail_requests == [[11254915]]


def test_range_spanning_months_includes_each_month(client, site):
    result = events(client, "2026-08-01", "2026-12-31")
    assert 10848752 in [e["id"] for e in result["events"]]


def test_event_dict_fields(client):
    event = events(client, "2026-12-01", "2026-12-01")["events"][0]
    assert event == {
        "id": 10857073,
        "date": "2026-12-01",
        "weekday": "Tue",
        "time": "16:00 - 18:00",
        "name": "Ryhmä 1: Treenit (laji klo 16-17.15 + oheinen klo 17.15-18.00)",
        "group": "LePy tytöt 2014 treenit",
        "venue": "Leppävaaran liikuntahalli",
        "category": "Harjoitus",
        "in_count": 9,
        "kind": "rsvp",
        "my_status": "unanswered",
        "priced": False,
        "price": None,
        "spots_left": None,
    }


def test_events_are_sorted_by_start_time(client, site):
    site.set_index(list(reversed(make_fixtures.index_entries())))
    result = events(client, "2026-12-01", "2026-12-31")
    dates = [(e["date"], e["id"]) for e in result["events"]]
    assert dates == sorted(dates)


def test_asking_past_the_end_of_the_index_is_reported(client):
    result = events(client, "2026-12-01", "2027-11-27")
    assert result["truncated"] is True
    assert result["covered_from"] == "2026-11-27"
    assert result["covered_to"] == "2026-12-31"
    assert "2026-12-31" in result["note"]


def test_not_truncated_inside_what_myclub_lists(client):
    result = events(client, "2026-12-01", "2026-12-05")
    assert result["truncated"] is False
    assert result["note"] is None


def test_asking_about_the_past_is_reported(client):
    result = events(client, "2026-11-01", "2026-12-01")
    assert result["truncated"] is True
    assert "upcoming" in result["note"]


@pytest.mark.parametrize("start,end", [("1.12.", "2026-12-01"), ("2026-12-01", "tomorrow"), ("", "2026-12-01")])
def test_list_events_bad_date(client, site, start, end):
    with pytest.raises(ToolProblem) as exc:
        events(client, start, end)
    assert "YYYY-MM-DD" in str(exc.value)
    assert site.requests == []


def test_end_before_start(client):
    with pytest.raises(ToolProblem):
        events(client, "2026-12-02", "2026-12-01")


def test_details_are_loaded_ten_at_a_time_with_pauses(client, site):
    site.set_index(site.add_practices(25))
    pauses = []
    result = events(client, "2026-12-01", "2026-12-01", sleep=pauses.append)
    assert [len(batch) for batch in site.detail_requests] == [10, 10, 5]
    assert pauses == [0.5, 0.5]
    assert len(result["events"]) == 25


def test_too_many_matches_asks_to_narrow_before_loading_anything(client, site):
    site.set_index(site.add_practices(121, group="LePy tytöt 2015"))
    with pytest.raises(ToolProblem) as exc:
        events(client, "2026-12-01", "2026-12-31")
    assert "121" in str(exc.value)
    assert "LePy tytöt 2015" in str(exc.value)
    assert site.detail_requests == []


def test_event_that_myclub_does_not_return_is_reported(client, site):
    del site.blocks[10857074]
    result = events(client, "2026-12-01", "2026-12-01")
    assert [e["id"] for e in result["events"]] == [10857073]
    assert result["missing_ids"] == [10857074]


def test_get_participants_shape(client):
    result = server.get_participants(client, 10857073)
    assert result["event_id"] == 10857073
    assert result["counts"] == {"yes": 9, "queue": 0, "no": 2, "unanswered": 3}
    assert result["yes"][0] == {"name": "Pelaaja Yksi", "role": "Pelaaja"}
    assert result["queue"] == []
    assert len(result["no"]) == 2
    assert len(result["unanswered"]) == 3


@pytest.mark.parametrize("bad", [0, -5, "10857073/edit", "abc", None, 1.5, True])
def test_get_participants_rejects_bad_ids(client, site, bad):
    with pytest.raises(ToolProblem):
        server.get_participants(client, bad)
    assert site.requests == []


def test_overview_fetches_each_event_with_a_pause(client, site):
    pauses = []
    result = server.attendance_overview(client, "2026-12-01", "2026-12-01", sleep=pauses.append, today=TODAY)
    assert len(indication_requests(site)) == 2
    assert pauses == [0.5]
    assert [e["id"] for e in result["events"]] == [10857073, 10857074]
    assert result["events"][0]["participants"]["counts"]["yes"] == 9


def test_overview_cap(client, site):
    site.set_index(site.add_practices(41))
    with pytest.raises(ToolProblem) as exc:
        server.attendance_overview(client, "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    assert "40" in str(exc.value)
    assert indication_requests(site) == []


def test_overview_survives_one_unreadable_participant_page(client, site):
    site.pages["/flow/events/10857074/indications"] = "<div>ei oikeuksia</div>"
    result = server.attendance_overview(client, "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    first, second = result["events"]
    assert first["participants"]["counts"]["yes"] == 9
    assert second["participants"] is None
    assert "participant list" in second["participants_error"]


def test_mcp_server_exposes_the_tools():
    tools = asyncio.run(server.build_server(lambda: None).list_tools())
    assert {tool.name for tool in tools} == {
        "list_members",
        "list_events",
        "get_participants",
        "attendance_overview",
        "set_my_attendance",
    }
    for tool in tools:
        assert tool.description


def test_participants_only_for_events_on_your_own_list(client, site):
    site.pages["/flow/events/999/indications"] = fixture("indications.html")
    with pytest.raises(ToolProblem) as exc:
        server.get_participants(client, 999)
    assert "not on your" in str(exc.value)
    assert indication_requests(site) == []


def test_ownership_check_does_not_reload_the_list_every_time(client, site):
    server.get_participants(client, 10857073)
    server.get_participants(client, 10857073)
    assert site.count("GET", "/flow/events") == 1


def test_overview_loads_the_list_once(client, site):
    server.attendance_overview(client, "2026-12-01", "2026-12-01", sleep=lambda s: None, today=TODAY)
    assert site.count("GET", "/flow/events") == 1


def test_missing_events_make_the_answer_incomplete(client, site):
    del site.blocks[10857074]
    result = events(client, "2026-12-01", "2026-12-01")
    assert result["truncated"] is True
    assert "could not be loaded" in result["note"]
