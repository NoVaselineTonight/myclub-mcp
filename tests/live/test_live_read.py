"""Read-only tests against the real myClub, using the login stored on this computer.

Run:  python -m pytest tests/live --live -s -q

Nothing here changes anything. Output is counts only: no names are printed.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from myclub_mcp import attendance, config, server

from stdio import StdioServer

pytestmark = pytest.mark.live

HELSINKI = ZoneInfo("Europe/Helsinki")
KINDS = {"rsvp", "signup", "closed", "none"}
ALLOWED_PATHS = [
    r"/login",
    r"/flow/login",
    r"/flow/user_session",
    r"/flow/",
    r"/flow/events",
    r"/flow/events/details",
    r"/flow/events/\d+/indications",
]


@pytest.fixture(scope="session")
def live():
    client = config.default_client()
    log: list[tuple[str, str, str]] = []
    client._http.event_hooks["request"].append(lambda request: log.append((request.method, request.url.host, request.url.path)))
    return client, log


@pytest.fixture(scope="session")
def client(live):
    return live[0]


@pytest.fixture(scope="session")
def index(client):
    return server.load_index(client)


@pytest.fixture(scope="session")
def season(client, index):
    started = time.time()
    events, missing = server.load_details(client, index, time.sleep)
    print(f"\n[live] loaded details for {len(events)} of {len(index)} events in {time.time() - started:.0f}s")
    return events, missing


def test_index_is_sane(index):
    assert index, "myClub lists no events for this login"
    assert len({entry.id for entry in index}) == len(index)
    assert all(entry.month.day == 1 for entry in index)
    assert all(entry.name and entry.group for entry in index)
    print(f"\n[live] index: {len(index)} events, months {min(e.month for e in index)}..{max(e.month for e in index)}")
    print(f"[live] categories: {dict(Counter(e.category for e in index))}")
    print(f"[live] groups: {len({e.group for e in index})}")


def test_every_listed_event_has_details(season):
    _events, missing = season
    assert missing == []


def test_event_dates_fall_in_the_month_the_index_says(season, index):
    """list_events prefilters by the index month, so the two must agree."""
    events, _ = season
    months = {entry.id: entry.month for entry in index}
    wrong = [e.id for e in events if e.starts_at.date().replace(day=1) != months[e.id]]
    assert wrong == []


def test_every_event_is_understood(season):
    events, _ = season
    now = datetime.now(HELSINKI)
    kinds = Counter(e.kind for e in events)
    statuses = Counter(e.my_status for e in events if e.kind == "rsvp")
    print(f"\n[live] kinds: {dict(kinds)}")
    print(f"[live] my status on in/out events: {dict(statuses)}")
    print(f"[live] priced: {dict(Counter(str(e.priced) for e in events))}")
    assert set(kinds) <= KINDS
    assert statuses.get("unknown", 0) == 0, "an in/out event has button markup the parser does not understand"
    assert all(e.name and e.group and e.time_text for e in events)
    assert all(e.starts_at.tzinfo is not None for e in events)

    later = [e for e in events if e.starts_at > now + timedelta(days=2) and e.kind == "none"]
    print(f"[live] future events without recognised buttons: {len(later)}")


def test_participant_lists_agree_with_the_in_count(client, season):
    events, _ = season
    now = datetime.now(HELSINKI)
    upcoming = sorted((e for e in events if e.starts_at > now), key=lambda e: e.starts_at)
    by_group: dict[str, list] = {}
    for event in upcoming:
        by_group.setdefault(event.group, []).append(event)
    sample = [event for group in by_group.values() for event in group[:3]][:24]
    assert sample

    checked = Counter()
    for event in sample:
        time.sleep(0.5)
        people = server.get_participants(client, event.id)
        counts = people["counts"]
        checked["events"] += 1
        checked["with_no"] += bool(counts["no"])
        checked["with_unanswered"] += bool(counts["unanswered"])
        if event.in_count is not None:
            assert counts["yes"] == event.in_count, f"event {event.id}: list has {counts['yes']}, page says {event.in_count}"
        assert all(person["name"] for group in ("yes", "queue", "no", "unanswered") for person in people[group])
    print(f"\n[live] participants checked: {dict(checked)}")


def test_list_events_for_the_next_two_weeks(client):
    today = datetime.now(HELSINKI).date()
    result = server.list_events(client, today.isoformat(), (today + timedelta(days=14)).isoformat())
    dates = [(e["date"], e["id"]) for e in result["events"]]
    assert result["truncated"] is False
    assert result["missing_ids"] == []
    assert all(today.isoformat() <= date <= (today + timedelta(days=14)).isoformat() for date, _ in dates)
    assert [d for d, _ in dates] == sorted(d for d, _ in dates)
    print(f"\n[live] next two weeks: {len(dates)} events")


def test_a_whole_season_for_one_team(client, index):
    counts = Counter(entry.group for entry in index)
    group = next(name for name, count in counts.most_common() if count <= server.LIST_CAP)
    today = datetime.now(HELSINKI).date()
    result = server.list_events(client, today.isoformat(), (today + timedelta(days=365)).isoformat(), group=group)
    assert len(result["events"]) > 0
    assert result["truncated"] is True  # a year ahead is further than myClub lists
    assert result["note"]
    weekdays = Counter(e["weekday"] for e in result["events"])
    print(f"\n[live] one team, rest of season: {len(result['events'])} events, by weekday {dict(weekdays)}")


def test_asking_for_too_much_is_refused_politely(client, index):
    if len(index) <= server.LIST_CAP:
        pytest.skip("this login has fewer events than the cap")
    today = datetime.now(HELSINKI).date()
    with pytest.raises(server.ToolProblem) as problem:
        server.list_events(client, today.isoformat(), (today + timedelta(days=365)).isoformat())
    assert "Groups in this range" in str(problem.value)


def test_preview_changes_nothing(client, season):
    events, _ = season
    now = datetime.now(HELSINKI)
    targets = [e for e in events if e.kind == "rsvp" and e.starts_at > now][:5]
    before = {e.id: (e.my_status, e.in_count) for e in server.fetch_events_by_id(client, [e.id for e in targets])}
    for status in ("in", "out", "clear"):
        result = attendance.set_my_attendance(client, [e.id for e in targets], status)
        assert result["applied"] is False
    after = {e.id: (e.my_status, e.in_count) for e in server.fetch_events_by_id(client, [e.id for e in targets])}
    assert after == before


def test_mcp_server_end_to_end_over_stdio():
    """Start the real server the way Claude does and talk to it."""
    today = datetime.now(HELSINKI).date()
    with StdioServer() as mcp:
        listed = mcp.request("tools/list")["result"]["tools"]
        assert {tool["name"] for tool in listed} == {
            "list_members", "list_events", "get_participants", "attendance_overview", "set_my_attendance"}
        members = mcp.call("list_members")
        assert members["is_error"] is False
        assert len(members["data"]["members"]) >= 1
        print(f"\n[live] this login has {len(members['data']['members'])} member(s)")

        week = mcp.call("list_events", start=today.isoformat(), end=(today + timedelta(days=7)).isoformat())
        assert week["is_error"] is False
        assert isinstance(week["data"]["events"], list)
        print(f"\n[live] over stdio: {len(week['data']['events'])} events in the next 7 days")

        bad_dates = mcp.call("list_events", start="soon", end="later")
        assert bad_dates["is_error"] is True
        assert "YYYY-MM-DD" in bad_dates["text"]

        not_mine = mcp.call("get_participants", event_id=1)
        assert not_mine["is_error"] is True
        assert "not on your" in not_mine["text"]

        upcoming = [e for e in week["data"]["events"] if e["kind"] == "rsvp"]
        if upcoming:
            people = mcp.call("get_participants", event_id=upcoming[0]["id"])
            assert people["is_error"] is False
            assert set(people["data"]["counts"]) == {"yes", "queue", "no", "unanswered"}
            preview = mcp.call("set_my_attendance", event_ids=[upcoming[0]["id"]], status="in")
            assert preview["data"]["applied"] is False


def test_zz_only_allowlisted_requests_were_sent(live):
    """Runs last: everything this session sent must be on the list, on the club's own site."""
    client, log = live
    assert log
    hosts = {host for _, host, _ in log}
    assert hosts == {f"{client.club}.myclub.fi"}
    stray = [(m, p) for m, _, p in log if not any(re.fullmatch(rule, p) for rule in ALLOWED_PATHS)]
    assert stray == []
    posts = [p for m, _, p in log if m != "GET"]
    assert set(posts) <= {"/flow/user_session"}
    print(f"\n[live] requests sent: {len(log)}, by path {dict(Counter(re.sub(r'[0-9]+', 'N', p) for _, _, p in log))}")
