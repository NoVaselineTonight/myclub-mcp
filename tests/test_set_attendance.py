"""set_my_attendance against the stand-in for myClub, which behaves as the live site did."""

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

import make_fixtures
from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp import attendance, server
from myclub_mcp.attendance import PreviewStore, set_my_attendance
from myclub_mcp.client import MyClubClient
from myclub_mcp.server import ToolProblem

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=ZoneInfo("Europe/Helsinki"))
A, B = 10857073, 10857074  # the two practices on Tue 1.12.
PRICED = 11254915  # in/out event whose price cannot be read
SIGNUP = 10848559
NO_BUTTONS = 11512140


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def site():
    return FakeMyClub()


@pytest.fixture
def client(site):
    return MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    return PreviewStore(clock=clock)


@pytest.fixture
def call(client, store):
    def run(ids, status="in", **kwargs):
        kwargs.setdefault("now", NOW)
        kwargs.setdefault("sleep", lambda seconds: None)
        kwargs.setdefault("previews", store)
        return set_my_attendance(client, ids, status, **kwargs)

    return run


@pytest.fixture
def do(call):
    """Preview, then confirm: what a well-behaved caller does."""

    def run(ids, status="in", **kwargs):
        call(ids, status)
        return call(ids, status, confirm=True, **kwargs)

    return run


def shown(client, event_id):
    (event,) = server.fetch_events_by_id(client, [event_id], sleep=lambda s: None)
    return event.my_status, event.in_count


def club_paths(site):
    return {path for _, host, path in site.requests if host == "lepy.myclub.fi"}


# -- preview ---------------------------------------------------------------


def test_preview_changes_nothing_and_says_so(call, site):
    result = call([A, B])
    assert result["applied"] is False
    assert "Nothing was changed" in result["note"]
    assert [c["action"] for c in result["changes"]] == ["change", "change"]
    assert site.edits == []
    assert club_paths(site) <= {"/login", "/flow/login", "/flow/user_session", "/flow/", "/flow/events",
                                "/flow/events/details"}


def test_preview_rows_carry_what_the_user_needs_to_decide(call):
    row = call([B])["changes"][0]
    assert row == {
        "event_id": B,
        "name": "Ryhmä 1: Treenit (laji klo 16-17.15 + oheinen klo 17.15-18.00)",
        "group": "LePy tytöt 2015",
        "date": "2026-12-01",
        "weekday": "Tue",
        "time": "16:00 - 18:00",
        "kind": "rsvp",
        "current": "unanswered",
        "new": "in",
        "action": "change",
        "reason": None,
        "warnings": [],
    }


def test_preview_covers_every_rule(call):
    changes = call([A, SIGNUP, 10848752, PRICED, NO_BUTTONS, 42])["changes"]
    assert [(c["action"], c["reason"]) for c in changes] == [
        ("change", None),
        ("skip", "signup_not_supported"),
        ("skip", "past"),
        ("needs_billing_ok", None),
        ("skip", "no_buttons"),
        ("skip", "not_found"),
    ]
    assert changes[5]["name"] is None


# -- preview is enforced, not just asked for ---------------------------------


def test_confirm_without_a_preview_changes_nothing(call, site):
    result = call([A], confirm=True)
    assert site.edits == []
    assert result["applied"] is False
    assert "preview" in result["note"].lower()


def test_that_refused_confirm_counts_as_the_preview(call, site):
    call([A], confirm=True)
    result = call([A], confirm=True)
    assert site.edits == [(A, "yes")]
    assert result["applied"] is True


def test_confirm_after_the_matching_preview_applies(do, site, client):
    result = do([A])
    assert site.edits == [(A, "yes")]
    assert result["applied"] is True
    assert (result["changes"][0]["result"], result["changes"][0]["now"]) == ("applied", "in")
    assert shown(client, A) == ("in", 10)


@pytest.mark.parametrize("previewed,status", [([B], "in"), ([A, B], "in"), ([A], "out")])
def test_a_preview_of_something_else_does_not_cover_this(call, site, previewed, status):
    call(previewed, status)
    result = call([A], "in", confirm=True)
    assert site.edits == []
    assert result["applied"] is False


def test_order_of_ids_does_not_matter_for_matching(call, site):
    call([A, B])
    assert call([B, A], confirm=True)["applied"] is True


def test_change_on_the_site_between_preview_and_confirm_is_shown_again(call, site, client):
    call([A, B])
    site.blocks[B] = site.blocks[B].replace(make_fixtures.rsvp(B), make_fixtures.rsvp(B, "out"))
    result = call([A, B], confirm=True)
    assert site.edits == []
    assert result["applied"] is False
    assert "changed" in result["note"]
    assert result["changes"][1]["current"] == "out"


def test_price_appearing_after_the_preview_is_not_applied(call, site):
    call([A])
    site.blocks[A] = site.blocks[A].replace("Avaa tapahtumasivu", "Hinta 20 €")
    result = call([A], confirm=True)
    assert site.edits == []
    assert result["changes"][0]["action"] == "needs_billing_ok"


def test_a_preview_expires(call, site, clock):
    call([A])
    clock.now += 31 * 60
    assert call([A], confirm=True)["applied"] is False
    assert site.edits == []


def test_a_preview_is_used_once(do, call, site):
    do([A], "in")
    call([A], "out")
    call([A], "out", confirm=True)
    assert call([A], "out", confirm=True)["applied"] is False
    assert site.edits == [(A, "yes"), (A, "no")]


# -- billing -----------------------------------------------------------------


def test_row_that_may_cost_money_is_left_alone_but_the_rest_is_applied(do, site):
    result = do([A, PRICED])
    assert site.edits == [(A, "yes")]
    assert [row.get("result") for row in result["changes"]] == ["applied", None]
    assert "accept_charges_for" in result["note"]
    assert result["summary"]["needs_billing_ok"] == 1


def test_billing_yes_for_that_event_applies_it(do, site):
    result = do([A, PRICED], accept_charges_for=[PRICED])
    assert site.edits == [(A, "yes"), (PRICED, "yes")]
    assert [row["result"] for row in result["changes"]] == ["applied", "applied"]


def test_only_rows_that_cost_money_and_nothing_accepted(do, site):
    result = do([PRICED])
    assert site.edits == []
    assert result["applied"] is False
    assert "accept_charges_for" in result["note"]


@pytest.mark.parametrize("bad", [[A], [42], [PRICED, A], "all", [str(PRICED)], [True], True])
def test_billing_yes_must_name_exactly_events_that_need_it(do, site, bad):
    with pytest.raises(ToolProblem):
        do([A, PRICED], accept_charges_for=bad)
    assert site.edits == []


# -- applying ----------------------------------------------------------------


def test_marking_out(do, site, client):
    result = do([A], "out")
    assert site.edits == [(A, "no")]
    assert result["changes"][0]["now"] == "out"
    assert shown(client, A) == ("out", 9)


def test_in_then_clear_returns_to_unanswered(do, site, client):
    do([A], "in")
    result = do([A], "clear")
    assert site.edits == [(A, "yes"), (A, "no_response")]
    assert (result["changes"][0]["result"], result["changes"][0]["now"]) == ("applied", "unanswered")
    assert shown(client, A) == ("unanswered", 9)


def test_asking_for_the_state_already_set_sends_nothing(do, site):
    do([A])
    result = do([A])
    assert site.edits == [(A, "yes")]
    assert (result["changes"][0]["action"], result["changes"][0]["reason"]) == ("skip", "already")
    assert result["applied"] is False


def test_the_change_request_has_the_shape_seen_on_the_live_site(do, site):
    do([A])
    headers = next(h for (_, _, path), h in zip(site.requests, site.headers) if path.endswith("/edit"))
    assert "text/javascript" in headers["accept"]
    assert headers["x-requested-with"] == "XMLHttpRequest"


def test_change_that_myclub_does_not_apply_is_failed(do, site):
    site.ignore_edit_ids.add(A)
    result = do([A])
    assert result["changes"][0]["result"].startswith("failed")
    assert "unanswered" in result["changes"][0]["result"]
    assert result["applied"] is False


def test_batch_stops_at_the_first_failure(do, site):
    extra = site.add_practices(3)
    site.set_index(extra)
    first, second, third = (entry["id"] for entry in extra)
    site.ignore_edit_ids.add(second)
    result = do([first, second, third])
    assert [eid for eid, _ in site.edits] == [first, second]
    assert [row["result"].split(":")[0] for row in result["changes"]] == ["applied", "failed", "not_attempted"]
    assert result["summary"] == {
        "applied": 1, "failed": 1, "unconfirmed": 0, "not_attempted": 1, "skipped": 0, "needs_billing_ok": 0}
    assert result["applied"] is True
    assert "Stopped" in result["note"]


def test_reply_lost_after_myclub_applied_the_change_is_reported_as_applied(do, site, client):
    site.lose_reply_ids.add(A)
    result = do([A])
    assert result["changes"][0]["result"] == "applied"
    assert shown(client, A) == ("in", 10)


def test_request_that_never_arrived_is_failed(do, site):
    site.unreachable_edit_ids.add(A)
    result = do([A])
    assert result["changes"][0]["result"].startswith("failed")
    assert result["applied"] is False


def test_change_that_cannot_be_read_back_is_unconfirmed_and_stops_the_batch(do, site):
    site.break_details_after_edit = True
    result = do([A, B])
    assert [eid for eid, _ in site.edits] == [A]
    assert result["changes"][0]["result"].startswith("unconfirmed")
    assert result["changes"][1]["result"] == "not_attempted"
    assert result["summary"]["unconfirmed"] == 1
    assert "check" in result["note"].lower()


def test_pauses_between_changes(call, site):
    pauses = []
    call([A, B])
    call([A, B], confirm=True, sleep=pauses.append)
    assert [eid for eid, _ in site.edits] == [A, B]
    assert 0.5 in pauses


def test_skipped_rows_are_never_sent(do, site):
    result = do([A, NO_BUTTONS, SIGNUP, 42])
    assert site.edits == [(A, "yes")]
    assert [row.get("result") for row in result["changes"]] == ["applied", None, None, None]
    assert result["summary"]["skipped"] == 3


def test_only_the_named_events_are_ever_changed(do, site, client):
    do([A])
    assert {eid for eid, _ in site.edits} == {A}
    assert shown(client, B) == ("unanswered", 5)


def test_switched_off_changes_nothing(call, site):
    call([A])
    result = call([A], confirm=True, enabled=False)
    assert site.edits == []
    assert result["applied"] is False
    assert "switched off" in result["note"]


# -- only your own events ------------------------------------------------------


def test_event_not_on_your_own_list_cannot_be_targeted(do, site):
    site.blocks[777] = site.blocks[A].replace(str(A), "777")
    result = do([777])
    assert (result["changes"][0]["action"], result["changes"][0]["reason"]) == ("skip", "not_found")
    assert all(777 not in batch for batch in site.detail_requests)
    assert site.edits == []


def test_details_are_loaded_only_for_the_asked_events(call, site):
    call([B, 42])
    assert site.detail_requests == [[B]]


def test_event_listed_but_not_returned_by_myclub_is_not_found(call, site):
    del site.blocks[B]
    (row,) = call([B])["changes"]
    assert (row["action"], row["reason"]) == ("skip", "not_found")


# -- input -------------------------------------------------------------------


@pytest.mark.parametrize(
    "ids,status",
    [
        (list(range(1, 32)), "in"),
        ([1, 1], "in"),
        ([], "in"),
        ([1], "maybe"),
        ([1], "IN"),
        ([1, "2"], "in"),
        ([True], "in"),
        ([0], "in"),
        ("10857073", "in"),
        (None, "in"),
    ],
)
def test_bad_input_is_refused_before_any_request(call, site, ids, status):
    with pytest.raises(ToolProblem):
        call(ids, status)
    assert site.requests == []


def test_cap_is_thirty(call):
    assert attendance.CHANGE_CAP == 30
    assert len(call(list(range(1, 31)))["changes"]) == 30
