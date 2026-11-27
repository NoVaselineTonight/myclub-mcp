"""Plain data the rest of the program passes around."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

Kind = Literal["rsvp", "signup", "closed", "none"]
MyStatus = Literal["in", "out", "unanswered", "unknown", "n/a"]


@dataclass(frozen=True)
class Event:
    id: int
    starts_at: datetime  # aware, Europe/Helsinki
    time_text: str
    name: str
    group: str
    venue: str
    in_count: int | None
    kind: Kind
    my_status: MyStatus
    priced: bool | None  # None: a price block exists but no amount could be read
    price_text: str | None = None
    spots_left: int | None = None
    category: str | None = None  # Harjoitus, Ottelu, Turnaus, Kurssi... from the index


@dataclass(frozen=True)
class IndexEntry:
    """One row of the list page's index of all the member's events."""

    id: int
    name: str
    group: str
    venue: str
    month: date  # first day of the month the event starts in
    category: str | None


@dataclass(frozen=True)
class Person:
    name: str
    role: str | None


@dataclass(frozen=True)
class Participants:
    event_id: int
    yes: list[Person]
    queue: list[Person]
    no: list[Person]
    unanswered: list[Person]


@dataclass(frozen=True)
class Member:
    id: int
    name: str
    active: bool = False  # the account menu marks this one as the current member
