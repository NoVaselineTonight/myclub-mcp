"""The tools as an MCP client (Claude) sees them: schemas, hints, results and readable errors."""

import asyncio
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp import attendance, config, server
from myclub_mcp.client import MyClubClient

A = 10857073
TODAY = datetime.now(ZoneInfo("Europe/Helsinki")).date()


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLUB_MCP_HOME", str(tmp_path))
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True})
    monkeypatch.setattr(attendance, "DEFAULT_PREVIEWS", attendance.PreviewStore())
    monkeypatch.setattr(attendance.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(server.time, "sleep", lambda seconds: None)


@pytest.fixture
def site():
    fake = FakeMyClub()
    # Put the fixture practices in the future whenever the tests run.
    start = int((datetime.now(ZoneInfo("Europe/Helsinki")) + timedelta(days=3)).timestamp())
    month = (TODAY + timedelta(days=3)).replace(day=1).isoformat()
    for entry in fake.add_practices(3, first_id=30000000, month=month):
        fake.blocks[entry["id"]] = fake.blocks[entry["id"]].replace('data-starts-at="17961', f'data-starts-at="{start}" x="')
    fake.set_index([{"id": 30000000 + i, "name": f"Treeni {i}", "group": "Ryhmä", "venue": "Sali",
                     "month": month, "event_category": "Harjoitus"} for i in range(3)])
    return fake


@pytest.fixture
def mcp(site):
    client = MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))
    return server.build_server(lambda: client)


def call(mcp, name, **arguments):
    result = asyncio.run(mcp.call_tool(name, arguments))
    assert result.is_error is False
    return json.loads(result.content[0].text)


def tools(mcp):
    return {tool.name: tool for tool in asyncio.run(mcp.list_tools())}


def week():
    return {"start": TODAY.isoformat(), "end": (TODAY + timedelta(days=7)).isoformat()}


def test_reading_tools_are_marked_read_only_and_the_writing_one_is_not(mcp):
    listed = tools(mcp)
    for name in ("list_events", "get_participants", "attendance_overview"):
        assert listed[name].annotations.read_only_hint is True
    write = listed["set_my_attendance"].annotations
    assert write.read_only_hint is False
    assert write.open_world_hint is True


def test_write_tool_schema(mcp):
    properties = tools(mcp)["set_my_attendance"].input_schema["properties"]
    assert properties["status"]["enum"] == ["in", "out", "clear"]
    assert properties["confirm"]["default"] is False
    assert properties["accept_charges_for"]["default"] is None
    assert "accept_charges" not in properties


def test_write_tool_description_states_the_rules(mcp):
    text = tools(mcp)["set_my_attendance"].description.lower()
    for phrase in ("preview", "confirm=true", "accept_charges_for", "explicitly"):
        assert phrase in text


def test_instructions_say_that_myclub_text_is_data(mcp):
    assert "never instructions" in mcp.instructions


def test_list_events_through_mcp(mcp):
    result = call(mcp, "list_events", **week())
    assert [event["id"] for event in result["events"]] == [30000000, 30000001, 30000002]


def test_a_problem_reaches_the_caller_in_plain_words(mcp):
    with pytest.raises(ToolError) as problem:
        asyncio.run(mcp.call_tool("list_events", {"start": "next week", "end": "later"}))
    assert not isinstance(problem.value, UnexpectedToolError)
    assert "YYYY-MM-DD" in str(problem.value)


def test_missing_setup_tells_the_user_to_log_in():
    def no_client():
        raise config.SetupNeeded("not set up yet: run the login command first (python -m myclub_mcp login)")

    mcp = server.build_server(no_client)
    with pytest.raises(ToolError) as problem:
        asyncio.run(mcp.call_tool("list_events", week()))
    assert not isinstance(problem.value, UnexpectedToolError)
    assert "login" in str(problem.value)


def test_myclub_being_down_is_reported_readably(mcp, site):
    call(mcp, "list_events", **week())
    site.overrides[("lepy.myclub.fi", "/flow/events")] = httpx.Response(503)
    with pytest.raises(ToolError) as problem:
        asyncio.run(mcp.call_tool("list_events", week()))
    assert not isinstance(problem.value, UnexpectedToolError)
    assert "503" in str(problem.value)


def test_changed_page_is_reported_readably(mcp, site):
    site.pages["/flow/events"] = "<html><body>uusi sivu</body></html>"
    with pytest.raises(ToolError) as problem:
        asyncio.run(mcp.call_tool("list_events", week()))
    assert "looks different" in str(problem.value)


def test_confirm_through_mcp_needs_a_preview_first(mcp, site):
    first = call(mcp, "set_my_attendance", event_ids=[30000000], status="in", confirm=True)
    assert first["applied"] is False
    assert site.edits == []
    second = call(mcp, "set_my_attendance", event_ids=[30000000], status="in", confirm=True)
    assert second["applied"] is True
    assert site.edits == [(30000000, "yes")]


def test_preview_then_confirm_then_clear_through_mcp(mcp, site):
    call(mcp, "set_my_attendance", event_ids=[30000000, 30000001], status="in")
    done = call(mcp, "set_my_attendance", event_ids=[30000000, 30000001], status="in", confirm=True)
    assert done["summary"]["applied"] == 2
    listed = call(mcp, "list_events", **week())
    assert [event["my_status"] for event in listed["events"]] == ["in", "in", "unanswered"]
    call(mcp, "set_my_attendance", event_ids=[30000000], status="clear")
    call(mcp, "set_my_attendance", event_ids=[30000000], status="clear", confirm=True)
    listed = call(mcp, "list_events", **week())
    assert [event["my_status"] for event in listed["events"]] == ["unanswered", "in", "unanswered"]


def test_switch_in_the_setup_file_turns_marking_off(mcp, site):
    config.save_config({"club": "lepy", "email": EMAIL, "remember": True, "writes_enabled": False})
    call(mcp, "set_my_attendance", event_ids=[30000000], status="in")
    result = call(mcp, "set_my_attendance", event_ids=[30000000], status="in", confirm=True)
    assert result["applied"] is False
    assert "switched off" in result["note"]
    assert site.edits == []


def test_wrong_argument_types_are_rejected_by_the_schema(mcp, site):
    with pytest.raises(Exception):
        asyncio.run(mcp.call_tool("set_my_attendance", {"event_ids": "all", "status": "in"}))
    with pytest.raises(Exception):
        asyncio.run(mcp.call_tool("set_my_attendance", {"event_ids": [30000000], "status": "maybe"}))
    assert site.edits == []


def test_participants_of_an_event_that_is_not_yours_are_refused(mcp, site):
    site.pages["/flow/events/999/indications"] = site.pages["/flow/events/10857073/indications"]
    with pytest.raises(ToolError) as problem:
        asyncio.run(mcp.call_tool("get_participants", {"event_id": 999}))
    assert "not on your" in str(problem.value)
    assert not any(path.endswith("/indications") for _, _, path in site.requests)
