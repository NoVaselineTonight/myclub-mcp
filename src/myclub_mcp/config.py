"""Per-user setup: which club, which email, and where the secrets live.

The password is only ever in the operating system's credential store
(Windows Credential Manager through keyring). The config file holds no secrets.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import httpx
import keyring
import keyring.errors

from .client import MyClubClient, MyClubError

SERVICE = "myclub-mcp"
CLUB_NAME = re.compile(r"[a-z0-9-]+")


class SetupNeeded(MyClubError):
    """The user has to run the login command (again) before anything can be read."""


def login_command() -> str:
    """The login command as it works on this computer, where python is usually not on PATH."""
    return f'"{sys.executable}" -m myclub_mcp login'


def how_to_log_in() -> str:
    """What a person who has never used a terminal should do to log in on this computer."""
    # The Windows installer leaves login.cmd next to the venv this program runs from.
    shortcut = Path(sys.executable).parent.parent.parent / "login.cmd"
    if os.name == "nt" and shortcut.exists():
        return f"Double-click login.cmd in the folder {shortcut.parent} (paste that into File Explorer's address bar)"
    where = "Command Prompt (not PowerShell)" if os.name == "nt" else "Terminal"
    return f"Open {where} and run: {login_command()}"


def _run_login(problem: str) -> SetupNeeded:
    return SetupNeeded(f"{problem}. {how_to_log_in()}")


def config_dir() -> Path:
    override = os.environ.get("MYCLUB_MCP_HOME")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "myclub-mcp"


def load_config() -> dict:
    path = config_dir() / "config.json"
    if not path.exists():
        raise _run_login("myclub-mcp is not set up on this computer yet")
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError):
        config = None
    usable = (
        isinstance(config, dict)
        and isinstance(config.get("club"), str)
        and CLUB_NAME.fullmatch(config["club"]) is not None
        and isinstance(config.get("email"), str)
        and config["email"] != ""
    )
    if not usable:
        raise _run_login(f"the setup file {path} is damaged or incomplete")
    return config


def save_config(config: dict) -> None:
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")


def store_password(email: str, password: str) -> None:
    keyring.set_password(SERVICE, email, password)


def forget_password(email: str) -> None:
    try:
        keyring.delete_password(SERVICE, email)
    except keyring.errors.KeyringError:  # nothing stored, or no credential store on this computer
        pass


def forget_session() -> None:
    (config_dir() / "cookies.json").unlink(missing_ok=True)


def make_client(club: str, get_credentials, transport: httpx.BaseTransport | None = None) -> MyClubClient:
    return MyClubClient(club, get_credentials, cookie_path=config_dir() / "cookies.json", transport=transport)


def login_stamp(config: dict) -> tuple:
    """Changes whenever someone logs in or out on this computer, so a server that is already
    running can tell that the session it holds belongs to an earlier login."""
    return config["club"], config["email"], config.get("login_id"), bool(config.get("signed_out"))


def default_client(transport: httpx.BaseTransport | None = None) -> MyClubClient:
    config = load_config()
    if config.get("signed_out"):
        raise _run_login("you have logged out of myClub on this computer")
    email = config["email"]

    def credentials() -> tuple[str, str]:
        try:
            password = keyring.get_password(SERVICE, email)
        except keyring.errors.KeyringError:
            raise _run_login(
                "your myClub session has ended and the stored password could not be read "
                "from this computer's credential store"
            ) from None
        if not password:
            raise _run_login("your myClub session has ended and no password is stored on this computer")
        return email, password

    return make_client(config["club"], credentials, transport)
