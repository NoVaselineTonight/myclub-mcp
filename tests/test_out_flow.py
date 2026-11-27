"""Marking out, as the live site does it (seen 2026-11-27):

GET .../edit?indication=no only returns a small form (optional reason for absence).
The change happens when that form is submitted: POST /flow/events/{id} with
_method=patch, participation[indication_id]=3 and the page's CSRF token as a header.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp import server
from myclub_mcp.attendance import PreviewStore, set_my_attendance
from myclub_mcp.client import MyClubClient
from myclub_mcp.gate import BlockedRequest, check
from myclub_mcp.server import ToolProblem

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=ZoneInfo("Europe/Helsinki"))
A, B = 10857073, 10857074
URL = f"https://lepy.myclub.fi/flow/events/{A}"
FORM = {"_method": "patch", "participation[indication_id]": "3", "participation[comment]": ""}


@pytest.fixture
def site():
    return FakeMyClub()


@pytest.fixture
def client(site):
    return MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))


@pytest.fixture
def do(client):
    store = PreviewStore()

    def run(ids, status="out", **kwargs):
        common = dict(now=NOW, sleep=lambda s: None, previews=store)
        set_my_attendance(client, ids, status, **common, **kwargs)
        return set_my_attendance(client, ids, status, confirm=True, **common, **kwargs)

    return run


def shown(client, event_id):
    (event,) = server.fetch_events_by_id(client, [event_id], sleep=lambda s: None)
    return event.my_status, event.in_count


def test_out_asks_for_the_form_then_submits_it(do, site, client):
    result = do([A])
    assert site.edits == [(A, "no")]
    assert site.absence_posts == [(A, FORM)]
    assert (result["changes"][0]["result"], result["changes"][0]["now"]) == ("applied", "out")
    assert shown(client, A) == ("out", 9)


def test_the_submit_carries_the_pages_csrf_token(do, site):
    do([A])
    headers = next(h for (m, _, p), h in zip(site.requests, site.headers) if m == "POST" and p == f"/flow/events/{A}")
    assert headers["x-csrf-token"] == "csrf-fixture"
    assert headers["x-requested-with"] == "XMLHttpRequest"
    assert "text/javascript" in headers["accept"]


def test_reason_for_absence_is_sent_and_shown_in_the_preview(client, site):
    store = PreviewStore()
    common = dict(now=NOW, sleep=lambda s: None, previews=store, reason="Sairaana")
    preview = set_my_attendance(client, [A], "out", **common)
    assert preview["reason_for_absence"] == "Sairaana"
    set_my_attendance(client, [A], "out", confirm=True, **common)
    assert site.absence_posts == [(A, {**FORM, "participation[comment]": "Sairaana"})]


def test_a_confirm_with_a_different_reason_is_not_the_previewed_request(client, site):
    store = PreviewStore()
    common = dict(now=NOW, sleep=lambda s: None, previews=store)
    set_my_attendance(client, [A], "out", reason="Sairaana", **common)
    result = set_my_attendance(client, [A], "out", confirm=True, reason="Jotain muuta", **common)
    assert result["applied"] is False
    assert site.absence_posts == []


@pytest.mark.parametrize("status,reason", [("in", "x"), ("clear", "x"), ("out", "x" * 301), ("out", 5), ("out", "a\nb")])
def test_reason_only_with_out_and_kept_short(client, site, status, reason):
    with pytest.raises(ToolProblem):
        set_my_attendance(client, [A], status, now=NOW, reason=reason)
    assert site.requests == []


def test_out_then_in_then_clear(do, site, client):
    do([A], "out")
    do([A], "in")
    assert shown(client, A) == ("in", 10)
    do([A], "clear")
    assert shown(client, A) == ("unanswered", 9)
    assert len(site.absence_posts) == 1


def test_form_with_an_unexpected_answer_code_is_not_submitted(do, site):
    site.absence_indication_id = "7"
    result = do([A])
    assert site.absence_posts == []
    assert result["changes"][0]["result"].startswith("failed")


def test_no_csrf_token_on_the_page_means_no_submit(do, site):
    site.pages["/flow/events"] = site.pages["/flow/events"].replace('name="csrf-token"', 'name="other"')
    site.pages["/flow/"] = site.pages["/flow/events"]
    result = do([A])
    assert site.absence_posts == []
    assert result["changes"][0]["result"].startswith("failed")


def test_myclub_rejecting_the_submit_is_failed(do, site, client):
    site.reject_absence_posts = True
    result = do([A])
    assert result["changes"][0]["result"].startswith("failed")
    assert shown(client, A) == ("unanswered", 9)


def test_in_request_answered_with_a_form_is_failed_not_guessed(do, site, client):
    site.form_for_yes_ids.add(A)
    result = do([A], "in")
    assert result["changes"][0]["result"].startswith("failed")
    assert "more information" in result["changes"][0]["result"]
    assert site.absence_posts == []
    assert shown(client, A) == ("unanswered", 9)


def test_batch_of_outs(do, site, client):
    result = do([A, B])
    assert [row["result"] for row in result["changes"]] == ["applied", "applied"]
    assert [eid for eid, _ in site.absence_posts] == [A, B]
    assert shown(client, B) == ("out", 5)


# -- the gate for this request ---------------------------------------------------


def allowed(form, url=URL, event=A, method="POST"):
    try:
        check(method, url, "lepy", attendance_event_id=event, form=form)
        return True
    except BlockedRequest:
        return False


def test_gate_allows_exactly_the_observed_submit():
    assert allowed(FORM) is True
    assert allowed({**FORM, "participation[comment]": "Sairaana"}) is True


@pytest.mark.parametrize(
    "form",
    [
        None,
        {},
        {**FORM, "_method": "delete"},
        {**FORM, "_method": "put"},
        {**FORM, "participation[indication_id]": "1"},
        {**FORM, "participation[member_id]": "5"},
        {**FORM, "event[name]": "hacked"},
        {**FORM, "participation[comment]": "x" * 301},
        {**FORM, "participation[comment]": 5},
        {k: v for k, v in FORM.items() if k != "_method"},
    ],
)
def test_gate_blocks_any_other_body(form):
    assert allowed(form) is False


def test_gate_blocks_the_submit_for_another_event_or_without_one():
    assert allowed(FORM, event=B) is False
    assert allowed(FORM, event=None) is False
    assert allowed(FORM, url=URL + "?x=1") is False
    assert allowed(FORM, url="https://lepy.myclub.fi/flow/events") is False
    assert allowed(FORM, method="GET") is False
    assert allowed(FORM, method="DELETE") is False


def test_gate_pins_the_sign_in_form_too():
    url = "https://lepy.myclub.fi/flow/user_session"
    good = {"authenticity_token": "t", "user_session[email]": "a@b.c", "user_session[password]": "p"}
    assert allowed(good, url=url, event=None) is True
    assert allowed({**good, "user_session[remember_me]": "1"}, url=url, event=None) is False
    assert allowed(FORM, url=url, event=None) is False


def test_client_cannot_post_anything_else(client, site):
    client.get("/flow/events", {"display_mode": "list"})
    sent = len(site.requests)
    for data in ({**FORM, "event[name]": "x"}, {"_method": "delete"}):
        with pytest.raises(BlockedRequest):
            client.submit_form(f"/flow/events/{A}", data, attendance_event_id=A)
    with pytest.raises(BlockedRequest):
        client.submit_form(f"/flow/events/{A}", FORM, attendance_event_id=B)
    with pytest.raises(BlockedRequest):
        client.submit_form("/flow/notifications", FORM, attendance_event_id=A)
    assert len(site.requests) == sent
