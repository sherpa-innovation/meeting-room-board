"""Acceptance tests for showing each room's seating capacity on the board.

tests/test_app.py is the approved acceptance-test file and must not be edited, so coverage for
this requirement lives in its own sibling file, following this project's established pattern (see
tests/test_app_timezone.py, tests/test_app_booking_page.py).
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app import app

ROOMS = ("Alder", "Birch", "Cedar")
EXPECTED_CAPACITY = {"Alder": 4, "Birch": 6, "Cedar": 10}
MIDDLE_DOT = "·"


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

    data_bytes = body.encode()
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(data_bytes)),
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "wsgi.input": io.BytesIO(data_bytes),
    }
    result = b"".join(app(environ, start_response)).decode()
    return said["status"], said["headers"], result


def book(room_name: str, name: str) -> tuple[str, dict[str, str], str]:
    """Submit a booking for `room_name` under `name` via `POST /book`."""
    return call("/book", method="POST", body=urlencode({"room": room_name, "name": name}))


def api_status() -> dict:
    """The parsed body of `GET /api/status`."""
    return json.loads(call("/api/status")[2])


def find_room(status: dict, name: str) -> dict:
    """The entry for room `name` in a parsed `/api/status` response."""
    return next(r for r in status["rooms"] if r["name"] == name)


def board_body() -> str:
    """The home page's HTML body."""
    return call("/")[2]


def test_the_home_page_shows_each_rooms_name_followed_by_its_capacity() -> None:
    """Checks AC-1."""
    body = board_body()
    assert f"Alder {MIDDLE_DOT} seats 4" in body
    assert f"Birch {MIDDLE_DOT} seats 6" in body
    assert f"Cedar {MIDDLE_DOT} seats 10" in body


def test_capacity_text_is_exactly_name_dot_seats_number_with_no_other_wording() -> None:
    """Checks AC-4."""
    body = board_body()
    for name, capacity in EXPECTED_CAPACITY.items():
        exact = f"{name} {MIDDLE_DOT} seats {capacity}"
        assert exact in body
        # No stray punctuation variant (e.g. a plain hyphen, colon, or "seat"/"capacity" wording)
        # is substituted for the one agreed phrase.
        assert f"{name} - seats {capacity}" not in body
        assert f"{name}: seats {capacity}" not in body
        assert f"{name} seat {capacity}" not in body
        assert f"{name} capacity {capacity}" not in body


def test_a_free_rooms_capacity_is_shown_next_to_its_name() -> None:
    """Checks AC-2."""
    status = api_status()
    assert find_room(status, "Alder")["status"] == "Free"
    body = board_body()
    assert f"Alder {MIDDLE_DOT} seats 4" in body


def test_a_busy_rooms_capacity_is_still_shown_next_to_its_name() -> None:
    """Checks AC-2."""
    book("Alder", "Dana")
    status = api_status()
    assert find_room(status, "Alder")["status"] == "Busy"
    body = board_body()
    assert f"Alder {MIDDLE_DOT} seats 4" in body


def test_every_rooms_capacity_appears_in_both_a_free_and_a_busy_board_render() -> None:
    """Checks AC-2."""
    before = board_body()
    for name, capacity in EXPECTED_CAPACITY.items():
        assert f"{name} {MIDDLE_DOT} seats {capacity}" in before

    for name in ROOMS:
        book(name, "Dana")

    after = board_body()
    for name, capacity in EXPECTED_CAPACITY.items():
        assert f"{name} {MIDDLE_DOT} seats {capacity}" in after


def test_json_api_status_is_unchanged_by_the_capacity_display(tmp_path: Path) -> None:
    """Checks AC-3: the JSON API gains no capacity field while the HTML board does gain one."""
    status = api_status()
    assert [r["name"] for r in status["rooms"]] == list(ROOMS)
    for room in status["rooms"]:
        assert set(room.keys()) == {"name", "status", "booked_by", "minutes_remaining", "upcoming"}
        assert "capacity" not in room
        assert room["status"] == "Free"
        assert room["booked_by"] is None
        assert room["minutes_remaining"] is None
    assert status["any_room_free"] is True
    assert status["next_free_at"] is None
    # The JSON response carries no capacity, but the HTML board (this same unchanged state) does.
    assert f"Alder {MIDDLE_DOT} seats 4" in board_body()


def test_booking_a_free_room_still_succeeds_with_its_usual_message() -> None:
    """Checks AC-3: the booking message is unchanged, and the re-rendered board still gains
    capacity text, both on the very page returned by the booking POST."""
    status, _, body = book("Alder", "Dana")
    assert status == "200 OK"
    assert "Booked Alder for Dana until" in body
    assert "UTC" in body
    assert f"Alder {MIDDLE_DOT} seats 4" in body
    assert f"Birch {MIDDLE_DOT} seats 6" in body


def test_a_busy_room_still_refuses_a_second_booking_with_its_usual_message() -> None:
    """Checks AC-3: the refusal message is unchanged, and the board returned alongside it still
    gains the busy room's capacity text."""
    book("Birch", "Dana")
    status, _, body = book("Birch", "Sam")
    assert status == "200 OK"
    assert "Birch is taken by Dana for" in body
    assert "more minute(s)" in body
    assert find_room(api_status(), "Birch")["booked_by"] == "Dana"
    assert f"Birch {MIDDLE_DOT} seats 6" in body


def test_booking_an_unknown_room_is_still_refused_with_its_usual_message() -> None:
    """Checks AC-3: the refusal message is unchanged, and the board returned alongside it still
    gains every room's capacity text."""
    status, _, body = book("Garage", "Dana")
    assert status == "200 OK"
    assert "unknown room" in body.lower()
    for name, capacity in EXPECTED_CAPACITY.items():
        assert f"{name} {MIDDLE_DOT} seats {capacity}" in body


def test_a_blank_name_is_still_refused_with_its_usual_message() -> None:
    """Checks AC-3: the refusal message is unchanged, and the board returned alongside it still
    gains the room's capacity text."""
    status, _, body = book("Alder", "   ")
    assert status == "200 OK"
    assert "name required" in body.lower()
    assert find_room(api_status(), "Alder")["status"] == "Free"
    assert f"Alder {MIDDLE_DOT} seats 4" in body


def test_each_rooms_capacity_text_is_paired_with_its_own_name_not_anothers() -> None:
    """Checks AC-1 and AC-4."""
    body = board_body()
    for name, capacity in EXPECTED_CAPACITY.items():
        match = re.search(rf"{name}[^<]*?seats\s*(\d+)", body)
        assert match is not None, f"no capacity text found paired with {name}"
        assert int(match.group(1)) == capacity


def test_the_space_before_the_middle_dot_is_a_plain_breakable_space_not_nbsp() -> None:
    """Checks AC-5: the name and its capacity use ordinary breakable whitespace (no non-breaking
    space forcibly gluing them to one line), so a narrow layout is free to wrap the capacity onto
    its own line below the name."""
    body = board_body()
    # No non-breaking space (as a literal character or as the "&nbsp;" entity) appears anywhere
    # in the board, so nothing stops a narrow layout from wrapping the capacity text.
    assert " " not in body
    assert "&nbsp;" not in body
    for name, capacity in EXPECTED_CAPACITY.items():
        exact = f"{name} {MIDDLE_DOT} seats {capacity}"
        assert exact in body


def test_each_rooms_name_and_capacity_sit_in_the_same_board_section() -> None:
    """Checks AC-5: the name and its capacity remain visibly paired for that room (grouped
    together in markup), even though AC-5 allows them to wrap onto separate lines visually."""
    body = board_body()
    sections = re.findall(r"<section>.*?</section>", body, re.DOTALL)
    assert len(sections) == len(ROOMS)
    for name, capacity in EXPECTED_CAPACITY.items():
        owning = [s for s in sections if f"{name} {MIDDLE_DOT} seats {capacity}" in s]
        assert len(owning) == 1
