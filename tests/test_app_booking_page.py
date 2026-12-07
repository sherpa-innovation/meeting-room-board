"""Acceptance tests for the new `GET /book` slot-picker page.

tests/test_app.py is the approved acceptance-test file and must not be edited, so coverage for
this requirement's new route lives in its own sibling file, following this project's established
pattern (see tests/test_app_timezone.py, tests/test_app_parse_form.py, tests/test_app_refresh.py).
"""

from __future__ import annotations

import html
import io
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

import pytest

import rooms
import storage
from app import app


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the app's storage at a fresh, per-test temporary directory."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def call(path: str, method: str = "GET", body: str = "") -> tuple[str, dict[str, str], str]:
    """The app's answer to one request: status, headers and body."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"], said["headers"] = status, dict(headers)

    if "?" in path:
        path_info, query_string = path.split("?", 1)
    else:
        path_info, query_string = path, ""

    data_bytes = body.encode()
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path_info,
        "QUERY_STRING": query_string,
        "CONTENT_LENGTH": str(len(data_bytes)),
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "wsgi.input": io.BytesIO(data_bytes),
    }
    result = b"".join(app(environ, start_response)).decode()
    return said["status"], said["headers"], result


def get_book(room: str | None = None, name: str | None = None) -> tuple[str, dict[str, str], str]:
    """`GET /book` with the given query parameters; a `None` parameter is omitted entirely."""
    params = {}
    if room is not None:
        params["room"] = room
    if name is not None:
        params["name"] = name
    query = urlencode(params)
    path = f"/book?{query}" if query else "/book"
    return call(path)


def test_get_book_with_a_missing_room_is_rejected_with_400() -> None:
    """Checks AC-18 (EC-11)."""
    status, _, body = call("/book")

    assert status == "400 Bad Request"
    assert "<form" not in body.lower()


def test_get_book_with_an_empty_room_is_rejected_with_400() -> None:
    """Checks AC-18 (EC-11)."""
    status, _, body = get_book(room="")

    assert status == "400 Bad Request"
    assert "<form" not in body.lower()


def test_get_book_with_a_valid_room_and_no_name_disables_only_for_fullness() -> None:
    """Checks AC-18 (EC-12)."""
    now = datetime.now(UTC)
    start, end = rooms.available_slots(now)[0]
    storage.save({"Alder": {"name": "Pat", "start": start.isoformat(), "end": end.isoformat()}})

    status, _, body = get_book(room="Alder")

    assert status == "200 OK"
    assert "(full)" in body
    assert "limit reached" not in body.lower()


def test_get_book_lists_every_available_slot_and_only_those() -> None:
    """Checks AC-1."""
    now = datetime.now(UTC)
    expected_starts = {start for start, _ in rooms.available_slots(now)}

    status, _, body = get_book(room="Alder", name="Dana")

    assert status == "200 OK"
    rendered_values = re.findall(r'<option value="([^"]+)"', body)
    rendered_starts = {datetime.fromisoformat(html.unescape(v)).astimezone(UTC) for v in rendered_values}
    assert rendered_starts == expected_starts


def test_get_book_shows_an_overlapping_slot_disabled_full_and_other_slots_enabled() -> None:
    """Checks AC-2 and AC-6."""
    now = datetime.now(UTC)
    slots = rooms.available_slots(now)
    booked_start, booked_end = slots[0]
    free_start, _ = slots[1]
    storage.save({"Birch": {"name": "Pat", "start": booked_start.isoformat(), "end": booked_end.isoformat()}})

    status, _, body = get_book(room="Birch", name="Sam")

    assert status == "200 OK"
    booked_value = html.escape(booked_start.isoformat())
    free_value = html.escape(free_start.isoformat())
    booked_option = re.search(rf'<option value="{re.escape(booked_value)}"([^>]*)>([^<]*)</option>', body)
    free_option = re.search(rf'<option value="{re.escape(free_value)}"([^>]*)>([^<]*)</option>', body)

    assert booked_option is not None and "disabled" in booked_option.group(1)
    assert "(full)" in booked_option.group(2)
    assert free_option is not None and "disabled" not in free_option.group(1)


def test_get_book_disables_every_slot_as_limit_reached_for_a_name_at_the_cap() -> None:
    """Checks AC-2 and AC-5."""
    now = datetime.now(UTC)
    slots = rooms.available_slots(now)[:3]
    storage.save_reservations(
        {"Alder": [{"name": "Dana", "start": s.isoformat(), "end": e.isoformat()} for s, e in slots]}
    )

    status, _, body = get_book(room="Cedar", name="Dana")

    assert status == "200 OK"
    assert "limit reached" in body.lower()
    options = re.findall(r"<option[^>]*>", body)
    assert options and all("disabled" in o for o in options)


def test_get_book_escapes_a_malicious_name_in_the_rendered_form() -> None:
    """Checks CLAUDE.md's "escape everything put into HTML" rule."""
    malicious = "<script>alert(1)</script>"

    status, _, body = get_book(room="Alder", name=malicious)

    assert status == "200 OK"
    assert malicious not in body
    assert html.escape(malicious) in body


def test_the_booking_page_requires_no_login() -> None:
    """Checks AC-12 and AC-13."""
    status, headers, _ = get_book(room="Alder", name="Dana")

    assert status == "200 OK" and "Location" not in headers


def test_the_slot_dropdown_is_plain_html_with_no_timezone_conversion_script() -> None:
    """Checks AC-14."""
    status, _, body = get_book(room="Alder", name="Dana")

    assert status == "200 OK"
    assert "<select" in body and "<option" in body
    assert "Intl.DateTimeFormat" not in body
    assert "geolocation" not in body.lower()


def test_get_book_with_an_unknown_room_does_not_crash() -> None:
    """Checks NT-1 (DESIGN_REVIEW.md): AC-18 only requires 400 for a missing/empty `room`; a
    syntactically present but unknown room like "Garage" is explicitly left open by the approved
    LLD, which does not add its own `validate_room` check to this route (LLD.md § Open
    questions, NT-1, still awaiting the approver's decision). This records the one invariant
    that holds either way: whatever status is chosen, the app never shows a stack trace for it.
    """
    status, _, body = get_book(room="Garage", name="Dana")

    assert status in ("200 OK", "400 Bad Request")
    assert "Traceback" not in body
