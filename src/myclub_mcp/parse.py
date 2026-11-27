"""HTML from myClub's member pages -> plain data. No network in here.

When a page doesn't look as expected these functions raise instead of
guessing: PageChanged names what was missing, NotSignedIn means the HTML is
the login page.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from .models import Event, IndexEntry, Member, Participants, Person

HELSINKI = ZoneInfo("Europe/Helsinki")

_MONEY_MARK = re.compile(r"€|\bEUR\b")
# An amount may not begin in the middle of a longer number: "1.000,00 €" must not be read
# as "000,00 €" (zero, so free). Such a figure is left unread, which callers treat as "may cost money".
_AMOUNT = re.compile(r"(?<![\d.,'’])(\d[\d  ]*(?:[.,]\d{1,2})?)\s*(?:€|EUR\b)")
_PRICE_HEADING = "Hintatiedot"

_SECTIONS = [
    ("Osallistuu", "yes"),
    ("Jonossa", "queue"),
    ("Ei osallistu", "no"),
    ("Ei vastausta", "unanswered"),
]


class PageChanged(Exception):
    """The page lacks a structure this program relies on."""

    def __init__(self, missing: str):
        super().__init__(f"myClub page looks different than expected: could not find {missing}")
        self.missing = missing


class NotSignedIn(Exception):
    """The HTML is myClub's login page."""


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _login_form(soup: BeautifulSoup) -> Tag | None:
    for form in soup.find_all("form"):
        if form.find("input", attrs={"name": "user_session[password]"}):
            return form
    return None


def is_login_page(html: str) -> bool:
    return _login_form(_soup(html)) is not None


def parse_login_form(html: str) -> tuple[str, str]:
    """Return (form action path, authenticity token)."""
    form = _login_form(_soup(html))
    if form is None:
        raise PageChanged("the sign-in form")
    token = form.find("input", attrs={"name": "authenticity_token"})
    action = form.get("action")
    if not action or token is None or not token.get("value"):
        raise PageChanged("the sign-in form's action or token")
    return str(action), str(token["value"])


def parse_csrf_token(html: str) -> str:
    """The page's CSRF token, which the site's own scripts send with form submits."""
    node = _soup(html).select_one('meta[name="csrf-token"]')
    token = node.get("content") if node else None
    if not token:
        raise PageChanged("the page's csrf-token")
    return str(token)


def parse_absence_form(reply: str) -> str | None:
    """If an in/out reply is the "reason for absence" form, return its answer code, else None.

    The reply is a script carrying the form as an escaped string.
    """
    if "participation[indication_id]" not in reply:
        return None
    html = reply.replace('\\"', '"').replace("\\/", "/")
    node = _soup(html).find("input", attrs={"name": "participation[indication_id]"})
    value = node.get("value") if node else None
    if not value:
        raise PageChanged("the answer code in myClub's form")
    return str(value)


def parse_members(html: str) -> list[Member]:
    """Members this login can act as, from the account menu links.

    The current member's link carries the class "active" (seen on the live site). The page
    lists every member twice, in the desktop menu and in the mobile one.
    """
    members: dict[int, Member] = {}
    for link in _soup(html).find_all("a", href=True):
        try:
            parts = urlsplit(link["href"])
        except ValueError:  # a link that is not a readable address is not a member link
            continue
        if not parts.path.endswith("/flow/select_account"):
            continue
        ids = parse_qs(parts.query).get("id", [])
        if ids and ids[0].isdigit():
            member_id = int(ids[0])
            active = "active" in (link.get("class") or [])
            known = members.get(member_id)
            if known is None:
                members[member_id] = Member(id=member_id, name=_text(link), active=active)
            elif active and not known.active:
                members[member_id] = Member(id=member_id, name=known.name, active=True)
    return list(members.values())


def _kind_and_status(event: Tag) -> tuple[str, str]:
    box = event.select_one(".event-indication-buttons")
    buttons = box.select("a.btn, button.btn") if box else []
    links = [b for b in buttons if b.name == "a" and b.get("data-indication")]
    yes = [b for b in links if b["data-indication"] == "yes"]

    # Plain in/out: two links, "Osallistun" then "En osallistu". The chosen one's
    # data-indication turns into "no_response" (clicking it again withdraws the answer).
    # "in" was seen on the live site; "out" is its mirror image.
    if len(buttons) == 2 and len(links) == 2:
        first, second = links
        values = (first["data-indication"], second["data-indication"])
        if set(values) <= {"yes", "no", "no_response"}:
            if (_text(first), _text(second)) != ("Osallistun", "En osallistu"):
                return "rsvp", "unknown"
            if values == ("yes", "no"):
                classes = [set(b.get("class", [])) - {"btn"} for b in links]
                return "rsvp", "unanswered" if all(c == {"btn-light"} for c in classes) else "unknown"
            if values == ("no_response", "no"):
                return "rsvp", "in"
            if values == ("yes", "no_response"):
                return "rsvp", "out"
            return "rsvp", "unknown"

    if len(buttons) == 1 and len(yes) == 1 and _text(yes[0]) == "Ilmoittaudu":
        return "signup", "n/a"

    disabled = any("disabled" in b.get("class", []) or b.has_attr("disabled") for b in buttons)
    bar = event.select_one(".event-bar")
    if disabled or "Ilmoittautuminen päättynyt" in _text(bar):
        return "closed", "n/a"

    return "none", "n/a"


def _amount_value(text: str) -> float:
    compact = re.sub(r"[  ]", "", text)
    if "," in compact:
        compact = compact.replace(".", "").replace(",", ".")
    return float(compact)


def _price(event: Tag) -> tuple[bool | None, str | None]:
    """(priced, price text). Fails towards "may cost money":

    False only when the whole event block mentions no money at all, or when every
    mention of money was understood and all amounts are zero. Any amount above zero
    means priced. Anything else (a price heading without an amount, a euro sign that
    could not be read) is None: unknown, treated by callers as possibly billed.
    """
    text = _text(event)
    mentions = len(_MONEY_MARK.findall(text))
    if not mentions and _PRICE_HEADING not in text:
        return False, None
    amounts = _AMOUNT.findall(text)
    best = max(amounts, key=_amount_value, default=None)
    if best is not None and _amount_value(best) > 0:
        return True, re.sub(r"[  ]", "", best) + " €"
    if not amounts or len(amounts) != mentions:
        return None, None
    return False, None


def _int_or_none(text: str) -> int | None:
    return int(text) if text.isdigit() else None


def _event(node: Tag) -> Event:
    raw_id = node.get("data-event-id", "")
    raw_start = node.get("data-starts-at", "")
    if not str(raw_id).isdigit():
        raise PageChanged("an event's id (data-event-id)")
    if not str(raw_start).isdigit():
        raise PageChanged(f"event {raw_id}'s start time (data-starts-at)")

    kind, status = _kind_and_status(node)
    priced, price_text = _price(node)
    venue = node.select_one(".event-details .event-venue-name") or node.select_one(".event-venue-name")
    return Event(
        id=int(raw_id),
        starts_at=datetime.fromtimestamp(int(raw_start), tz=HELSINKI),
        time_text=_text(node.select_one(".event-time .time")),
        name=_text(node.select_one(".event-name-text")),
        group=_text(node.select_one(".event-group-name")),
        venue=_text(venue),
        in_count=_int_or_none(_text(node.select_one(".event-indication-marker .indication-amount"))),
        kind=kind,
        my_status=status,
        priced=priced,
        price_text=price_text,
        spots_left=_int_or_none(_text(node.select_one(".queue-status .queue-amount"))),
    )


def parse_event_list(html: str) -> list[Event]:
    """Events from the list page or from a /flow/events/details fragment."""
    soup = _soup(html)
    nodes = soup.select("div.event[data-event-id]")
    if not nodes:
        if soup.select_one(".list-events") is not None:
            return []
        if _login_form(soup) is not None:
            raise NotSignedIn("myClub returned the sign-in page")
        raise PageChanged("the event list (.list-events)")
    return [_event(node) for node in nodes]


def parse_event_details(html: str) -> list[Event]:
    """Events from a /flow/events/details fragment. An empty fragment is no events."""
    soup = _soup(html)
    if _login_form(soup) is not None:
        raise NotSignedIn("myClub returned the sign-in page")
    return [_event(node) for node in soup.select("div.event[data-event-id]")]


def parse_event_index(html: str) -> list[IndexEntry]:
    """The list page's index of all the member's events (id, name, group, venue, month)."""
    soup = _soup(html)
    node = soup.select_one("#events[data-events]")
    if node is None:
        if _login_form(soup) is not None:
            raise NotSignedIn("myClub returned the sign-in page")
        raise PageChanged("the event index (#events[data-events])")
    try:
        rows = json.loads(node["data-events"])
        if not isinstance(rows, list):
            raise ValueError("not a list")
        return [
            IndexEntry(
                id=int(row["id"]),
                name=str(row.get("name") or ""),
                group=str(row.get("group") or ""),
                venue=str(row.get("venue") or ""),
                month=date.fromisoformat(row["month"]).replace(day=1),
                category=row.get("event_category") or None,
            )
            for row in rows
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise PageChanged("a readable event index (id and month for every event)") from None


def parse_participants(html: str, event_id: int) -> Participants:
    soup = _soup(html)
    root = soup.select_one(".indication-list")
    if root is None:
        if _login_form(soup) is not None:
            raise NotSignedIn("myClub returned the sign-in page")
        raise PageChanged("the participant list (.indication-list)")

    groups: dict[str, list[Person]] = {"yes": [], "queue": [], "no": [], "unanswered": []}
    current: str | None = None
    for node in root.select(".indications-for-status, .indication"):
        classes = node.get("class", [])
        if "indications-for-status" in classes:
            title = _text(node.select_one(".pull-left.push-right")) or _text(node)
            # "Ei osallistu" must not be mistaken for "Osallistuu": match on the start.
            current = next((key for label, key in _SECTIONS if title.startswith(label)), None)
            if current is None:
                raise PageChanged(
                    f"a known participant section (got '{title[:30]}'). This program reads myClub in Finnish: "
                    "if your myClub is set to another language, switch it to Finnish in myClub's own settings"
                )
            continue
        if current is None:
            raise PageChanged("a section heading before the first participant")
        name = _text(node.select_one(".member-name"))
        if not name:
            raise PageChanged("a participant's name (.member-name)")
        role = _text(node.select_one(".indication-level")) or None
        groups[current].append(Person(name=name, role=role))

    return Participants(event_id=event_id, **groups)
