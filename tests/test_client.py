import httpx
import pytest

from fake_myclub import EMAIL, PASSWORD, FakeMyClub, fixture
from myclub_mcp.client import LoginFailed, MultipleMembers, MyClubClient, MyClubError
from myclub_mcp.gate import BlockedRequest
from myclub_mcp.parse import NotSignedIn


def make_client(server, tmp_path=None, password=PASSWORD):
    return MyClubClient(
        "lepy",
        lambda: (EMAIL, password),
        cookie_path=(tmp_path / "cookies.json") if tmp_path else None,
        transport=httpx.MockTransport(server),
    )


def test_get_is_gated():
    server = FakeMyClub()
    with pytest.raises(BlockedRequest):
        make_client(server).get("/groups/1/members")
    assert server.requests == []


def test_signs_in_when_redirected_to_login():
    server = FakeMyClub()
    html = make_client(server).get("/flow/events")
    assert 'id="events"' in html
    assert server.count("POST") == 1


def test_relogin_once_when_login_page_comes_back_with_200():
    server = FakeMyClub(signed_out_status=200)
    html = make_client(server).get("/flow/events")
    assert 'id="events"' in html
    assert server.count("POST") == 1


def test_login_post_carries_token_and_credentials():
    server = FakeMyClub()
    make_client(server).get("/flow/events")
    assert server.posts == [
        {
            "authenticity_token": ["tok123"],
            "user_session[email]": [EMAIL],
            "user_session[password]": [PASSWORD],
        }
    ]


def test_wrong_password_raises_login_failed_without_leaking_it():
    server = FakeMyClub()
    client = make_client(server, password="wrong-pw-987")
    with pytest.raises(LoginFailed) as exc:
        client.get("/flow/events")
    assert "wrong-pw-987" not in str(exc.value)
    assert "wrong-pw-987" not in repr(client)
    assert server.count("POST") == 1


def test_club_that_keeps_asking_to_sign_in_raises():
    server = FakeMyClub(never_signs_in=True)
    with pytest.raises((NotSignedIn, LoginFailed)):
        make_client(server).get("/flow/events")
    assert server.count("POST") == 1


def test_second_get_reuses_the_session():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events")
    client.get("/flow/events/10857073/indications")
    assert server.count("POST") == 1


def test_cookies_round_trip(tmp_path):
    server = FakeMyClub()
    make_client(server, tmp_path).get("/flow/events")
    assert server.count("POST") == 1
    make_client(server, tmp_path).get("/flow/events")
    assert server.count("POST") == 1


def test_corrupt_cookie_file_is_ignored(tmp_path):
    (tmp_path / "cookies.json").write_text("{not json", encoding="utf-8")
    server = FakeMyClub()
    assert 'id="events"' in make_client(server, tmp_path).get("/flow/events")


def test_redirect_to_blocked_path_raises_and_is_not_followed():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events")
    server.overrides[("lepy.myclub.fi", "/flow/events")] = httpx.Response(
        302, headers={"location": "/groups/1/members"}
    )
    with pytest.raises(BlockedRequest):
        client.get("/flow/events")
    assert server.count("GET", "/groups/1/members") == 0


def test_redirect_off_site_raises_and_is_not_followed():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events")
    server.overrides[("lepy.myclub.fi", "/flow/events")] = httpx.Response(
        302, headers={"location": "https://example.com/flow/events"}
    )
    with pytest.raises(BlockedRequest):
        client.get("/flow/events")
    assert all(host != "example.com" for _, host, _ in server.requests)


def test_redirect_loop_stops():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events")
    server.overrides[("lepy.myclub.fi", "/flow/events")] = httpx.Response(302, headers={"location": "/flow/events"})
    with pytest.raises(MyClubError):
        client.get("/flow/events")
    assert server.count("GET", "/flow/events") < 12


def test_server_error_raises():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events")
    server.overrides[("lepy.myclub.fi", "/flow/events")] = httpx.Response(500, text="boom")
    with pytest.raises(MyClubError) as exc:
        client.get("/flow/events")
    assert "500" in str(exc.value)


def test_network_failure_raises_myclub_error():
    def handler(request):
        raise httpx.ConnectError("no route", request=request)

    client = MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(handler))
    with pytest.raises(MyClubError):
        client.get("/flow/events")


def test_xhr_flag_sets_header():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events/10857073/indications", xhr=True)
    assert server.headers[-1].get("x-requested-with") == "XMLHttpRequest"
    client.get("/flow/events")
    assert "x-requested-with" not in server.headers[-1]


def test_params_are_sent():
    server = FakeMyClub()
    seen = {}

    def spy(request):
        seen["query"] = request.url.query.decode()
        return server(request)

    client = MyClubClient("lepy", lambda: (EMAIL, PASSWORD), cookie_path=None, transport=httpx.MockTransport(spy))
    client.get("/flow/events", {"display_mode": "list"})
    assert seen["query"] == "display_mode=list"


def test_more_than_one_member_refused():
    server = FakeMyClub()
    extra = '<a href="https://lepy.myclub.fi/flow/select_account?id=1000002">Testi Lapsi</a>'
    server.pages["/flow/"] = fixture("events_list.html").replace("<nav>", "<nav>" + extra)
    with pytest.raises(MultipleMembers) as exc:
        make_client(server).get("/flow/events")
    assert "Testi Lapsi" in str(exc.value)


def test_members_known_after_login():
    server = FakeMyClub()
    client = make_client(server)
    client.get("/flow/events")
    assert [m.id for m in client.members] == [1000001]


def test_signs_in_at_the_club_site_only():
    server = FakeMyClub()
    make_client(server).get("/flow/events")
    assert {host for _, host, _ in server.requests} == {"lepy.myclub.fi"}


def test_asks_for_a_web_page():
    server = FakeMyClub()
    make_client(server).get("/flow/events")
    assert all("text/html" in headers.get("accept", "") for headers in server.headers)
