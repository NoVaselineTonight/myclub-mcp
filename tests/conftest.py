from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="run read-only tests against the real myClub (needs login)")
    parser.addoption(
        "--live-write",
        action="store_true",
        help="also run tests that mark the logged-in person in/out on the events named in MYCLUB_LIVE_EVENTS, "
        "restoring each afterwards",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "live: reads from the real myClub; needs --live")
    config.addinivalue_line("markers", "live_write: changes the user's own in/out on the real myClub; needs --live-write")


def pytest_collection_modifyitems(config, items):
    for item in items:
        if "live_write" in item.keywords and not config.getoption("--live-write"):
            item.add_marker(pytest.mark.skip(reason="changes real data: needs --live-write"))
        elif "live" in item.keywords and not (config.getoption("--live") or config.getoption("--live-write")):
            item.add_marker(pytest.mark.skip(reason="talks to the real myClub: needs --live"))


@pytest.fixture
def fixture_html():
    def load(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    return load
