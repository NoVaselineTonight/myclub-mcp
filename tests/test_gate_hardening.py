"""The gate must hold against odd input, not only against the obvious cases."""

import random
import re

import httpx
import pytest

from fake_myclub import EMAIL, PASSWORD, FakeMyClub
from myclub_mcp.client import MyClubClient
from myclub_mcp.gate import BlockedRequest, check

BASE = "https://lepy.myclub.fi"


def allowed(method, url, **kwargs):
    try:
        check(method, url, "lepy", **kwargs)
        return True
    except BlockedRequest:
        return False


@pytest.mark.parametrize(
    "url",
    [
        f"{BASE}/flow/events/１２３",  # full-width digits
        f"{BASE}/flow/events/१२३/indications",  # Devanagari digits
        f"{BASE}/flow/events\n/details",
        f"{BASE}/flow/events\t",
        f"{BASE}/flow/eventś",
        f"{BASE}/flow/events/12 3",
        "https://lepy.myclub.fi:abc/flow/events",
        "https://lepy.myclub.fi:99999999/flow/events",
        "https://[::1/flow/events",
        "https:///flow/events",
        "",
        "not a url",
        f"{BASE}/flow/events#/../../groups/1/members",
    ],
)
def test_odd_urls_are_blocked_not_crashed_on(url):
    assert allowed("GET", url) is False


@pytest.mark.parametrize("method", ["", "GET ", "GET\n", "get\r\nX: y", "HEAD", "OPTIONS", "PUT", "TRACE"])
def test_odd_methods_are_blocked(method):
    assert allowed(method, f"{BASE}/flow/events") is False


@pytest.mark.parametrize(
    "query,ok",
    [
        ("indication=yes", True),
        ("indication=no", True),
        ("indication=no_response", True),
        ("indication=maybe", False),
        ("indication=yes&indication=no", False),
        ("indication=yes&member_id=5", False),
        ("", False),
        ("x=1", False),
        ("indication=", False),
    ],
)
def test_the_change_request_only_passes_with_a_known_indication(query, ok):
    url = f"{BASE}/flow/events/10857073/edit" + (f"?{query}" if query else "")
    assert allowed("GET", url, attendance_event_id=10857073) is ok


@pytest.mark.parametrize(
    "path_and_query,ok",
    [
        ("/flow/events/details?ids=1", True),
        ("/flow/events/details?ids=1,22,333", True),
        ("/flow/events/details?ids=1%2C22", True),
        ("/flow/events/details", False),
        ("/flow/events/details?ids=", False),
        ("/flow/events/details?ids=1;2", False),
        ("/flow/events/details?ids=1&all=1", False),
        ("/flow/events/details?ids=abc", False),
        ("/flow/events?display_mode=list", True),
        ("/flow/events", True),
        ("/flow/events?display_mode=calendar&x=1", False),
        ("/flow/events?filter=all", False),
        ("/flow/events/5/indications?x=1", False),
        ("/flow/login?return_to=https://evil.example", False),
        ("/login?x=1", False),
        ("/flow/?x=1", False),
    ],
)
def test_queries_are_pinned(path_and_query, ok):
    assert allowed("GET", BASE + path_and_query) is ok


def test_sign_in_submit_takes_no_query():
    form = {"authenticity_token": "t", "user_session[email]": "a@b.c", "user_session[password]": "p"}
    assert allowed("POST", f"{BASE}/flow/user_session", form=form) is True
    assert allowed("POST", f"{BASE}/flow/user_session?x=1", form=form) is False
    assert allowed("POST", f"{BASE}/flow/user_session") is False


# An independent, deliberately dumb description of everything that may ever be sent.
STRICT = [
    ("GET", r"/login", r""),
    ("GET", r"/flow/login", r""),
    ("POST", r"/flow/user_session", r""),
    ("GET", r"/flow/", r""),
    ("GET", r"/flow/events", r"|display_mode=list"),
    ("GET", r"/flow/events/details", r"ids=[0-9]+(,[0-9]+)*"),
    ("GET", r"/flow/events/[0-9]+/indications", r""),
    ("GET", r"/flow/events/7/edit", r"indication=(yes|no|no_response)"),
]
PIECES = [
    "/", "flow", "events", "details", "edit", "indications", "login", "user_session", "groups", "management",
    "members", "7", "8", "12345", "..", "%2e%2e", "?", "&", "=", "ids", "indication", "yes", "no", "no_response",
    "display_mode", "list", ",", ";", "#", "@", ":", " ", "x", "１", "\n",
]


def test_fuzz_nothing_outside_the_strict_list_ever_passes():
    rng = random.Random(20261127)
    passed = 0
    for _ in range(40000):
        method = rng.choice(["GET", "GET", "GET", "POST", "PUT", "DELETE", "PATCH"])
        tail = "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 9)))
        host = rng.choice(["lepy.myclub.fi"] * 6 + ["id.myclub.fi", "evil.example", "lepy.myclub.fi.evil.example"])
        url = f"https://{host}/{tail.lstrip('/')}"
        if not allowed(method, url, attendance_event_id=7):
            continue
        passed += 1
        path, _, query = url[len("https://lepy.myclub.fi"):].partition("?")
        assert host == "lepy.myclub.fi", url
        assert any(
            method == m and re.fullmatch(p, path) and re.fullmatch(q, query) for m, p, q in STRICT
        ), f"{method} {url!r} passed the gate but is not on the strict list"
    assert passed > 0  # the fuzzer does reach allowed requests


def test_the_client_shows_the_gate_the_query_it_will_send():
    site = FakeMyClub()
    client = MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(site))
    client.get("/flow/events", {"display_mode": "list"})
    sent = len(site.requests)
    with pytest.raises(BlockedRequest):
        client.get("/flow/events/details", {"ids": "1;2"})
    with pytest.raises(BlockedRequest):
        client.get("/flow/events", {"display_mode": "list", "group_id": "5"})
    with pytest.raises(BlockedRequest):
        client.get("/flow/events/10857073/edit", {"indication": "delete"}, attendance_event_id=10857073, script=True)
    assert len(site.requests) == sent
