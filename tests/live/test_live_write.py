"""Tests that really mark the logged-in person in and out on myClub.

They only touch the events named in the environment variable MYCLUB_LIVE_EVENTS
(comma-separated ids from your own list), and put each one back the way it was.

Run:  set MYCLUB_LIVE_EVENTS=123,456   then   python -m pytest tests/live/test_live_write.py --live-write -s -q

For a short moment other people can see your answer change on those events.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from myclub_mcp import attendance, config, server

from stdio import StdioServer

pytestmark = pytest.mark.live_write

HELSINKI = ZoneInfo("Europe/Helsinki")
BACK_TO = {"in": "in", "out": "out", "unanswered": "clear"}


def _ids() -> list[int]:
    raw = os.environ.get("MYCLUB_LIVE_EVENTS", "")
    return [int(part) for part in raw.split(",") if part.strip().isdigit()]


@pytest.fixture(scope="session")
def event_ids():
    ids = _ids()
    if not ids:
        pytest.skip("set MYCLUB_LIVE_EVENTS to the ids of events you allow these tests to change")
    return ids


@pytest.fixture(scope="session")
def live():
    client = config.default_client()
    log: list[tuple[str, str, str]] = []
    client._http.event_hooks["request"].append(
        lambda request: log.append((request.method, request.url.path, request.url.query.decode()))
    )
    return client, log


@pytest.fixture(scope="session")
def client(live):
    return live[0]


def state(client, ids):
    events = server.fetch_events_by_id(client, ids)
    return {event.id: (event.my_status, event.in_count) for event in events}


def change(client, ids, status):
    """Preview, then confirm, exactly as the tool is meant to be used."""
    store = attendance.PreviewStore()
    preview = attendance.set_my_attendance(client, ids, status, previews=store)
    assert preview["applied"] is False
    result = attendance.set_my_attendance(client, ids, status, confirm=True, previews=store)
    time.sleep(0.5)
    return preview, result


@pytest.fixture(scope="session")
def original(client, event_ids):
    """What each event looked like before, restored at the end whatever happens."""
    before = state(client, event_ids)
    assert set(before) == set(event_ids), "every id in MYCLUB_LIVE_EVENTS must be on your own myClub list"
    for event in server.fetch_events_by_id(client, event_ids):
        assert event.kind == "rsvp", f"event {event.id} is not a plain in/out event"
        assert event.priced is False, f"event {event.id} mentions a price"
        assert event.starts_at > datetime.now(HELSINKI), f"event {event.id} is in the past"
        assert event.my_status in BACK_TO, f"event {event.id} has a status I do not understand"
    print(f"\n[write] before: { {i: s for i, (s, _) in before.items()} }")
    yield before
    now = state(client, event_ids)
    for event_id, (status, _count) in before.items():
        if now[event_id][0] != status:
            change(client, [event_id], BACK_TO[status])
    after = state(client, event_ids)
    print(f"\n[write] after:  { {i: s for i, (s, _) in after.items()} }")
    assert {i: s for i, (s, _) in after.items()} == {i: s for i, (s, _) in before.items()}


def test_every_status_can_be_set_and_read_back(client, event_ids, original):
    """in, out and clear on each event, from wherever it starts, with the head count following."""
    for event_id in event_ids:
        start_status, _ = original[event_id]
        route = [s for s in ("in", "out", "clear") if attendance.SHOWN_AS[s] != start_status]
        for status in route:
            shown_before, count_before = state(client, [event_id])[event_id]
            preview, result = change(client, [event_id], status)
            (row,) = result["changes"]
            assert preview["changes"][0]["action"] == "change"
            assert row["result"] == "applied", row
            assert row["now"] == attendance.SHOWN_AS[status]
            shown, count = state(client, [event_id])[event_id]
            assert shown == attendance.SHOWN_AS[status]
            if count is not None and count_before is not None:
                assert count - count_before == (shown == "in") - (shown_before == "in")
            print(f"[write] event {event_id}: {shown_before} -> {shown}, in-count {count_before} -> {count}")


def test_asking_again_changes_nothing(client, event_ids, original):
    event_id = event_ids[0]
    status_now, _ = state(client, [event_id])[event_id]
    same = BACK_TO[status_now]
    _, result = change(client, [event_id], same)
    assert result["applied"] is False
    assert result["changes"][0]["reason"] == "already"


def test_confirm_without_preview_changes_nothing_for_real(client, event_ids, original):
    event_id = event_ids[0]
    before = state(client, [event_id])
    status_now = before[event_id][0]
    other = "out" if status_now != "out" else "in"
    result = attendance.set_my_attendance(client, [event_id], other, confirm=True, previews=attendance.PreviewStore())
    assert result["applied"] is False
    assert state(client, [event_id]) == before


def test_several_events_in_one_call(client, event_ids, original):
    if len(event_ids) < 2:
        pytest.skip("needs at least two events")
    before = state(client, event_ids)
    target = "out" if all(status != "out" for status, _ in before.values()) else "in"
    _, result = change(client, event_ids, target)
    assert [row["result"] for row in result["changes"]] == ["applied"] * len(event_ids)
    assert result["summary"]["applied"] == len(event_ids)
    assert all(status == target for status, _ in state(client, event_ids).values())
    print(f"[write] batch of {len(event_ids)} -> {target}: all applied")
    for event_id, (status, _) in before.items():
        change(client, [event_id], BACK_TO[status])
    assert {i: s for i, (s, _) in state(client, event_ids).items()} == {i: s for i, (s, _) in before.items()}


def test_through_the_real_server_process(client, event_ids, original):
    """Preview and confirm over stdio, as Claude would, then put it back."""
    if not attendance.writes_enabled(config.load_config()):
        pytest.skip("marking is switched off in this computer's setup")
    event_id = event_ids[0]
    status_now = state(client, [event_id])[event_id][0]
    target = "out" if status_now != "out" else "in"
    with StdioServer() as mcp:
        refused = mcp.call("set_my_attendance", event_ids=[event_id], status=target, confirm=True)
        assert refused["data"]["applied"] is False
        assert state(client, [event_id])[event_id][0] == status_now

        done = mcp.call("set_my_attendance", event_ids=[event_id], status=target, confirm=True)
        assert done["data"]["applied"] is True
        assert done["data"]["changes"][0]["result"] == "applied"
        assert state(client, [event_id])[event_id][0] == target

        back = BACK_TO[status_now]
        mcp.call("set_my_attendance", event_ids=[event_id], status=back)
        restored = mcp.call("set_my_attendance", event_ids=[event_id], status=back, confirm=True)
        assert restored["data"]["applied"] is True
    assert state(client, [event_id])[event_id][0] == status_now
    print(f"[write] over stdio: event {event_id} {status_now} -> {target} -> {status_now}")


def test_zz_only_the_named_events_were_changed(live, event_ids):
    _client, log = live
    edits = [(path, query) for method, path, query in log if path.endswith("/edit")]
    if not edits:
        pytest.skip("no change was sent from this process (only through the server process)")
    touched = {int(re.fullmatch(r"/flow/events/(\d+)/edit", path).group(1)) for path, _ in edits}
    assert touched <= set(event_ids)
    assert all(re.fullmatch(r"indication=(yes|no|no_response)", query) for _, query in edits)
    posts = [path for method, path, _ in log if method != "GET" and path != "/flow/user_session"]
    assert all(re.fullmatch(r"/flow/events/(\d+)", path) for path in posts)
    assert {int(path.rsplit("/", 1)[1]) for path in posts} <= set(event_ids)
    print(f"\n[write] in/clear requests: {len(edits)}, out forms submitted: {len(posts)}, all on {sorted(touched)}")
