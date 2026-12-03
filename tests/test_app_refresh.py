"""Extra coverage for app.py's client-side refresh script.

tests/test_app.py is the approved acceptance-test file and must not be edited, so the one
additional case needed here (the page calling its own refresh once immediately, not only on
the 30-second timer, so a visitor sees the board in their own local time from the start) lives
in its own file.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

from app import app


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_the_page_calls_refresh_immediately_not_only_on_the_timer() -> None:
    """A visitor's first render must not wait 30 seconds to show their own local time."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"] = status

    environ = {"REQUEST_METHOD": "GET", "PATH_INFO": "/", "wsgi.input": io.BytesIO(b"")}
    body = b"".join(app(environ, start_response)).decode()

    script = body[body.index("<script"):]
    assert re.search(r"refreshBoard\(\s*\)\s*;\s*set(?:Interval|Timeout)\(", script) is not None
