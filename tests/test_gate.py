import pytest

from myclub_mcp.gate import BlockedRequest, check

ALLOWED = [
    ("GET", "https://lepy.myclub.fi/flow/"),
    ("GET", "https://lepy.myclub.fi/flow/events"),
    ("GET", "https://lepy.myclub.fi/flow/events/details?ids=10857073,10857074"),
    ("GET", "https://lepy.myclub.fi/flow/events/10857073/indications"),
    ("GET", "https://lepy.myclub.fi/login"),
    ("GET", "https://lepy.myclub.fi/flow/login"),
    ("POST", "https://lepy.myclub.fi/flow/user_session"),
]
BLOCKED = [
    ("GET", "https://lepy.myclub.fi/groups/97983/members"),
    ("GET", "https://lepy.myclub.fi/management"),
    ("GET", "https://lepy.myclub.fi/flow/notifications"),
    ("GET", "https://lepy.myclub.fi/flow/invoices"),
    ("GET", "https://lepy.myclub.fi/flow/courses"),
    ("GET", "https://lepy.myclub.fi/flow/profile"),
    ("GET", "https://lepy.myclub.fi/flow/select_account"),
    ("GET", "https://lepy.myclub.fi/flow/events/10857073/edit"),
    ("GET", "https://lepy.myclub.fi/flow/events/10857073/edit?indication=yes"),
    ("GET", "https://lepy.myclub.fi/flow/events/10857073"),
    ("GET", "https://lepy.myclub.fi/flow/events/details"),
    ("POST", "https://lepy.myclub.fi/flow/events/10857073"),
    ("PATCH", "https://lepy.myclub.fi/flow/events/10857073"),
    ("DELETE", "https://lepy.myclub.fi/flow/events/10857073"),
    ("POST", "https://lepy.myclub.fi/flow/events"),
    ("GET", "https://lepy.myclub.fi/flow/user_session"),
    ("POST", "https://lepy.myclub.fi/flow/login"),
    ("POST", "https://lepy.myclub.fi/login"),
    ("GET", "https://lepy.myclub.fi/flow/password_resets/new"),
    ("GET", "https://lepy.myclub.fi/flow/user/new"),
    ("GET", "https://id.myclub.fi/flow/login"),
    ("GET", "https://id.myclub.fi/flow/home"),
    ("POST", "https://id.myclub.fi/flow/user_session"),
    ("GET", "https://other.myclub.fi/flow/events"),
    ("GET", "https://lepy.myclub.fi.evil.example/flow/events"),
    ("GET", "https://evil.example/flow/events"),
    ("GET", "https://user@lepy.myclub.fi/flow/events"),
    ("GET", "https://lepy.myclub.fi:8443/flow/events"),
    ("GET", "http://lepy.myclub.fi/flow/events"),
    ("GET", "https://lepy.myclub.fi/flow/events/../../groups/1/members"),
    ("GET", "https://lepy.myclub.fi/flow/events/%2e%2e/%2e%2e/groups/1/members"),
    ("GET", "https://lepy.myclub.fi/flow/events/10857073/indications/"),
    ("GET", "https://lepy.myclub.fi/flow/events/abc"),
]


@pytest.mark.parametrize("method,url", ALLOWED)
def test_allowed(method, url):
    form = {"authenticity_token": "t", "user_session[email]": "a@b.c", "user_session[password]": "p"} if method == "POST" else None
    assert check(method, url, "lepy", form=form) is None


@pytest.mark.parametrize("method,url", BLOCKED)
def test_blocked(method, url):
    with pytest.raises(BlockedRequest):
        check(method, url, "lepy")


def test_edit_needs_matching_event():
    url = "https://lepy.myclub.fi/flow/events/10857073/edit?indication=yes"
    assert check("GET", url, "lepy", attendance_event_id=10857073) is None
    with pytest.raises(BlockedRequest):
        check("GET", url, "lepy", attendance_event_id=1)


def test_query_string_ignored_for_matching():
    assert check("GET", "https://lepy.myclub.fi/flow/events?display_mode=list", "lepy") is None


def test_method_is_case_insensitive():
    assert check("get", "https://lepy.myclub.fi/flow/events", "lepy") is None


def test_blocked_message_names_method_and_path_but_not_query():
    with pytest.raises(BlockedRequest) as exc:
        check("GET", "https://lepy.myclub.fi/groups/1/members?secret=abc", "lepy")
    assert "/groups/1/members" in str(exc.value)
    assert "secret" not in str(exc.value)


def test_club_name_cannot_smuggle_a_host():
    with pytest.raises(BlockedRequest):
        check("GET", "https://evil.example/flow/events", "evil.example/x")


SWITCH = "https://lepy.myclub.fi/flow/select_account"


def test_switching_member_is_allowed_only_to_the_member_the_caller_named():
    assert check("GET", f"{SWITCH}?id=1000002", "lepy", select_member_id=1000002) is None


@pytest.mark.parametrize(
    "method,url,named",
    [
        ("GET", f"{SWITCH}?id=1000002", None),  # nobody was named
        ("GET", f"{SWITCH}?id=1000003", 1000002),  # another member than the one named
        ("GET", SWITCH, 1000002),
        ("GET", f"{SWITCH}?id=1000002&next=/management", 1000002),
        ("GET", f"{SWITCH}?id=1000002&id=1000003", 1000002),
        ("GET", f"{SWITCH}?id=01000002x", 1000002),
        ("POST", f"{SWITCH}?id=1000002", 1000002),
        ("GET", "https://id.myclub.fi/flow/select_account?id=1000002", 1000002),
    ],
)
def test_other_switch_requests_are_blocked(method, url, named):
    with pytest.raises(BlockedRequest):
        check(method, url, "lepy", select_member_id=named)


def test_naming_a_member_opens_nothing_else():
    with pytest.raises(BlockedRequest):
        check("GET", "https://lepy.myclub.fi/flow/profile", "lepy", select_member_id=1000002)
    with pytest.raises(BlockedRequest):
        check("GET", "https://lepy.myclub.fi/flow/events/10857073/edit?indication=yes", "lepy", select_member_id=1000002)
