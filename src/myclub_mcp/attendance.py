"""Marking the signed-in person in or out, or withdrawing their answer.

Three layers, each of which can stop a change on its own:

1. plan_changes (pure) decides per event: change, skip with a reason, or
   needs_billing_ok when it costs or may cost money.
2. Preview is enforced here, not left to the caller: a confirm is only acted on
   if exactly the same request was previewed in this process within the last
   30 minutes and nothing about it has changed since. Otherwise the confirm is
   answered with a fresh preview and nothing is sent.
3. After each change the event is read back from myClub. A row is only reported
   as applied when myClub shows the new status.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Literal
from zoneinfo import ZoneInfo

from .client import MyClubClient, MyClubError
from .gate import BlockedRequest
from .models import Event
from .parse import NotSignedIn, PageChanged, parse_absence_form, parse_event_details
from .server import PAUSE_SECONDS, ToolProblem, fetch_events_by_id

CHANGE_CAP = 30
REASON_MAX = 300
ABSENCE_CODE = "3"  # the answer code in myClub's "out" form, as seen on the live site
PREVIEW_TTL_SECONDS = 30 * 60
HELSINKI = ZoneInfo("Europe/Helsinki")

# What the site's buttons send for each action, and how the event shows afterwards.
# "clear" withdraws the answer: it is what clicking the already-chosen button does.
INDICATION = {"in": "yes", "out": "no", "clear": "no_response"}
SHOWN_AS = {"in": "in", "out": "out", "clear": "unanswered"}

Action = Literal["change", "needs_billing_ok", "skip"]


@dataclass(frozen=True)
class PlannedChange:
    event_id: int
    event: Event | None
    current: str | None
    new: str
    action: Action
    reason: str | None = None
    warnings: tuple[str, ...] = ()


class AttendanceNotApplied(Exception):
    """myClub does not show the new status."""


class AttendanceUnconfirmed(Exception):
    """The change was sent but myClub could not be read afterwards."""


# -- planning ---------------------------------------------------------------


def _plan_one(event: Event, status: str, now: datetime) -> PlannedChange:
    def result(action: Action, reason: str | None = None, warnings: tuple[str, ...] = ()) -> PlannedChange:
        return PlannedChange(event.id, event, event.my_status, status, action, reason, warnings)

    if event.starts_at < now:
        return result("skip", "past")
    if event.kind == "closed":
        return result("skip", "closed")
    if event.kind == "none":
        return result("skip", "no_buttons")
    if event.kind == "signup":
        # Registrations with limited spots have never been observed on the live site.
        return result("skip", "signup_not_supported")
    if event.my_status == "unknown":
        return result("skip", "status_unknown")
    if event.my_status == SHOWN_AS[status]:
        return result("skip", "already")

    if status == "in" and event.priced is True:
        warning = f"billing: this costs {event.price_text or 'money'} and myClub will invoice it"
        return result("needs_billing_ok", None, (warning,))
    if status == "in" and event.priced is None:
        warning = "billing: a price is mentioned for this event but could not be read; it may be invoiced"
        return result("needs_billing_ok", None, (warning,))
    return result("change")


def plan_changes(events: list[Event], event_ids: list[int], status: str, now: datetime) -> list[PlannedChange]:
    by_id = {event.id: event for event in events}
    plan = []
    for event_id in event_ids:
        event = by_id.get(event_id)
        if event is None:
            plan.append(PlannedChange(event_id, None, None, status, "skip", "not_found"))
        else:
            plan.append(_plan_one(event, status, now))
    return plan


def change_dict(change: PlannedChange) -> dict:
    event = change.event
    return {
        "event_id": change.event_id,
        "name": event.name if event else None,
        "group": event.group if event else None,
        "date": event.starts_at.date().isoformat() if event else None,
        "weekday": event.starts_at.strftime("%a") if event else None,
        "time": event.time_text if event else None,
        "kind": event.kind if event else None,
        "current": change.current,
        "new": change.new,
        "action": change.action,
        "reason": change.reason,
        "warnings": list(change.warnings),
    }


# -- preview bookkeeping ------------------------------------------------------


class PreviewStore:
    """Remembers, in this process only, which requests have been previewed."""

    def __init__(self, ttl_seconds: float = PREVIEW_TTL_SECONDS, clock: Callable[[], float] = time.monotonic):
        self._ttl = ttl_seconds
        self._clock = clock
        self._seen: dict[tuple, tuple[float, frozenset, str]] = {}

    @staticmethod
    def _key(plan: list[PlannedChange], status: str, who: int | None = None) -> tuple:
        # who: the member the preview was made for. A preview shown for a child must never
        # let the same change through for the parent, or the other way round.
        return who, status, tuple(sorted(change.event_id for change in plan))

    @staticmethod
    def _signature(plan: list[PlannedChange]) -> frozenset:
        # Everything the user was shown in the preview row: if the organiser moves or renames
        # the event in between, the confirm must not go through on something they never saw.
        def shown(event: Event | None) -> tuple:
            return (event.starts_at, event.time_text, event.name, event.group, event.kind) if event else ()

        return frozenset((c.event_id, c.action, c.reason, c.warnings, c.current, shown(c.event)) for c in plan)

    def remember(self, plan: list[PlannedChange], status: str, extra: str = "", who: int | None = None) -> None:
        self._seen[self._key(plan, status, who)] = (self._clock(), self._signature(plan), extra)

    def check(
        self, plan: list[PlannedChange], status: str, extra: str = "", who: int | None = None
    ) -> Literal["ok", "missing", "changed"]:
        """extra is anything else the user saw in the preview (the reason for absence)."""
        entry = self._seen.get(self._key(plan, status, who))
        if entry is None or self._clock() - entry[0] > self._ttl:
            return "missing"
        return "ok" if (entry[1], entry[2]) == (self._signature(plan), extra) else "changed"

    def forget(self, plan: list[PlannedChange], status: str, who: int | None = None) -> None:
        self._seen.pop(self._key(plan, status, who), None)

    def clear(self) -> None:
        """Forget every preview: they were shown to whoever was logged in before."""
        self._seen.clear()


DEFAULT_PREVIEWS = PreviewStore()


def writes_enabled(config: dict) -> bool:
    """Marking is on unless the setup file switches it off with "writes_enabled": false."""
    return config.get("writes_enabled", True) is True


# -- applying -----------------------------------------------------------------


def _send(client: MyClubClient, change: PlannedChange, reason: str) -> None:
    """The requests the site's own buttons make (seen on the live site, 2026-11-27).

    "in" and "clear": GET /flow/events/{id}/edit?indication=yes|no_response is itself
    the change. "out": the same GET only returns a small form (reason for absence);
    submitting that form is the change.
    """
    event_id = change.event_id
    reply = client.get(
        f"/flow/events/{event_id}/edit",
        {"indication": INDICATION[change.new]},
        attendance_event_id=event_id,
        script=True,
    )
    code = parse_absence_form(reply)
    if code is None:
        return
    if change.new != "out":
        raise AttendanceNotApplied("myClub asks for more information for this event; answer it in myClub")
    if code != ABSENCE_CODE:
        raise PageChanged(f"the expected answer code in myClub's form (got '{code[:10]}')")
    client.submit_form(
        f"/flow/events/{event_id}",
        {"_method": "patch", "participation[indication_id]": ABSENCE_CODE, "participation[comment]": reason},
        attendance_event_id=event_id,
    )


def apply_change(client: MyClubClient, change: PlannedChange, reason: str = "") -> str:
    """Send one change and return the status myClub shows afterwards.

    Whatever happens while sending, the event is read back, because a reply can be
    lost after myClub has already applied the change.
    """
    event_id = change.event_id
    expected = SHOWN_AS[change.new]
    send_problem: Exception | None = None
    try:
        _send(client, change, reason)
    except (AttendanceNotApplied, MyClubError, BlockedRequest, PageChanged, NotSignedIn) as problem:
        # BlockedRequest too: myClub may apply the change and then redirect somewhere this
        # program refuses to follow. Only the read-back below can tell what really happened.
        send_problem = problem

    try:
        html = client.get("/flow/events/details", {"ids": str(event_id)}, xhr=True)
        shown = next((event.my_status for event in parse_event_details(html) if event.id == event_id), None)
    except (MyClubError, BlockedRequest, PageChanged, NotSignedIn) as problem:
        if send_problem is not None:
            raise AttendanceNotApplied(f"myClub could not be reached ({send_problem})") from None
        raise AttendanceUnconfirmed(
            f"the change was sent but myClub could not be read afterwards ({problem}); check this event in myClub"
        ) from None

    if shown == expected:
        return shown
    if send_problem is not None:
        raise AttendanceNotApplied(f"{send_problem}; myClub still shows '{shown}'")
    raise AttendanceNotApplied(f"myClub shows '{shown}' for this event, not '{expected}'")


def _validate(event_ids: object, status: object) -> None:
    if not isinstance(status, str) or status not in INDICATION:
        raise ToolProblem("status must be 'in', 'out' or 'clear' (clear withdraws the answer)")
    if not isinstance(event_ids, list) or not event_ids:
        raise ToolProblem("event_ids must be a list of event ids taken from list_events")
    if any(isinstance(i, bool) or not isinstance(i, int) or i <= 0 for i in event_ids):
        raise ToolProblem("every event id must be a positive whole number taken from list_events")
    if len(event_ids) > CHANGE_CAP:
        raise ToolProblem(f"at most {CHANGE_CAP} events per call; split the request")
    if len(set(event_ids)) != len(event_ids):
        raise ToolProblem("the same event id was given twice")


def _reason(reason: object, status: str) -> str:
    if reason is None:
        return ""
    if status != "out":
        raise ToolProblem("a reason can only be given when marking out")
    if not isinstance(reason, str) or len(reason) > REASON_MAX or any(ord(ch) < 32 for ch in reason):
        raise ToolProblem(f"reason must be one line of text, at most {REASON_MAX} characters")
    return reason


def _accepted_charges(accept_charges_for: object, plan: list[PlannedChange]) -> set[int]:
    if accept_charges_for is None:
        return set()
    valid_type = isinstance(accept_charges_for, list) and all(
        isinstance(i, int) and not isinstance(i, bool) for i in accept_charges_for
    )
    if not valid_type:
        raise ToolProblem("accept_charges_for must be a list of the event ids whose price the user accepted")
    billable = {change.event_id for change in plan if change.action == "needs_billing_ok"}
    extra = set(accept_charges_for) - billable
    if extra:
        raise ToolProblem(
            f"accept_charges_for names events that have no charge to accept: {sorted(extra)}. "
            "List only rows marked needs_billing_ok, and only those the user agreed to pay for."
        )
    return set(accept_charges_for)


def set_my_attendance(
    client: MyClubClient,
    event_ids: list[int],
    status: str,
    confirm: bool = False,
    accept_charges_for: list[int] | None = None,
    reason: str | None = None,
    *,
    now: datetime | None = None,
    enabled: bool = True,
    sleep: Callable[[float], None] = time.sleep,
    previews: PreviewStore = DEFAULT_PREVIEWS,
) -> dict:
    _validate(event_ids, status)
    reason_text = _reason(reason, status)
    now = now or datetime.now(HELSINKI)
    # Only events on the member's own list are considered; anything else comes back as not_found.
    events = fetch_events_by_id(client, event_ids, sleep=sleep)
    # Previews are kept per member of the login. Read after the fetch above: that is what signs in.
    who = getattr(client, "active_member_id", None)
    plan = plan_changes(events, event_ids, status, now)
    changes = [change_dict(change) for change in plan]

    extras = {"reason_for_absence": reason_text} if reason_text else {}

    def preview(note: str) -> dict:
        previews.remember(plan, status, reason_text, who)
        return {"applied": False, "changes": changes, **extras, "note": note}

    if not confirm:
        return preview(
            "Preview only. Nothing was changed. Show this list to the user, including every warning, and "
            "call again with confirm=true only after they agree. Rows marked needs_billing_ok are left "
            "alone unless the user accepts that specific price and its event id is passed in accept_charges_for."
        )

    state = previews.check(plan, status, reason_text, who)
    if state == "missing":
        return preview(
            "Nothing was changed: there is no recent preview of exactly this request, so this is the preview. "
            "Show it to the user and confirm only after they agree."
        )
    if state == "changed":
        return preview(
            "Nothing was changed: these events have changed since the preview. This is the new preview; "
            "show it to the user again before confirming."
        )

    accepted = _accepted_charges(accept_charges_for, plan)
    to_apply = {
        change.event_id
        for change in plan
        if change.action == "change" or (change.action == "needs_billing_ok" and change.event_id in accepted)
    }
    left_for_billing = sum(1 for c in plan if c.action == "needs_billing_ok" and c.event_id not in accepted)
    billing_note = (
        f" {left_for_billing} row(s) cost or may cost money and were left alone: tell the user each price, "
        "and pass that event's id in accept_charges_for only if they explicitly agree to it."
        if left_for_billing
        else ""
    )

    if not to_apply:
        return {"applied": False, "changes": changes, "note": ("Nothing to change: see each row." + billing_note)}
    if not enabled:
        return {
            "applied": False,
            "changes": changes,
            "note": "Nothing was changed: marking in/out is switched off in this computer's myclub-mcp setup.",
        }

    previews.forget(plan, status, who)
    counts = {"applied": 0, "failed": 0, "unconfirmed": 0, "not_attempted": 0, "skipped": 0,
              "needs_billing_ok": left_for_billing}
    stopped = False
    for change, row in zip(plan, changes):
        if change.event_id not in to_apply:
            row["result"] = None
            counts["skipped"] += change.action == "skip"
        elif stopped:
            row["result"] = "not_attempted"
            counts["not_attempted"] += 1
        else:
            if counts["applied"]:
                sleep(PAUSE_SECONDS)
            try:
                row["now"] = apply_change(client, change, reason_text)
                row["result"] = "applied"
                counts["applied"] += 1
            except AttendanceUnconfirmed as problem:
                row["result"] = f"unconfirmed: {problem}"
                counts["unconfirmed"] += 1
                stopped = True
            except (AttendanceNotApplied, MyClubError, BlockedRequest, PageChanged, NotSignedIn) as problem:
                row["result"] = f"failed: {problem}"
                counts["failed"] += 1
                stopped = True

    if counts["unconfirmed"]:
        note = (
            "Stopped: one change was sent but could not be confirmed. Ask the user to check that event in "
            "myClub. Later rows were not attempted."
        )
    elif counts["failed"]:
        note = (
            "Stopped at the first failure; later rows were not attempted. Tell the user exactly which rows "
            "were applied and which were not."
        )
    else:
        note = "Every applied row was read back from myClub afterwards and shows the new status."
    return {"applied": counts["applied"] > 0, "summary": counts, "changes": changes, **extras,
            "note": note + billing_note}
