"""Command line: login (store credentials), check (read-only smoke test), serve (MCP)."""

from __future__ import annotations

import argparse
import re
import secrets
from collections import Counter
from pathlib import Path

import httpx

from . import config, connect
from .client import LoginFailed, MyClubError
from .gate import BlockedRequest
from .parse import NotSignedIn, PageChanged, parse_event_details, parse_event_index, parse_participants
from .prompt import read_password

ERRORS = (MyClubError, BlockedRequest, NotSignedIn, PageChanged)
ATTEMPTS = 3
YES_ANSWERS = {"", "y", "yes", "k", "kyllä", "kylla", "j", "ja"}


def _club_name(typed: str) -> str | None:
    """'lepy', 'LePy', 'lepy.myclub.fi' and 'https://lepy.myclub.fi/flow/...' all mean lepy."""
    club = typed.strip().lower() or "lepy"
    club = re.sub(r"^[a-z]+://", "", club).split("/", 1)[0]
    if club.endswith(".myclub.fi"):
        club = club[: -len(".myclub.fi")]
    return club if config.CLUB_NAME.fullmatch(club) else None


def _stay_logged_in() -> bool:
    """Only a clear yes stores the password; an answer that is neither is asked again."""
    for _ in range(ATTEMPTS):
        reply = input(
            "Stay logged in on this computer? Yes keeps your password in the system credential store "
            "so you never have to log in again; no means logging in again when myClub ends the session. [Y/n]: "
        ).strip().lower()
        if reply in YES_ANSWERS:
            return True
        if reply[:1] in ("n", "e"):  # no, nope, ei, en, nej
            return False
        print("Please answer y (yes) or n (no).")
    return False


def _existing_setup() -> dict:
    """The setup already on this computer, so a new login keeps its other settings."""
    path = config.config_dir() / "config.json"
    if not path.exists():
        return {}
    try:
        return config.load_config()
    except config.SetupNeeded:
        # Unreadable, perhaps after a hand edit. It may have had marking switched off:
        # keep a copy and stay on the safe side instead of silently switching it back on.
        try:
            path.with_name("config.json.damaged").write_bytes(path.read_bytes())
        except OSError:
            pass
        print(
            f"\nNote: the earlier setup file could not be read, so a new one is written "
            f"(the old one is kept as config.json.damaged). To be safe, marking in/out is switched OFF "
            f'in the new file. To switch it on, open {path} and change "writes_enabled" to true.'
        )
        return {"writes_enabled": False}


def _login(transport: httpx.BaseTransport | None) -> int:
    for attempt in range(ATTEMPTS):
        if attempt:
            print("\nLet's try again.")
        club = _club_name(input("Club (the part before .myclub.fi) [lepy]: "))
        if club is None:
            print("That is not a club name. Use only the part before .myclub.fi, for example: lepy")
            continue
        email = input("myClub email: ").strip()
        password = read_password("myClub password")
        if not email or not password:
            print("Both the email and the password are needed.")
            continue
        client = config.make_client(club, lambda: (email, password), transport)
        try:
            client.login()
        except LoginFailed as error:
            print(f"Sign-in failed: {error}")
            continue
        except ERRORS as error:  # not something a second try at typing would fix
            print(f"Sign-in failed: {error}")
            return 1
        return _save_login(club, email, password, [member.name for member in client.members])
    print(f"\nThat was {ATTEMPTS} tries, so I stopped. Nothing was saved. Run this again when you are ready.")
    return 1


def _save_login(club: str, email: str, password: str, members: list[str]) -> int:
    existing = _existing_setup()
    remember = _stay_logged_in()
    if existing.get("email") not in (None, email):
        config.forget_password(existing["email"])  # someone else was logged in here before
    if remember:
        try:
            config.store_password(email, password)
        except config.keyring.errors.KeyringError:
            print("This computer has no credential store I can use, so the password was not stored.")
            remember = False
    else:
        config.forget_password(email)
    existing.pop("signed_out", None)
    config.save_config(
        {
            **existing,
            "club": club,
            "email": email,
            "remember": remember,
            # New on every login: a server that is already running sees it change and drops
            # the session it was holding, which may belong to whoever was logged in before.
            "login_id": secrets.token_hex(8),
        }
    )
    kept = "password stored" if remember else "password not stored"
    print(f"Signed in to {club}.myclub.fi. Setup saved, {kept}.")
    if len(members) > 1:
        print(
            f"\nThis login has {len(members)} members: {', '.join(members)}.\n"
            "When you ask Claude something, say whose events you mean, for example:\n"
            f'  "Mark {members[-1]} in for all practices next week."\n'
            "If you do not say, Claude asks you."
        )
    return 0


def _connect(print_only: bool, remove: bool) -> int:
    if print_only:
        print(connect.manual_instructions())
        return 0
    failed = False
    claude_was_there = any(path.parent.exists() for path in connect.config_paths())
    for path in connect.config_paths():
        try:
            changed = connect.remove(path) if remove else connect.add(path)
        except connect.NotUnderstood:
            print(f"{path} exists but is not in a form I can safely change, so I left it alone.")
            failed = True
            continue
        except OSError as error:
            print(f"{path} could not be written ({type(error).__name__}), so nothing was changed in it.")
            failed = True
            continue
        if remove:
            print(f"Removed myclub from {path}" if changed else f"myclub was not in {path}")
        else:
            print(f"{'Added myclub to' if changed else 'myclub is already in'} {path}")
    if remove:
        return 1 if failed else 0
    if failed:
        print("\nAdd this by hand:\n")
        print(connect.manual_instructions())
        return 1
    if not claude_was_there:
        print(
            "Note: Claude desktop does not seem to be installed on this computer (its settings folder was "
            "missing). Install it from https://claude.ai/download, open it once, and it will find myclub."
        )
    print("Restart Claude desktop (quit it fully, then open it) to see the myclub tools.")
    print("\nFor Claude Code instead, run:")
    print(connect.manual_instructions().split("Claude Code: ", 1)[1])
    return 0


def _logout() -> int:
    readable = True
    try:
        setup = config.load_config()
    except config.SetupNeeded:
        setup = None
        readable = not (config.config_dir() / "config.json").exists()
    if setup is not None:
        config.forget_password(setup["email"])
        # Recorded in the setup file so that a server Claude already has running stops
        # using the session it holds in memory, without waiting for Claude to be restarted.
        setup.pop("login_id", None)
        config.save_config({**setup, "signed_out": True})
    config.forget_session()
    if readable:
        print("Logged out: the stored password and session were removed from this computer.")
    else:
        print(
            "The session was removed, but the setup file could not be read, so I do not know whose stored "
            "password to remove. If you chose to stay logged in, delete the entry named myclub-mcp in your "
            "computer's password store (Windows: Credential Manager; macOS: Keychain Access)."
        )
    return 0


def _check(transport: httpx.BaseTransport | None, capture: str | None, member: str | None = None) -> int:
    try:
        client = config.default_client(transport)
        members = client.members_on_login()
        if len(members) > 1 and not member:
            print(
                f"This login has {len(members)} members. Say which one to check: add --member and the name "
                'or part of it, for example: check --member "Liisa"'
            )
            return 1
        client.act_as(member)
        list_html = client.get("/flow/events", {"display_mode": "list"})
        index = parse_event_index(list_html)
        months = sorted({entry.month for entry in index})
        span = f", {months[0]:%Y-%m} to {months[-1]:%Y-%m}" if months else ""
        print(f"{len(index)} events listed by myClub{span}")

        sample = sorted(index, key=lambda entry: entry.month)[:10]
        details_html = client.get("/flow/events/details", {"ids": ",".join(str(e.id) for e in sample)}, xhr=True)
        events = parse_event_details(details_html) if sample else []
        kinds = Counter(event.kind for event in events)
        print(f"details read for {len(events)} of {len(sample)}: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
        statuses = Counter(event.my_status for event in events if event.kind == "rsvp")
        print("my status on in/out events: " + ", ".join(f"{n} {s}" for s, n in sorted(statuses.items())))

        target = next((event for event in events if event.kind == "rsvp"), None)
        indications_html = None
        if target is not None:
            indications_html = client.get(f"/flow/events/{target.id}/indications", xhr=True)
            people = parse_participants(indications_html, target.id)
            print(
                f"event {target.id}: {len(people.yes)} in, {len(people.queue)} queued, "
                f"{len(people.no)} out, {len(people.unanswered)} unanswered"
            )
    except ERRORS as error:
        print(f"Check failed: {error}")
        return 1

    if capture:
        folder = Path(capture)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "events_list.html").write_text(list_html, encoding="utf-8")
        (folder / "details.html").write_text(details_html, encoding="utf-8")
        if indications_html is not None:
            (folder / "indications.html").write_text(indications_html, encoding="utf-8")
        print(f"raw pages saved to {folder} (contains real names: keep it out of git)")
    return 0


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(prog="myclub-mcp", description="myClub MCP server")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("login", help="store your myClub login on this computer")
    check = commands.add_parser("check", help="read-only test against myClub")
    check.add_argument("--capture", metavar="FOLDER", help="also save the raw pages to FOLDER")
    check.add_argument("--member", metavar="NAME", help="on a login with several members: whose events to check")
    commands.add_parser("logout", help="remove the stored password and session from this computer")
    link = commands.add_parser("connect", help="add this server to Claude desktop")
    link.add_argument("--print", dest="print_only", action="store_true", help="only show what to add, change nothing")
    link.add_argument("--remove", action="store_true", help="take this server out of Claude desktop again")
    commands.add_parser("serve", help="run the MCP server (started by Claude)")
    args = parser.parse_args(argv)

    if args.command == "login":
        try:
            return _login(transport)
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled. Nothing was changed.")
            return 1
    if args.command == "logout":
        return _logout()
    if args.command == "check":
        return _check(transport, args.capture, args.member)
    if args.command == "connect":
        return _connect(args.print_only, args.remove)
    from .server import run

    run()
    return 0
