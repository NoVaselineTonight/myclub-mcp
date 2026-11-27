"""The only place that talks to myClub.

Every request, including every redirect hop, is checked by gate.check
before it is sent. Nothing here ever logs or returns the password.
"""

from __future__ import annotations

import json
import os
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
USER_AGENT = "myclub-mcp/0.1 (personal attendance helper)"


class MyClubError(Exception):
    """myClub could not be reached or answered with an error."""


class LoginFailed(MyClubError):
    """myClub did not accept the sign-in."""


class MultipleMembers(MyClubError):
    """The login has several members and this program cannot yet choose between them."""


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
        self._refusal: MultipleMembers | None = None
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
        if self._refusal is not None:
            raise self._refusal
        self._ensure_member_checked()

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
        return html

    def submit_form(self, path: str, data: dict[str, str], *, attendance_event_id: int) -> str:
        """POST a form of the club site the way its own scripts do. The gate decides what may be sent."""
        url = f"https://{self.club}.myclub.fi{path}"
        gate.check("POST", url, self.club, attendance_event_id=attendance_event_id, form=data)
        if self._refusal is not None:
            raise self._refusal
        self._ensure_member_checked()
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
        if self._refusal is not None:
            raise self._refusal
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
        if len(members) > 1:
            names = ", ".join(member.name for member in members)
            # Sticky: drop the session so nothing can act as an unknown member later.
            self._refusal = MultipleMembers(
                f"this login has several members ({names}); choosing between them is not supported yet"
            )
            self._http.cookies.clear()
            if self._cookie_path:
                self._cookie_path.unlink(missing_ok=True)
            raise self._refusal
        self.members = members
        self._member_checked = True

    # -- internals --------------------------------------------------------

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        attendance_event_id: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        if params:
            url = str(httpx.URL(url, params=params))
        for _ in range(MAX_REDIRECTS + 1):
            # The gate sees the complete URL, query included, exactly as it will be sent.
            gate.check(method, url, self.club, attendance_event_id=attendance_event_id, form=data)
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
