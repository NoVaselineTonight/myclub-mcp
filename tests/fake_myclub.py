"""A tiny stand-in for myClub, used through httpx.MockTransport.

It records every request it receives so tests can assert on what was
actually sent, not on what the client believes it sent.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs

import httpx

import make_fixtures

FIXTURES = Path(__file__).parent / "fixtures"
PASSWORD = "pw-secret-123"
EMAIL = "coach@example.test"
SESSION_COOKIE = "_myclub_session=fixture-session"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeMyClub:
    def __init__(self, *, club: str = "lepy", signed_out_status: int = 302, never_signs_in: bool = False):
        self.club_host = f"{club}.myclub.fi"
        self.signed_out_status = signed_out_status
        self.never_signs_in = never_signs_in
        self.requests: list[tuple[str, str, str]] = []
        self.headers: list[httpx.Headers] = []
        self.posts: list[dict[str, list[str]]] = []
        self.pages: dict[str, str] = {
            "/flow/events/10857073/indications": fixture("indications.html"),
        }
        self.blocks: dict[int, str] = make_fixtures.event_blocks()
        self.detail_requests: list[list[int]] = []
        self.answers: dict[int, str | None] = {}
        self.edits: list[tuple[int, str]] = []
        self.ignore_edit_ids: set[int] = set()  # myClub replies, but nothing changes
        self.lose_reply_ids: set[int] = set()  # myClub applies the change, the reply never arrives
        self.unreachable_edit_ids: set[int] = set()  # the request never arrives
        self.break_details_after_edit = False  # reading back fails once something was changed
        self.absence_posts: list[tuple[int, dict]] = []  # submitted "out" forms
        self.absence_indication_id = "3"
        self.reject_absence_posts = False
        self.form_for_yes_ids: set[int] = set()  # events where even "in" is answered with a form
        self.set_index(make_fixtures.index_entries())
        self.overrides: dict[tuple[str, str], httpx.Response] = {}

    def set_index(self, entries: list[dict]) -> None:
        page = make_fixtures.list_page(entries)
        self.pages["/flow/"] = page
        self.pages["/flow/events"] = page

    def add_practices(self, count: int, *, first_id: int = 20000000, group: str = "Ryhmä", month: str = "2026-12-01"):
        """Add `count` plain in/out practices on 1.12.2026, one minute apart, to index and details."""
        entries = []
        for i in range(count):
            eid = first_id + i
            self.blocks[eid] = make_fixtures.event(
                eid, 1796133600 + i * 60, "ti 1.12.", "16:00", f"Treeni {i}", group, "Sali",
                make_fixtures.amount(1), make_fixtures.rsvp(eid),
            )
            entries.append({"id": eid, "name": f"Treeni {i}", "group": group, "venue": "Sali",
                            "month": month, "event_category": "Harjoitus"})
        return entries

    def _edit(self, eid: int, request: httpx.Request) -> httpx.Response:
        """The in/out request. On the live site this GET is itself the change (seen 2026-11-27):
        an XHR asking for JavaScript, answered with a script that swaps the event row."""
        indication = request.url.params.get("indication", "")
        if eid in self.unreachable_edit_ids:
            raise httpx.ConnectError("unreachable", request=request)
        self.edits.append((eid, indication))
        script = {"content-type": "text/javascript; charset=utf-8"}
        asks_for_script = (
            "text/javascript" in request.headers.get("accept", "")
            and request.headers.get("x-requested-with") == "XMLHttpRequest"
        )
        if not asks_for_script:
            return httpx.Response(406)
        block = self.blocks.get(eid)
        old = self.answers.get(eid)
        known = block is not None and make_fixtures.rsvp(eid, old) in block
        if not known or eid in self.ignore_edit_ids or indication not in ("yes", "no", "no_response"):
            return httpx.Response(200, text="$('#event-modal').modal('show');", headers=script)

        if indication == "no" or eid in self.form_for_yes_ids:
            html = (
                f'<form class="simple_form magic-form" action="/flow/events/{eid}" data-remote="true" method="post">'
                '<input type="hidden" name="_method" value="patch" />'
                f'<input value="{self.absence_indication_id}" type="hidden" name="participation[indication_id]" />'
                '<textarea name="participation[comment]"></textarea></form>'
            )
            # The live reply is a script with the form as an escaped string.
            escaped = html.replace('"', '\\"').replace("/", "\\/")
            text = (
                "var $eventModal = $('#event-modal'); "
                f"$eventModal.find('.modal-content').html('{escaped}').buttonSelect(); $eventModal.modal('show');"
            )
            return httpx.Response(200, text=text, headers=script)
        return self._apply(eid, {"yes": "in", "no_response": None}[indication], request)

    def _absence_post(self, eid: int, request: httpx.Request) -> httpx.Response:
        """Submitting the "out" form: this is the request that marks the member out."""
        form = {key: values[0] for key, values in parse_qs(request.content.decode(), keep_blank_values=True).items()}
        self.absence_posts.append((eid, form))
        ok = (
            request.headers.get("x-csrf-token") == "csrf-fixture"
            and request.headers.get("x-requested-with") == "XMLHttpRequest"
            and form.get("_method") == "patch"
            and form.get("participation[indication_id]") == "3"
            and eid in self.blocks
            and not self.reject_absence_posts
        )
        if not ok:
            return httpx.Response(422, text="rejected")
        if eid in self.ignore_edit_ids:
            return httpx.Response(200, text="$('#event-modal').modal('hide');",
                                  headers={"content-type": "text/javascript; charset=utf-8"})
        return self._apply(eid, "out", request)

    def _apply(self, eid: int, new, request: httpx.Request) -> httpx.Response:
        script = {"content-type": "text/javascript; charset=utf-8"}
        block = self.blocks[eid]
        old = self.answers.get(eid)
        block = block.replace(make_fixtures.rsvp(eid, old), make_fixtures.rsvp(eid, new))
        delta = (new == "in") - (old == "in")
        block = re.sub(
            r'(<span class="indication-amount in">)(\d+)(</span>)',
            lambda m: f"{m.group(1)}{int(m.group(2)) + delta}{m.group(3)}",
            block,
        )
        self.blocks[eid] = block
        self.answers[eid] = new
        if eid in self.lose_reply_ids:
            raise httpx.ReadTimeout("reply lost", request=request)
        text = (
            f"var $event = $('#events [data-event-id={eid}]'); $('#event-modal').modal('hide'); "
            "$event.replaceWith('...'); $.taikala.flash('Kiitos ilmoittautumisesta tapahtumaan.', 'success');"
        )
        return httpx.Response(200, text=text, headers=script)

    def count(self, method: str, path: str | None = None) -> int:
        return sum(1 for m, _, p in self.requests if m == method and (path is None or p == path))

    def _html(self, text: str, status: int = 200, **headers: str) -> httpx.Response:
        return httpx.Response(status, text=text, headers={"content-type": "text/html; charset=utf-8", **headers})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.requests.append((request.method, host, path))
        self.headers.append(request.headers)
        signed_in = SESSION_COOKIE in request.headers.get("cookie", "") and not self.never_signs_in

        if (host, path) in self.overrides:
            return self.overrides[(host, path)]

        if host == self.club_host:
            # Observed on the real site: the landing page 404s unless a web page is asked for.
            if path == "/flow/" and "text/html" not in request.headers.get("accept", ""):
                return httpx.Response(404)
            if path in ("/flow/login", "/login") and request.method == "GET":
                if signed_in:
                    return httpx.Response(302, headers={"location": "/flow/"})
                return self._html(fixture("login.html"))
            if path == "/flow/user_session" and request.method == "POST":
                form = parse_qs(request.content.decode())
                self.posts.append(form)
                ok = form.get("user_session[password]") == [PASSWORD] and form.get("authenticity_token") == ["tok123"]
                if ok:
                    # Host-only session cookie, as on the real site.
                    return httpx.Response(302, headers={"location": "/flow/", "set-cookie": f"{SESSION_COOKIE}; Path=/"})
                return self._html(fixture("login.html"))
            if not signed_in:
                if self.signed_out_status == 302:
                    return httpx.Response(302, headers={"location": f"https://{self.club_host}/login"})
                if self.signed_out_status == 401:
                    return httpx.Response(401)
                return self._html(fixture("login.html"))
            edit = re.fullmatch(r"/flow/events/(\d+)/edit", path)
            if edit and request.method == "GET":
                return self._edit(int(edit.group(1)), request)
            submit = re.fullmatch(r"/flow/events/(\d+)", path)
            if submit and request.method == "POST":
                return self._absence_post(int(submit.group(1)), request)
            if path == "/flow/events/details" and self.break_details_after_edit and self.edits:
                return httpx.Response(500)
            if path == "/flow/events/details":
                ids = [int(i) for i in request.url.params.get("ids", "").split(",") if i]
                self.detail_requests.append(ids)
                return self._html("".join(self.blocks[i] for i in ids if i in self.blocks))
            if path in self.pages:
                return self._html(self.pages[path])
            return httpx.Response(404)

        return httpx.Response(599)
