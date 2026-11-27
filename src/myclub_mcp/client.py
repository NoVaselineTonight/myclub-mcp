"""The only place that talks to myClub.

Every request, including every redirect hop, is checked by gate.check
before it is sent. Nothing here ever logs or returns the password.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin

import httpx

from . import gate
from .models import Member
from .parse import (
    NotSignedIn,
    PageChanged,
    is_login_page,
    parse_csrf_token,
    parse_login_form,
    parse_members,
)

MAX_REDIRECTS = 5
SCRIPT_ACCEPT = "text/javascript, application/javascript, application/ecmascript, application/x-ecmascript, */*; q=0.01"
USER_AGENT = "myclub-mcp/0.2 (personal attendance helper)"


class MyClubError(Exception):
    """myClub could not be reached or answered with an error."""


class LoginFailed(MyClubError):
    """myClub did not accept the sign-in."""


class MemberNotChosen(MyClubError):
    """It is not settled which member of the login to act as, so nothing is read or changed."""


class _SignedOut(MyClubError):
    """myClub answered 401: the session is gone."""


class MyClubClient:
    def __init__(
        self,
        club: str,
        get_credentials: Callable[[], tuple[str, str]],
        cookie_path: Path | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.club = club
        self.members: list[Member] = []
        self._member_checked = False
        # The member this session acts as. A login with one member has no choice to make;
        # with several (a parent and a child) the caller must name one with act_as().
        self._chosen: Member | None = None
        self._get_credentials = get_credentials
        self._cookie_path = cookie_path
        self._http = httpx.Client(
            transport=transport,
            follow_redirects=False,
            timeout=20.0,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "fi",
                # myClub answers 404 on some pages unless a web page is asked for.
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            },
        )
        self._load_cookies()

    def __repr__(self) -> str:
        return f"MyClubClient(club={self.club!r})"

    # -- public -----------------------------------------------------------

    def get(
        self,
        path: str,
        params: dict[str, str] | None = None,
        *,
        attendance_event_id: int | None = None,
        xhr: bool = False,
        script: bool = False,
    ) -> str:
        """GET a page of the club site, signing in first if needed.

        xhr marks the request as the page's own background request. script asks
        for a JavaScript reply as well, which is how the site's in/out buttons call it.
        """
        url = f"https://{self.club}.myclub.fi{path}"
        full_url = str(httpx.URL(url, params=params)) if params else url
        # Refuse a request that is not allowed before doing anything else at all.
        gate.check("GET", full_url, self.club, attendance_event_id=attendance_event_id)
        self._ensure_member_checked()
        self._require_member()

        headers: dict[str, str] = {}
        if xhr or script:
            headers["X-Requested-With"] = "XMLHttpRequest"
        if script:
            headers["Accept"] = SCRIPT_ACCEPT

        def fetch() -> str | None:
            try:
                return self._request("GET", full_url, attendance_event_id=attendance_event_id, headers=headers)
            except _SignedOut:
                return None

        html = fetch()
        if html is None or is_login_page(html):
            self.login()
            html = fetch()
            if html is None or is_login_page(html):
                raise NotSignedIn("myClub keeps asking to sign in")
        if not (xhr or script):
            self._check_still_acting(html)
        return html

    def submit_form(self, path: str, data: dict[str, str], *, attendance_event_id: int) -> str:
        """POST a form of the club site the way its own scripts do. The gate decides what may be sent."""
        url = f"https://{self.club}.myclub.fi{path}"
        gate.check("POST", url, self.club, attendance_event_id=attendance_event_id, form=data)
        self._ensure_member_checked()
        self._require_member()
        token = parse_csrf_token(self.get("/flow/events", {"display_mode": "list"}))
        headers = {"X-CSRF-Token": token, "X-Requested-With": "XMLHttpRequest", "Accept": SCRIPT_ACCEPT}
        try:
            reply = self._request("POST", url, data=data, attendance_event_id=attendance_event_id, headers=headers)
        except _SignedOut:
            raise NotSignedIn("myClub ended the session while submitting") from None
        if is_login_page(reply):
            raise NotSignedIn("myClub asked to sign in instead of accepting the form")
        return reply

    def login(self) -> None:
        # Start from no session at all. A session that is still valid is sent straight past
        # the sign-in form, so the email and password given now would never be checked: a
        # second person logging in on the same computer would silently keep acting as the first.
        self._http.cookies.clear()
        # Sign in on the club's own site: its session is not shared with id.myclub.fi.
        login_url = f"https://{self.club}.myclub.fi/flow/login"
        page = self._request("GET", login_url)
        result = None
        if is_login_page(page):
            action, token = parse_login_form(page)
            email, password = self._get_credentials()
            result = self._request(
                "POST",
                urljoin(login_url, action),
                data={
                    "authenticity_token": token,
                    "user_session[email]": email,
                    "user_session[password]": password,
                },
            )
            if is_login_page(result):
                raise LoginFailed("myClub did not accept the email and password")

        # The sign-in normally lands on the member's home page; fetch it only if it did not.
        home = result if result is not None and parse_members(result) else None
        if home is None:
            home = self._request("GET", f"https://{self.club}.myclub.fi/flow/")
        if is_login_page(home):
            raise LoginFailed(f"signed in, but {self.club}.myclub.fi still asks to sign in")
        self._check_members(home)
        self._save_cookies()
        if self._chosen is not None and len(self.members) > 1:
            # A new session need not start as the member that was chosen: choose again.
            self._switch_to(self._chosen)

    # -- which member of the login ------------------------------------------

    @property
    def active_member_id(self) -> int | None:
        """The member this session acts as, once that is settled."""
        return self._chosen.id if self._chosen else None

    def members_on_login(self) -> list[Member]:
        """The members this login can act as, signing in first if needed."""
        self._ensure_member_checked()
        return list(self.members)

    def act_as(self, name: str | None) -> Member:
        """Act as the member with this name (or part of it) from now on.

        A login with one member needs no name. With several, a name that fits exactly
        one of them is required: this never falls back to whoever happens to be current.
        """
        self._ensure_member_checked()
        member = self._match(name)
        if len(self.members) == 1:
            self._chosen = member
        else:
            self._switch_to(member)
        return self._chosen

    def _names(self) -> str:
        return ", ".join(member.name for member in self.members)

    def _match(self, name: str | None) -> Member:
        wanted = " ".join(name.split()).casefold() if isinstance(name, str) else ""
        if not wanted:
            if len(self.members) == 1:
                return self.members[0]
            raise MemberNotChosen(
                f"this myClub login has several members: {self._names()}. Ask the user which of them "
                "they mean and pass that name as member. Do not pick one yourself"
            )
        exact = [member for member in self.members if member.name.casefold() == wanted]
        found = exact or [member for member in self.members if wanted in member.name.casefold()]
        if len(found) == 1:
            return found[0]
        shown = "".join(ch for ch in name if ch.isprintable())[:60]
        if found:
            raise MemberNotChosen(
                f"'{shown}' fits several members of this myClub login ({self._names()}). Use the full name"
            )
        raise MemberNotChosen(
            f"this myClub login has no member called '{shown}'. It can act as: {self._names()}. "
            "Nothing was read or changed"
        )

    def _require_member(self) -> None:
        if self._chosen is None:
            self._match(None)  # raises, naming the members to choose from

    def _switch_to(self, member: Member) -> None:
        """Make myClub act as this member, and prove it on the page before going on.

        The request is the account menu's own link. Switching was never seen on the live
        site, so nothing is taken on trust: unless a page then marks exactly this member
        as the current one, no member counts as chosen and every later request is refused.
        """
        self._chosen = None
        if [m.id for m in self.members if m.active] != [member.id]:
            page = self._select(member)
            if page is None:  # the session had ended
                self.login()
                page = self._select(member)
                if page is None:
                    raise NotSignedIn("myClub keeps asking to sign in")
            shown = parse_members(page)
            if not shown:
                shown = parse_members(self._request("GET", f"https://{self.club}.myclub.fi/flow/"))
            if [m.id for m in shown if m.active] != [member.id]:
                raise PageChanged("confirmation that myClub switched to the chosen member")
            self.members = shown
            self._save_cookies()
        self._chosen = next(m for m in self.members if m.id == member.id)

    def _select(self, member: Member) -> str | None:
        """The page myClub answers the switch with, or None if it asks to sign in instead."""
        try:
            page = self._request(
                "GET",
                f"https://{self.club}.myclub.fi/flow/select_account",
                params={"id": str(member.id)},
                select_member_id=member.id,
            )
        except _SignedOut:
            return None
        return None if is_login_page(page) else page

    def _check_still_acting(self, html: str) -> None:
        """A whole page shows who the session acts as: stop if it is not the chosen member.

        Only logins with several members are looked at, so a login with one member is
        never held up by this.
        """
        if len(set(re.findall(r"select_account\?id=(\d+)", html))) < 2:
            return
        shown = parse_members(html)
        chosen = self._chosen
        self.members = shown
        if chosen is None or [m.id for m in shown if m.active] != [chosen.id]:
            self._chosen = None
            raise MyClubError(
                "myClub shows another member as the current one than the one that was chosen, "
                "so this was stopped and nothing further was done. Try again"
            )

    def _ensure_member_checked(self) -> None:
        """Once per process, before anything else: which member does this session act as?

        A session restored from the cookie file is checked too, because a login can
        gain a second member after it was set up.
        """
        if self._member_checked:
            return
        if not len(self._http.cookies.jar):
            self.login()
            return
        try:
            home = self._request("GET", f"https://{self.club}.myclub.fi/flow/")
        except _SignedOut:
            home = None
        if home is None or is_login_page(home):
            self.login()
        else:
            self._check_members(home)

    def _check_members(self, home: str) -> None:
        members = parse_members(home)
        if not members:
            raise PageChanged("the account menu that lists this login's member")
        self.members = members
        self._member_checked = True
        if len(members) == 1:
            self._chosen = members[0]
        elif self._chosen is not None and self._chosen.id not in {member.id for member in members}:
            self._chosen = None

    # -- internals --------------------------------------------------------

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        attendance_event_id: int | None = None,
        select_member_id: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        if params:
            url = str(httpx.URL(url, params=params))
        for _ in range(MAX_REDIRECTS + 1):
            # The gate sees the complete URL, query included, exactly as it will be sent.
            gate.check(
                method,
                url,
                self.club,
                attendance_event_id=attendance_event_id,
                select_member_id=select_member_id,
                form=data,
            )
            try:
                response = self._http.request(method, url, data=data, headers=headers)
            except httpx.HTTPError as error:
                raise MyClubError(f"could not reach myClub ({type(error).__name__})") from None

            if response.status_code in (301, 302, 303, 307, 308) and "location" in response.headers:
                url = urljoin(str(response.request.url), response.headers["location"])
                if response.status_code in (307, 308) and method != "GET":
                    raise MyClubError("myClub asked to repeat a form submission elsewhere; refusing")
                method, data = "GET", None
                continue
            if response.status_code == 401:
                raise _SignedOut("myClub says this session is not signed in")
            if response.status_code >= 400:
                raise MyClubError(f"myClub answered {response.status_code} for {response.request.url.path}")
            return response.text
        raise MyClubError("too many redirects from myClub")

    def _load_cookies(self) -> None:
        if not self._cookie_path or not self._cookie_path.exists():
            return
        try:
            stored = json.loads(self._cookie_path.read_text(encoding="utf-8"))
            for cookie in stored:
                self._http.cookies.set(cookie["name"], cookie["value"], domain=cookie["domain"], path=cookie["path"])
        except (ValueError, KeyError, TypeError, OSError):
            self._http.cookies.clear()

    def _save_cookies(self) -> None:
        if not self._cookie_path:
            return
        stored = [
            {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
            for c in self._http.cookies.jar
        ]
        # The session lives on in memory either way: a file that cannot be written only means
        # signing in again next time, so it must not fail the request that was just answered.
        try:
            self._cookie_path.parent.mkdir(parents=True, exist_ok=True)
            self._cookie_path.write_text(json.dumps(stored), encoding="utf-8")
            if os.name != "nt":
                self._cookie_path.chmod(0o600)  # the session cookie is as good as the password
        except OSError:
            pass
