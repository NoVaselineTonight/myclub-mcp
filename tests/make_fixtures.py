"""Builds the anonymized HTML fixtures from the structure observed on the live site.

Run: python tests/make_fixtures.py
All names are placeholders. Never paste real pages here.
"""

from pathlib import Path

F = Path(__file__).parent / "fixtures"

TREENIT = "Ryhmä 1: Treenit (laji klo 16-17.15 + oheinen klo 17.15-18.00)"


def event(eid, ts, day, time, name, group, venue, amount, buttons, status_html="", extra=""):
    return f"""
<div class="event" data-event-id="{eid}" data-week="2026-49" data-starts-at="{ts}">
 <div class="row list-time-container"><div class="col-12 col-md-2"><div class="list-time-header text-left "><span class=""></span></div></div></div>
 <div class="details"><div class="event-container">
  <div class="event-bar" data-toggle="collapse" href="#event-content-{eid}"><div class="row row-semi-dense">
   <div class="col-6 col-md-3 col-xl-2 event-time"><div class="event-detail"><span class="day">{day}</span> <span class="time">{time}</span><i class="fa fa-chevron-down event-arrow"></i></div></div>
   <div class="col-6 d-md-none event-indication-status"><div class="event-detail">{status_html}<div class="d-md-none text-center event-venue-name"><i class="fa fa-map-marker"></i> {venue}</div></div></div>
   <div class="col-12 col-md-9 col-xl-5 event-details"><div class="event-detail"><div class="event-name">
     <div class="event-comments-count" data-react-class="TklCommentsCount"></div>
     <div class="event-name-color" data-react-class="TklCategoryColorMarker"><span class="event-category-color dark"></span></div>
     <span class="event-name-text">{name} </span>
     <div class="event-group-name pull-left"><i>{group}</i></div>
     <div class="d-none d-md-block text-right event-venue-name"><i class="fa fa-map-marker"></i> {venue}</div>
   </div></div></div>
   <div class="col-3 col-md-2 col-xl-1 event-indication-marker"><div class="event-detail">{amount}</div></div>
   <div class="d-none d-md-block col-md-5 col-xl-2 event-indication-status"><div class="event-detail">{status_html}</div></div>
   <div class="col-9 col-md-5 col-xl-2 event-indication-buttons"><div class="event-detail text-center">{buttons}</div></div>
  </div></div>
  <div id="event-content-{eid}" class="event-content collapse ">
   <div class="event-details-container no-border"><div class="tab-content event-details-container">
    <div class="tab-pane active" id="info-tab-{eid}"><a href="/flow/events/{eid}">Avaa tapahtumasivu</a></div>
    <div class="tab-pane" id="indications-tab-{eid}"><div class="indications"><div class="indication-list" data-url="/flow/events/{eid}/indications"></div></div></div>
   </div></div>
   {extra}
  </div>
 </div></div>
</div>"""


def amount(n):
    return f'<span class="indication-amount in">{n}</span>'


def rsvp(eid, mine=None):
    """The in/out buttons. mine: None (unanswered), "in" or "out".

    "in" is copied from the live site: the chosen button turns btn-success and its
    data-indication becomes "no_response" (clicking it again withdraws the answer).
    "out" was not observed live; it is the mirror image.
    """
    if mine is None:
        return (
            '<div class="btn-group">'
            f'<a class="btn btn-light " data-indication="yes" data-remote="true" href="/flow/events/{eid}/edit"><i class="fa fa-check-circle"></i> Osallistun</a>'
            f'<a class="btn btn-light " data-indication="no" data-remote="true" href="/flow/events/{eid}/edit"><i class="fa fa-times-circle"></i> En osallistu</a>'
            "</div>"
        )
    yes = ("btn btn-success", "no_response") if mine == "in" else ("btn btn-light", "yes")
    no = ("btn btn-danger", "no_response") if mine == "out" else ("btn btn-light", "no")
    return (
        '<div class="btn-group">'
        f'<a class="{yes[0]}" data-indication="{yes[1]}" data-remote="true" href="/flow/events/{eid}/edit"><i class="push-right fa fa-check-circle"></i>Osallistun</a>'
        f'<a class="{no[0]}" data-indication="{no[1]}" data-remote="true" href="/flow/events/{eid}/edit"><i class="push-right fa fa-times-circle"></i>En osallistu</a>'
        "</div>"
    )


def spots(n):
    return (
        '<span class="queue-status"><span class="queue-status-text">Paikkoja jäljellä</span>'
        f'<span class="queue-amount">{n}</span></span>'
    )


def price(body):
    return (
        '<div class="event-registration-info event-details-container"><h5>Hintatiedot</h5>'
        "<div>Lasku toimitetaan ilmoittautumisen jälkeen</div>"
        '<ul class="list-group striped-list"><li class="list-group-item border-0">'
        f'<div class="justify-content-between align-items-center">{body}</div></li></ul></div>'
    )


EVENTS = [
    # (id, starts_at, day, time, name, group, venue, category, month)
    (10857073, 1796133600, "ti 1.12.", "16:00 - 18:00", TREENIT, "LePy tytöt 2014 treenit",
     "Leppävaaran liikuntahalli", "Harjoitus", "2026-12-01"),
    (10857074, 1796133600, "ti 1.12.", "16:00 - 18:00", TREENIT, "LePy tytöt 2015",
     "Leppävaaran liikuntahalli", "Harjoitus", "2026-12-01"),
    (10848559, 1796320800, "to 3.12.", "20:00 - 21:30", "Torstain vuoro",
     "Torstain yhteisryhmä syksy 2026", "Perkkaan koulu", "Harjoitus", "2026-12-01"),
    (10848752, 1787245200, "to 20.8.", "20:00", "Ilmoittautuminen torstain yhteisryhmään",
     "Torstain yhteisryhmä syksy 2026", "Perkkaan koulu", "Kurssi", "2026-08-01"),
    (11254915, 1796461200, "la 5.12.", "11:00 - 12:00", "Heittokoulu", "Juniorijoukkueet",
     "Karakallion koulu", "Harjoitus", "2026-12-01"),
    (11512140, 1796562000, "su 6.12.", "15:00", "Pikkujoulut", "Valmentajat", "Namika Areena",
     "Turnaus", "2026-12-01"),
]

_EXTRAS = {
    10857073: (amount(9), rsvp(10857073), "", ""),
    10857074: (amount(5), rsvp(10857074), "", ""),
    10848559: (amount(12),
               '<div class="btn-group"><a class="btn btn-light" data-indication="yes" data-remote="true" '
               'href="/flow/events/10848559/edit">Ilmoittaudu</a></div>', spots(10), ""),
    10848752: (amount(15),
               '<div class="btn-group"><button class="btn btn-success disabled"><i class="fa fa-check-circle"></i> '
               "Osallistun</button></div>", spots(10),
               price('<span>Aikuisten harrastekoris</span><span class="price-span-shrink">75,00  €</span>')),
    11254915: (amount(3), rsvp(11254915), "", price("<span>Hinta sovitaan erikseen</span>")),
    11512140: ("", '<div class="btn-group"><a class="btn btn-light" href="/flow/events/11512140/jotain">Lisätiedot</a></div>',
               "", ""),
}


def event_blocks():
    """Event id -> the HTML block the details endpoint returns for it."""
    blocks = {}
    for eid, ts, day, time, name, group, venue, _category, _month in EVENTS:
        count, buttons, status, extra = _EXTRAS[eid]
        blocks[eid] = event(eid, ts, day, time, name, group, venue, count, buttons, status, extra)
    return blocks


def index_entries():
    return [
        {"id": eid, "name": name, "group": group, "venue": venue, "month": month, "event_category": category}
        for eid, _ts, _day, _time, name, group, venue, category, month in EVENTS
    ]


MEMBERS = [(1000001, "Testi Valmentaja")]


def member_links(members=MEMBERS, active=1000001):
    """The account menu's member links. On the live site (seen 2026-11-27 on a login with one
    member) the current member's link carries the class "active"."""
    return "\n".join(
        f'<a class="{"active " if member_id == active else ""}dropdown-item dropdown-subitem" '
        f'href="https://lepy.myclub.fi/flow/select_account?id={member_id}">{name}</a>'
        for member_id, name in members
    )


def list_page(entries, members=MEMBERS, active=1000001):
    """The list page as the real site serves it: an index of events, details loaded separately."""
    import html
    import json

    index = html.escape(json.dumps(entries, ensure_ascii=False), quote=True)
    return f"""<!DOCTYPE html><html lang="fi"><head><title>Tapahtumat</title><meta name="csrf-token" content="csrf-fixture"></head>
<body class="events index production nice-checkboxes">
<nav><a href="/flow/events">Tapahtumat</a>
{member_links(members, active)}
<a href="/flow/logout">Kirjaudu ulos</a></nav>
<div class="events-index"><div id="events" data-events="{index}" data-url="/flow/events/details" data-loaded="false">
<div class="list list-events"></div>
<div class="loading-more-indicator hidden"></div>
</div></div></body></html>"""


def events_list():
    return list_page(index_entries())


def details():
    return "".join(event_blocks().values())


def person(mid, name, role, cls):
    return (
        f'<div class="col-lg-4 col-xl-3"><div class="indication {cls} clickable" data-member-id="{mid}" '
        f'data-show-contacts="true" data-contact-url="/flow/contacts/{mid}">'
        '<img class="avatar" src="/a.jpg"><div class="indication-body">'
        f'<div class="member-name">{name}</div><div class="small">'
        f'<div class="indication-level"><span class="level-color-indicator blank"></span>{role}</div>'
        '<div class="contact-competition-number"><span class="fa-stack"><i class="fa fa-stack-2x fa-circle"></i>'
        '<small class="fa-stack-1x fa-inverse">7</small></span></div>'
        "</div></div></div></div>"
    )


def section(title, people, levels=""):
    # As on the live site: the title is plain text; <strong> only appears inside the level counts.
    return (
        '<div class="indications-for-status pad push-bottom"><div class="row"><div class="col-12">'
        f'<div class="pull-left push-right">{title}</div>{levels}</div></div></div>'
        f'<div class="row row-dense">{"".join(people)}</div>'
    )


def indications():
    names = ["Yksi", "Kaksi", "Kolme", "Neljä", "Viisi", "Kuusi", "Seitsemän", "Kahdeksan"]
    yes = [person(2000 + i, f"Pelaaja {n}", "Pelaaja", "indication-yes") for i, n in enumerate(names)]
    yes.append(person(1000001, "Testi Valmentaja", "Valmentaja", "indication-yes"))
    no = [person(2100 + i, f"Pelaaja Poissa{i}", "Pelaaja", "indication-no") for i in range(2)]
    unanswered = [person(2200 + i, f"Pelaaja Hiljaa{i}", "Pelaaja", "indication-none") for i in range(3)]
    levels = (
        '<div class="indications-by-level"><div class="push-left pull-left">'
        '<span class="level-color-indicator blank"></span><small>Pelaaja: <strong>8</strong></small></div>'
        '<div class="push-left pull-left"><small>Valmentaja: <strong>1</strong></small></div></div>'
    )
    return (
        '<div class="indication-list">'
        + section("Osallistuu (9)", yes, levels)
        + section("Jonossa", [])
        + section("Ei osallistu", no)
        + section("Ei vastausta", unanswered)
        + "</div>"
    )


LOGIN = """<!DOCTYPE html><html lang="fi"><head><title>myClub</title></head><body>
<a href="/flow/clubs">Seurat</a><a href="/flow/login">Etusivu</a>
<form action="/flow/user_session" accept-charset="UTF-8" method="post">
<input type="hidden" name="authenticity_token" value="tok123" autocomplete="off">
<input type="email" name="user_session[email]"><input type="password" name="user_session[password]">
<button name="button" type="submit">Kirjaudu sisään</button></form>
<a href="/flow/password_resets/new">Salasana unohtunut?</a></body></html>"""


def main():
    F.mkdir(parents=True, exist_ok=True)
    (F / "events_list.html").write_text(events_list(), encoding="utf-8")
    (F / "details.html").write_text(details(), encoding="utf-8")
    (F / "indications.html").write_text(indications(), encoding="utf-8")
    (F / "login.html").write_text(LOGIN, encoding="utf-8")
    print("fixtures written:", sorted(p.name for p in F.glob("*.html")))


if __name__ == "__main__":
    main()
