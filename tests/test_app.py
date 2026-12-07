from __future__ import annotations

import html
import importlib
import io
import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app import app

ROOMS = ("Alder", "Birch", "Cedar")


def call(path: str, method: str = "GET", body: str = "") -> tuple[str, dict[str, str], str]:
    """The app's answer to one request: status, headers, body."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"], said["headers"] = status, dict(headers)

    data = body.encode()
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(data)),
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "wsgi.input": io.BytesIO(data),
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


def bookings_file(tmp_path: Path) -> Path:
    """Where the app stores its bookings, under the test's `DATA_DIR`."""
    return tmp_path / "bookings.json"


def read_bookings(tmp_path: Path) -> dict:
    """The current contents of `bookings.json`, parsed."""
    return json.loads(bookings_file(tmp_path).read_text())


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_the_home_page_answers() -> None:
    status, headers, body = call("/")
    assert status == "200 OK" and headers["Content-Type"].startswith("text/html") and "<h1>Meeting rooms</h1>" in body


def test_health_answers_ok() -> None:
    assert call("/health")[0] == "200 OK"


def test_an_unknown_path_is_not_found() -> None:
    assert call("/nope")[0] == "404 Not Found"


def test_the_board_shows_each_room_as_free_or_busy_with_name_and_minutes() -> None:
    """Checks AC-1."""
    status, headers, body = call("/")
    assert status == "200 OK" and headers["Content-Type"].startswith("text/html")
    for name in ROOMS:
        assert name in body

    free_state = api_status()
    assert [r["name"] for r in free_state["rooms"]] == list(ROOMS)
    assert all(
        r["status"] == "Free" and r["booked_by"] is None and r["minutes_remaining"] is None
        for r in free_state["rooms"]
    )

    book("Alder", "Dana")
    busy_state = api_status()
    alder = find_room(busy_state, "Alder")
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"
    assert alder["minutes_remaining"] in (29, 30)
    _, _, body = call("/")
    assert "Alder" in body and "Dana" in body


def test_booking_a_free_room_makes_it_busy_for_exactly_30_minutes(tmp_path: Path) -> None:
    """Checks AC-2."""
    status, _, _ = book("Alder", "Dana")
    assert status == "200 OK"

    stored = read_bookings(tmp_path)["Alder"]
    assert stored["name"] == "Dana"
    start = datetime.fromisoformat(stored["start"])
    end = datetime.fromisoformat(stored["end"])
    assert end - start == timedelta(minutes=30)

    alder = find_room(api_status(), "Alder")
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"
    assert alder["minutes_remaining"] in (29, 30)


def test_a_busy_room_refuses_a_second_booking_and_names_the_holder(tmp_path: Path) -> None:
    """Checks AC-3."""
    book("Birch", "Dana")
    before = read_bookings(tmp_path)["Birch"]

    status, _, body = book("Birch", "Sam")

    assert status == "200 OK"
    assert "Dana" in body
    assert any(str(n) in body for n in (29, 30))
    assert read_bookings(tmp_path)["Birch"] == before

    birch = find_room(api_status(), "Birch")
    assert birch["status"] == "Busy" and birch["booked_by"] == "Dana"


def test_concurrent_bookings_for_the_same_room_only_the_first_wins(tmp_path: Path) -> None:
    """Checks AC-4."""
    barrier = threading.Barrier(2)
    responses: dict[str, tuple[str, dict[str, str], str]] = {}

    def attempt(name: str) -> None:
        barrier.wait()
        responses[name] = book("Cedar", name)

    threads = [threading.Thread(target=attempt, args=(name,)) for name in ("Dana", "Sam")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert responses["Dana"][0] == "200 OK" and responses["Sam"][0] == "200 OK"

    stored = read_bookings(tmp_path)["Cedar"]
    winner = stored["name"]
    assert winner in ("Dana", "Sam")
    loser = "Sam" if winner == "Dana" else "Dana"
    assert winner in responses[loser][2]


def test_a_blank_or_whitespace_only_name_is_refused() -> None:
    """Checks AC-5."""
    for bad_name in ("", "   "):
        status, _, body = book("Alder", bad_name)
        assert status == "200 OK"
        assert "name required" in body.lower()
        assert find_room(api_status(), "Alder")["status"] == "Free"


def test_a_name_over_40_characters_is_refused_but_exactly_40_is_accepted() -> None:
    """Checks AC-6."""
    status, _, body = book("Alder", "a" * 41)
    assert status == "200 OK"
    assert "name too long" in body.lower()
    assert find_room(api_status(), "Alder")["status"] == "Free"

    book("Birch", "a" * 40)
    assert find_room(api_status(), "Birch")["status"] == "Busy"


def test_a_busy_room_becomes_free_once_its_30_minutes_have_passed(tmp_path: Path) -> None:
    """Checks AC-7."""
    book("Cedar", "Sam")
    bookings = read_bookings(tmp_path)
    past = datetime.fromisoformat(bookings["Cedar"]["end"]) - timedelta(minutes=60)
    bookings["Cedar"]["end"] = past.isoformat()
    bookings_file(tmp_path).write_text(json.dumps(bookings))

    cedar = find_room(api_status(), "Cedar")
    assert cedar["status"] == "Free" and cedar["booked_by"] is None and cedar["minutes_remaining"] is None


def test_a_room_whose_end_is_exactly_now_is_already_free(tmp_path: Path) -> None:
    """Checks AC-7."""
    book("Cedar", "Sam")
    bookings = read_bookings(tmp_path)
    bookings["Cedar"]["end"] = bookings["Cedar"]["start"]
    bookings_file(tmp_path).write_text(json.dumps(bookings))

    cedar = find_room(api_status(), "Cedar")
    assert cedar["status"] == "Free"


def test_no_login_or_account_is_ever_required() -> None:
    """Checks AC-8."""
    status, headers, _ = call("/")
    assert status == "200 OK" and "Location" not in headers
    for path in ("/login", "/signin", "/sign-in", "/account", "/signup"):
        assert call(path)[0] == "404 Not Found"

    status, headers, _ = book("Alder", "Dana")
    assert status == "200 OK" and "Location" not in headers


def test_one_name_can_hold_more_than_one_room_at_once() -> None:
    """Checks AC-9."""
    book("Alder", "Dana")
    book("Birch", "Dana")

    status = api_status()
    assert find_room(status, "Alder")["booked_by"] == "Dana"
    assert find_room(status, "Birch")["booked_by"] == "Dana"


def test_bookings_survive_an_application_or_server_restart(tmp_path: Path) -> None:
    """Checks AC-10."""
    storage = importlib.import_module("storage")
    app_module = importlib.import_module("app")

    book("Alder", "Dana")
    before = read_bookings(tmp_path)["Alder"]

    importlib.reload(storage)
    importlib.reload(app_module)

    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"], said["headers"] = status, dict(headers)

    environ = {"REQUEST_METHOD": "GET", "PATH_INFO": "/api/status"}
    body = b"".join(app_module.app(environ, start_response)).decode()

    after = json.loads(body)
    alder = find_room(after, "Alder")
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"
    assert read_bookings(tmp_path)["Alder"] == before


def test_the_page_polls_api_status_at_least_every_30_seconds() -> None:
    """Checks AC-11."""
    _, _, body = call("/")
    for name in ROOMS:
        assert f'id="room-{name}-status"' in body
        assert f'id="room-{name}-form"' in body

    assert "<script" in body
    script = body[body.index("<script"):]
    assert "/api/status" in script
    match = re.search(r"set(?:Interval|Timeout)\([^,]+,\s*(\d+)\)", script)
    assert match is not None
    assert 0 < int(match.group(1)) <= 30000


def test_api_status_reflects_a_booking_made_after_the_page_loaded() -> None:
    """Checks AC-11."""
    status, headers, body = call("/api/status")
    assert status == "200 OK" and headers["Content-Type"].startswith("application/json")
    before = json.loads(body)
    assert find_room(before, "Alder")["status"] == "Free"

    book("Alder", "Dana")

    after = api_status()
    alder = find_room(after, "Alder")
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"


def test_all_rooms_busy_states_plainly_that_none_is_free(tmp_path: Path) -> None:
    """Checks AC-12."""
    for name in ROOMS:
        book(name, "Dana")
    bookings = read_bookings(tmp_path)

    for name, minus in {"Alder": 25, "Birch": 15, "Cedar": 5}.items():
        end = datetime.fromisoformat(bookings[name]["end"]) - timedelta(minutes=minus)
        bookings[name]["end"] = end.isoformat()
    bookings_file(tmp_path).write_text(json.dumps(bookings))

    status = api_status()
    assert status["any_room_free"] is False
    expected_next_free = datetime.fromisoformat(bookings["Alder"]["end"])
    returned_next_free = datetime.fromisoformat(status["next_free_at"])
    assert abs((returned_next_free - expected_next_free).total_seconds()) < 1

    _, _, body = call("/")
    assert re.search(r"no\b.{0,30}\bfree\b", body, re.IGNORECASE)
    assert expected_next_free.strftime("%H:%M") in body


def test_booker_name_disappears_once_the_booking_ends(tmp_path: Path) -> None:
    """Checks AC-13."""
    book("Alder", "Dana")
    assert "Dana" in call("/")[2]

    bookings = read_bookings(tmp_path)
    past = datetime.fromisoformat(bookings["Alder"]["end"]) - timedelta(minutes=60)
    bookings["Alder"]["end"] = past.isoformat()
    bookings_file(tmp_path).write_text(json.dumps(bookings))

    _, _, body = call("/")
    assert "Dana" not in body
    assert read_bookings(tmp_path).get("Alder") is None


def test_a_missing_bookings_file_is_treated_as_all_rooms_free(tmp_path: Path) -> None:
    """Checks the missing-file fallback HLD.md requires ("Missing or unreadable file at start")."""
    assert not bookings_file(tmp_path).exists()

    status, _, body = call("/")
    assert status == "200 OK"
    for name in ROOMS:
        assert name in body

    final = api_status()
    assert all(
        r["status"] == "Free" and r["booked_by"] is None and r["minutes_remaining"] is None
        for r in final["rooms"]
    )


def test_an_unreadable_bookings_file_falls_back_to_all_rooms_free(tmp_path: Path) -> None:
    """Checks the corrupt-file fallback HLD.md requires ("Missing or unreadable file at start")."""
    bookings_file(tmp_path).write_text("not valid json {{{")

    status, _, body = call("/")
    assert status == "200 OK"
    for name in ROOMS:
        assert name in body

    final = api_status()
    assert all(
        r["status"] == "Free" and r["booked_by"] is None and r["minutes_remaining"] is None
        for r in final["rooms"]
    )

    status, _, _ = book("Alder", "Dana")
    assert status == "200 OK"
    assert find_room(api_status(), "Alder")["status"] == "Busy"
    assert read_bookings(tmp_path)["Alder"]["name"] == "Dana"


def test_a_name_with_html_is_shown_as_plain_text_not_executed() -> None:
    """Checks AC-14."""
    malicious = "<script>alert(1)</script>"
    book("Alder", malicious)

    _, _, body = call("/")
    assert malicious not in body
    assert html.escape(malicious) in body


def test_booking_an_unknown_or_missing_room_is_refused() -> None:
    """Checks AC-15."""
    status, _, body = book("Garage", "Dana")
    assert status == "200 OK"
    assert "unknown room" in body.lower()

    status, _, body = book("", "Dana")
    assert status == "200 OK"
    assert "unknown room" in body.lower()

    status, _, body = call("/book", method="POST", body=urlencode({"name": "Dana"}))
    assert status == "200 OK"
    assert "unknown room" in body.lower()

    final = api_status()
    assert all(r["status"] == "Free" for r in final["rooms"])
