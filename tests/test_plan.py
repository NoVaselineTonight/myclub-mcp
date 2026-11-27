"""The rule table: for each event, would marking in / out / clear change it, skip it, or need a billing yes?"""

from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from myclub_mcp.attendance import plan_changes, writes_enabled
from myclub_mcp.models import Event

HELSINKI = ZoneInfo("Europe/Helsinki")
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=HELSINKI)

BASE = Event(
    id=1,
    starts_at=datetime(2026, 12, 1, 16, 0, tzinfo=HELSINKI),
    time_text="16:00 - 18:00",
    name="Treenit",
    group="LePy tytöt 2014 treenit",
    venue="Sali",
    in_count=9,
    kind="rsvp",
    my_status="unanswered",
    priced=False,
)


def one(event, status="in"):
    (change,) = plan_changes([event], [event.id], status, NOW)
    return change


@pytest.mark.parametrize(
    "current,status",
    [("unanswered", "in"), ("unanswered", "out"), ("out", "in"), ("in", "out"), ("in", "clear"), ("out", "clear")],
)
def test_changes(current, status):
    change = one(replace(BASE, my_status=current), status)
    assert (change.action, change.reason, change.current, change.new, change.warnings) == (
        "change", None, current, status, ())


@pytest.mark.parametrize(
    "event,status,reason",
    [
        (replace(BASE, my_status="in"), "in", "already"),
        (replace(BASE, my_status="out"), "out", "already"),
        (replace(BASE, my_status="unanswered"), "clear", "already"),
        (replace(BASE, my_status="unknown"), "in", "status_unknown"),
        (replace(BASE, my_status="unknown"), "clear", "status_unknown"),
        (replace(BASE, kind="closed", my_status="n/a"), "in", "closed"),
        (replace(BASE, kind="none", my_status="n/a"), "in", "no_buttons"),
        (replace(BASE, starts_at=datetime(2026, 11, 26, 16, 0, tzinfo=HELSINKI)), "in", "past"),
        # Sign-ups have never been observed on the live site, so they are not attempted at all.
        (replace(BASE, kind="signup", my_status="n/a"), "in", "signup_not_supported"),
        (replace(BASE, kind="signup", my_status="n/a"), "out", "signup_not_supported"),
        (replace(BASE, kind="signup", my_status="n/a", priced=True), "in", "signup_not_supported"),
    ],
)
def test_skips(event, status, reason):
    change = one(event, status)
    assert (change.action, change.reason) == ("skip", reason)


def test_unknown_id_is_reported_not_dropped():
    (change,) = plan_changes([BASE], [999], "in", NOW)
    assert (change.event_id, change.action, change.reason, change.event) == (999, "skip", "not_found", None)


def test_priced_event_needs_a_billing_yes():
    change = one(replace(BASE, priced=True, price_text="75,00 €"))
    assert change.action == "needs_billing_ok"
    assert change.warnings == ("billing: this costs 75,00 € and myClub will invoice it",)


def test_unreadable_price_is_treated_as_possibly_billed():
    change = one(replace(BASE, priced=None))
    assert change.action == "needs_billing_ok"
    assert "could not be read" in change.warnings[0]


@pytest.mark.parametrize("status,current", [("out", "in"), ("clear", "in")])
def test_marking_out_or_clearing_never_asks_about_billing(status, current):
    change = one(replace(BASE, priced=True, price_text="75,00 €", my_status=current), status)
    assert (change.action, change.warnings) == ("change", ())


def test_already_in_on_a_priced_event_is_just_already():
    assert one(replace(BASE, priced=True, my_status="in")).reason == "already"


def test_twin_events_listed_with_group_in_request_order():
    twin = replace(BASE, id=2, group="LePy tytöt 2015")
    changes = plan_changes([BASE, twin], [2, 1], "in", NOW)
    assert [(c.event_id, c.event.group, c.action) for c in changes] == [
        (2, "LePy tytöt 2015", "change"),
        (1, "LePy tytöt 2014 treenit", "change"),
    ]


@pytest.mark.parametrize(
    "config,expected",
    [
        ({}, True),
        ({"writes_enabled": True}, True),
        ({"writes_enabled": False}, False),
        ({"writes_enabled": "yes"}, False),
        ({"writes_enabled": None}, False),
        ({"writes_enabled": 1}, False),
    ],
)
def test_marking_is_on_unless_switched_off(config, expected):
    assert writes_enabled(config) is expected
