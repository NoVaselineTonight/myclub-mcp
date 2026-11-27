from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from myclub_mcp.models import IndexEntry, Member
from myclub_mcp.parse import (
    NotSignedIn,
    PageChanged,
    is_login_page,
    parse_event_details,
    parse_event_index,
    parse_event_list,
    parse_login_form,
    parse_members,
    parse_participants,
)

HELSINKI = ZoneInfo("Europe/Helsinki")


@pytest.fixture
def events(fixture_html):
    return parse_event_list(fixture_html("details.html"))


def test_all_events_in_document_order(events):
    assert [e.id for e in events] == [10857073, 10857074, 10848559, 10848752, 11254915, 11512140]


def test_twin_events_kept_apart(events):
    a, b = events[0], events[1]
    assert a.starts_at == b.starts_at
    assert a.name == b.name
    assert (a.group, b.group) == ("LePy tytöt 2014 treenit", "LePy tytöt 2015")
    assert (a.in_count, b.in_count) == (9, 5)


def test_starts_at_is_helsinki(events):
    assert events[0].starts_at == datetime(2026, 12, 1, 16, 0, tzinfo=HELSINKI)
    assert events[0].starts_at.tzname() == "EET"
    assert events[3].starts_at.tzname() == "EEST"
    assert events[3].starts_at.hour == 20


def test_text_fields(events):
    e = events[0]
    assert e.name == "Ryhmä 1: Treenit (laji klo 16-17.15 + oheinen klo 17.15-18.00)"
    assert e.venue == "Leppävaaran liikuntahalli"
    assert e.time_text == "16:00 - 18:00"


def test_kinds(events):
    assert [e.kind for e in events] == ["rsvp", "rsvp", "signup", "closed", "rsvp", "none"]


def test_unanswered_status(events):
    assert events[0].my_status == "unanswered"


def test_non_rsvp_status_is_not_applicable(events):
    assert [e.my_status for e in events[2:4]] == ["n/a", "n/a"]


def test_unknown_buttons(events):
    assert events[5].kind == "none"
    assert events[5].my_status == "n/a"
    assert events[5].in_count is None


def test_unrecognised_rsvp_button_classes_give_unknown_status(fixture_html):
    html = fixture_html("details.html").replace(
        'class="btn btn-light " data-indication="yes" data-remote="true" href="/flow/events/10857073/edit"',
        'class="btn btn-mystery " data-indication="yes" data-remote="true" href="/flow/events/10857073/edit"',
    )
    events = parse_event_list(html)
    assert events[0].kind == "rsvp"
    assert events[0].my_status == "unknown"
    assert events[1].my_status == "unanswered"


def test_priced(events):
    assert events[3].priced is True
    assert events[3].price_text == "75,00 €"
    assert events[4].priced is None
    assert events[4].price_text is None
    assert events[0].priced is False
    assert events[1].priced is False


def test_zero_price_is_not_priced(fixture_html):
    html = fixture_html("details.html").replace("75,00  €", "0,00  €")
    assert parse_event_list(html)[3].priced is False


def test_spots_left(events):
    assert events[2].spots_left == 10
    assert events[0].spots_left is None


def test_members(fixture_html):
    assert parse_members(fixture_html("events_list.html")) == [Member(id=1000001, name="Testi Valmentaja", active=True)]


def test_members_deduplicated(fixture_html):
    link = '<a href="https://lepy.myclub.fi/flow/select_account?id=1000002">Testi Lapsi</a>'
    html = fixture_html("events_list.html").replace("<nav>", "<nav>" + link + link)
    assert [m.id for m in parse_members(html)] == [1000002, 1000001]


def test_participants(fixture_html):
    p = parse_participants(fixture_html("indications.html"), 10857073)
    assert p.event_id == 10857073
    assert len(p.yes) == 9
    assert p.yes[0].name == "Pelaaja Yksi"
    assert p.yes[0].role == "Pelaaja"
    assert p.yes[8].role == "Valmentaja"
    assert p.queue == []
    assert len(p.no) == 2
    assert len(p.unanswered) == 3


def test_participants_unknown_section_raises(fixture_html):
    html = fixture_html("indications.html").replace("Ei vastausta", "Jotain uutta")
    with pytest.raises(PageChanged):
        parse_participants(html, 1)


def test_participants_login_page_raises_not_signed_in(fixture_html):
    with pytest.raises(NotSignedIn):
        parse_participants(fixture_html("login.html"), 1)


def test_login_form(fixture_html):
    assert parse_login_form(fixture_html("login.html")) == ("/flow/user_session", "tok123")


def test_is_login_page(fixture_html):
    assert is_login_page(fixture_html("login.html")) is True
    assert is_login_page(fixture_html("events_list.html")) is False


def test_login_page_raises_not_signed_in(fixture_html):
    with pytest.raises(NotSignedIn):
        parse_event_list(fixture_html("login.html"))


def test_garbage_raises_page_changed():
    with pytest.raises(PageChanged):
        parse_event_list("<html></html>")


def test_event_without_start_time_raises_page_changed(fixture_html):
    html = fixture_html("details.html").replace('data-starts-at="1796133600"', "", 1)
    with pytest.raises(PageChanged):
        parse_event_list(html)


def test_empty_list_is_not_an_error():
    html = '<html><body><div class="list list-events"></div></body></html>'
    assert parse_event_list(html) == []


def test_event_index(fixture_html):
    index = parse_event_index(fixture_html("events_list.html"))
    assert [entry.id for entry in index] == [10857073, 10857074, 10848559, 10848752, 11254915, 11512140]
    assert index[0] == IndexEntry(
        id=10857073,
        name="Ryhmä 1: Treenit (laji klo 16-17.15 + oheinen klo 17.15-18.00)",
        group="LePy tytöt 2014 treenit",
        venue="Leppävaaran liikuntahalli",
        month=date(2026, 12, 1),
        category="Harjoitus",
    )
    assert index[3].month == date(2026, 8, 1)


def test_event_index_on_login_page_raises_not_signed_in(fixture_html):
    with pytest.raises(NotSignedIn):
        parse_event_index(fixture_html("login.html"))


@pytest.mark.parametrize(
    "html",
    [
        "<html></html>",
        '<div id="events" data-events="not json"></div>',
        '<div id="events" data-events="{&quot;a&quot;: 1}"></div>',
        '<div id="events" data-events="[{&quot;name&quot;: &quot;x&quot;}]"></div>',
        '<div id="events" data-events="[{&quot;id&quot;: 5, &quot;month&quot;: &quot;joulukuu&quot;}]"></div>',
    ],
)
def test_event_index_that_looks_wrong_raises_page_changed(html):
    with pytest.raises(PageChanged):
        parse_event_index(html)


def test_empty_event_index_is_fine():
    assert parse_event_index('<div id="events" data-events="[]"></div>') == []


def test_event_details_fragment(fixture_html):
    assert len(parse_event_details(fixture_html("details.html"))) == 6


def test_empty_details_fragment_is_no_events():
    assert parse_event_details("") == []


def test_details_fragment_that_is_the_login_page_raises(fixture_html):
    with pytest.raises(NotSignedIn):
        parse_event_details(fixture_html("login.html"))
