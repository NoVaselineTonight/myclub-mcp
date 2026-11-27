"""The request gate: the only list of requests this program may send.

The myClub login may be an official club account. Anything not listed here is
refused before it leaves the machine. Add a rule only for a specific path
whose effect is known, together with a test.

Only the club's own site is ever contacted: it has its own sign-in form, so
id.myclub.fi is not needed.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit

_CLUB_NAME = re.compile(r"[a-z0-9-]+")
_SAFE_URL = re.compile(r"[\x21-\x7e]+")  # printable ASCII, no spaces or control characters

_NO_QUERY: dict[str, str] = {}

# (method, path pattern, allowed query). Paths and query values are full matches;
# a query must contain exactly the listed keys, each once. "?" after a key marks it optional.
_RULES = [
    # sign-in: the form (signed-out visitors are sent to /login) and its submit
    ("GET", r"/login", _NO_QUERY),
    ("GET", r"/flow/login", _NO_QUERY),
    ("POST", r"/flow/user_session", _NO_QUERY),
    # reading
    ("GET", r"/flow/", _NO_QUERY),
    ("GET", r"/flow/events", {"display_mode?": r"list"}),
    ("GET", r"/flow/events/details", {"ids": r"[0-9]+(,[0-9]+)*"}),
    ("GET", r"/flow/events/[0-9]+/indications", _NO_QUERY),
]

# Allowed only for the one event a set_my_attendance call is acting on.
# Despite its name and method, GET .../edit?indication=... IS the change:
# on the live site it marks the member in or out with no further request.
_ATTENDANCE_PATH = r"/flow/events/([0-9]+)/edit"
_ATTENDANCE_QUERY = {"indication": r"yes|no|no_response"}

# Marking out is the one case with a second request: the "edit" GET returns a small
# form (optional reason for absence) and submitting it is the change. On the live
# site that submit is POST /flow/events/{id} with exactly these fields. The same
# address would also accept edits to the event itself, so the body is pinned.
_ABSENCE_PATH = r"/flow/events/([0-9]+)"
_ABSENCE_FORM = {
    "_method": r"patch",
    "participation[indication_id]": r"3",
    "participation[comment]": r"[^\x00-\x1f]{0,300}",
}
# Switching to another member of the same login (a parent and a child): the account menu's
# own link. Allowed only for the one member the caller named, which the client takes from
# that menu. NOT yet seen on the live site: the client checks on the page that myClub
# really switched, and refuses to go on when it did not.
_SELECT_PATH = "/flow/select_account"

_SIGN_IN_FORM = {
    "authenticity_token": r"[!-~]+",
    "user_session[email]": r"[^\x00-\x1f]+",
    "user_session[password]": r"[^\x00-\x1f]+",
}


class BlockedRequest(Exception):
    """Raised instead of sending a request that is not on the allowlist."""


def _query_ok(query: str, allowed: dict[str, str]) -> bool:
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=False) if query else []
    if query and not pairs:
        return False
    seen: dict[str, str] = {}
    for key, value in pairs:
        if key in seen:
            return False
        seen[key] = value
    for spec, pattern in allowed.items():
        key, optional = spec.rstrip("?"), spec.endswith("?")
        if key not in seen:
            if not optional:
                return False
            continue
        if not re.fullmatch(pattern, seen.pop(key), flags=re.ASCII):
            return False
    return not seen


def _form_ok(form: object, allowed: dict[str, str]) -> bool:
    if not isinstance(form, dict) or set(form) != set(allowed):
        return False
    return all(
        isinstance(form[key], str) and re.fullmatch(pattern, form[key]) is not None
        for key, pattern in allowed.items()
    )


def check(
    method: str,
    url: str,
    club: str,
    *,
    attendance_event_id: int | None = None,
    select_member_id: int | None = None,
    form: dict[str, str] | None = None,
) -> None:
    """Return None if the request is allowed, raise BlockedRequest otherwise.

    `url` must be the complete URL that will be sent, including its query, and
    `form` the complete body of a POST.
    """
    shown_method = method if isinstance(method, str) and method.isalpha() else "?"

    def blocked(why: str, where: str = "") -> BlockedRequest:
        return BlockedRequest(f"blocked: {shown_method} {where} ({why})".replace("  ", " "))

    if not isinstance(method, str) or method.upper() not in ("GET", "POST") or method != method.strip():
        raise blocked("method not allowed")
    method = method.upper()
    if not isinstance(url, str) or not _SAFE_URL.fullmatch(url):
        raise blocked("url has unusual characters")
    if not _CLUB_NAME.fullmatch(club or ""):
        raise blocked("invalid club name")

    try:
        parts = urlsplit(url)
        port, host = parts.port, parts.hostname or ""
        has_credentials = bool(parts.username or parts.password)
    except ValueError:
        raise blocked("url cannot be parsed") from None

    path = parts.path
    where = f"{host}{path}"
    if parts.scheme != "https":
        raise blocked("not https", where)
    if has_credentials or port is not None:
        raise blocked("credentials or port in url", where)
    if parts.fragment:
        raise blocked("fragment in url", where)
    if ".." in path or "%" in path or "\\" in path:
        raise blocked("suspicious path", where)
    if host != f"{club}.myclub.fi":
        raise blocked("host not allowed", where)

    for rule_method, pattern, query in _RULES:
        if method == rule_method and re.fullmatch(pattern, path, flags=re.ASCII):
            if not _query_ok(parts.query, query):
                raise blocked("query not allowed", where)
            if method == "POST" and not _form_ok(form, _SIGN_IN_FORM):
                raise blocked("form fields not allowed", where)
            if method == "GET" and form is not None:
                raise blocked("a GET carries no form", where)
            return None

    if method == "GET" and path == _SELECT_PATH and select_member_id is not None:
        named = isinstance(select_member_id, int) and not isinstance(select_member_id, bool) and select_member_id > 0
        if form is None and named and parts.query == f"id={select_member_id}":
            return None
        raise blocked("not the member being selected", where)

    match = re.fullmatch(_ATTENDANCE_PATH, path, flags=re.ASCII)
    if method == "GET" and match and attendance_event_id is not None:
        if int(match.group(1)) != attendance_event_id:
            raise blocked("not the event being changed", where)
        if _query_ok(parts.query, _ATTENDANCE_QUERY):
            return None
        raise blocked("query not allowed", where)

    match = re.fullmatch(_ABSENCE_PATH, path, flags=re.ASCII)
    if method == "POST" and match and attendance_event_id is not None:
        if int(match.group(1)) != attendance_event_id:
            raise blocked("not the event being changed", where)
        if parts.query:
            raise blocked("query not allowed", where)
        if _form_ok(form, _ABSENCE_FORM):
            return None
        raise blocked("form fields not allowed", where)

    raise blocked("not on the allowlist", where)
