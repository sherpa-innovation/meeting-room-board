"""Extra coverage for showing a booking's end time in the visitor's own time zone.

tests/test_app.py is the approved acceptance-test file and must not be edited, so the
additional case needed here (a booking confirmation must not silently show a bare UTC
clock time as if it were local, and must carry what the page's own script needs to show
it in the visitor's own local time once that script has run) lives in its own file.
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app import app


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def call(path: str, method: str = "GET", body: str = "") -> tuple[str, str]:
    """The app's answer to one request: status and body."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"] = status

    data = body.encode()
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(data)),
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "wsgi.input": io.BytesIO(data),
    }
    result = b"".join(app(environ, start_response)).decode()
    return said["status"], result


def book(room_name: str, name: str) -> tuple[str, str]:
    """Submit a booking for `room_name` under `name` via `POST /book`."""
    return call("/book", method="POST", body=urlencode({"room": room_name, "name": name}))


def test_booking_confirmation_marks_its_time_as_utc_and_carries_it_for_local_conversion() -> None:
    """A booking confirmation must say its clock time is UTC before any script runs, and must
    give the page's script the raw instant it needs to show the visitor's own local time
    instead (as the "next room free at" banner already does) rather than leaving a bare,
    unlabelled clock time that a reader five and a half hours away from UTC would misread.
    """
    status, body = book("Alder", "Sam")
    assert status == "200 OK"

    message = re.search(r'<p id="message"[^>]*>([^<]*)</p>', body)
    assert message is not None, "no booking confirmation message was rendered"
    message_text = message.group(1)

    # Without any script having run, a clock time shown in the confirmation must say it is UTC.
    assert re.search(r"\d{2}:\d{2} UTC", message_text), (
        f"booking message shows a time without saying it is UTC: {message_text!r}"
    )

    # The page's script needs the raw end instant to convert that time to the visitor's own
    # local time (mirroring how "next room free at" is already converted); without it, the
    # confirmation would stay stuck in UTC for the life of the page.
    attr_match = re.search(r'<p id="message" data-end-iso="([^"]+)">', body)
    assert attr_match is not None, "booking message has no machine-readable end time for the script to use"
    end_iso = attr_match.group(1).replace("&#x27;", "'")
    end = datetime.fromisoformat(end_iso)
    assert end.strftime("%H:%M") in message_text

    # The script that performs that conversion must only ever use textContent on this
    # element, never innerHTML/insertAdjacentHTML, so a booked name containing HTML stays inert.
    script = body[body.index("<script") :]
    assert "localizeMessage" in script
    assert re.search(r'getElementById\("message"\)[\s\S]{0,200}?\.textContent\s*=', script)
    assert "innerHTML" not in script
