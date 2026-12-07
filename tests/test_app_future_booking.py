"""Acceptance tests for the windowed `POST /book` path and the board's upcoming-slots list.

tests/test_app.py is the approved acceptance-test file and must not be edited, so coverage for
this requirement's new, slotted booking path and its effect on the board lives in its own
sibling file, following this project's established pattern.
"""

from __future__ import annotations

import io
import itertools
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import pytest

import rooms
import storage
from app import app

ROOMS = ("Alder", "Birch", "Cedar")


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


def book_slot(room: str, name: str, slot: str) -> tuple[str, dict[str, str], str]:
    """Submit a windowed booking via `POST /book`, including the `slot` field."""
    return call("/book", method="POST", body=urlencode({"room": room, "name": name, "slot": slot}))


def api_status() -> dict:
    """The parsed body of `GET /api/status`."""
    return json.loads(call("/api/status")[2])


def find_room(status: dict, name: str) -> dict:
    """The entry for room `name` in a parsed `/api/status` response."""
    return next(r for r in status["rooms"] if r["name"] == name)


def a_future_slot(index: int = 0) -> tuple[datetime, datetime]:
    """The `index`-th slot available right now, for use as a valid booking target."""
    return rooms.available_slots(datetime.now(UTC))[index]


def adjacent_pair() -> tuple[datetime, datetime]:
    """Two of the next available slot starts that are exactly 30 minutes apart (same business day)."""
    starts = [start for start, _ in rooms.available_slots(datetime.now(UTC))]
    for first, second in itertools.pairwise(starts):
        if second - first == timedelta(minutes=30):
            return first, second
    raise AssertionError("no two consecutive 30-minute slots found in the horizon")


def test_post_book_with_a_valid_future_slot_succeeds_and_appears_in_the_boards_upcoming_list() -> None:
    """Checks AC-1 and AC-9."""
    start, _ = a_future_slot()

    status, _, _ = book_slot("Alder", "Dana", start.isoformat())

    assert status == "200 OK"
    alder = find_room(api_status(), "Alder")
    assert any(
        datetime.fromisoformat(e["start"]) == start and e["name"] == "Dana" for e in alder["upcoming"]
    )


def test_post_book_with_a_blank_slot_is_rejected_with_400_and_books_nothing() -> None:
    """Checks AC-3 and AC-4 (EC-2)."""
    status, _, body = book_slot("Alder", "Dana", "")

    assert status == "400 Bad Request"
    assert "Traceback" not in body
    assert find_room(api_status(), "Alder")["upcoming"] == []


def test_post_book_with_an_unparseable_slot_is_rejected_with_400() -> None:
    """Checks AC-3 and AC-4 (EC-3)."""
    status, _, _ = book_slot("Alder", "Dana", "not-a-date")

    assert status == "400 Bad Request"
    assert find_room(api_status(), "Alder")["upcoming"] == []


def test_post_book_with_a_slot_at_1800_ist_is_rejected_with_400() -> None:
    """Checks AC-3 and AC-16 (EC-5)."""
    today_ist = datetime.now(rooms.IST).date()
    slot_1800 = datetime(today_ist.year, today_ist.month, today_ist.day, 18, 0, tzinfo=rooms.IST)

    status, _, _ = book_slot("Alder", "Dana", slot_1800.isoformat())

    assert status == "400 Bad Request"
    assert find_room(api_status(), "Alder")["upcoming"] == []


def test_post_book_with_a_slot_at_or_after_the_48_hour_horizon_is_rejected_with_400() -> None:
    """Checks AC-3 and AC-1 (EC-7)."""
    future_day = (datetime.now(rooms.IST) + timedelta(days=10)).date()
    far_slot = datetime(future_day.year, future_day.month, future_day.day, 10, 0, tzinfo=rooms.IST)

    status, _, _ = book_slot("Alder", "Dana", far_slot.isoformat())

    assert status == "400 Bad Request"
    assert find_room(api_status(), "Alder")["upcoming"] == []


def test_post_book_with_an_overlapping_slot_is_rejected_full_while_another_slot_still_works() -> None:
    """Checks AC-3 and AC-6 (EC-8)."""
    start, _ = a_future_slot()
    book_slot("Birch", "Pat", start.isoformat())

    status, _, body = book_slot("Birch", "Dana", start.isoformat())

    assert status == "400 Bad Request"
    assert "birch" in body.lower()

    other_start, _ = a_future_slot(1)
    other_status, _, _ = book_slot("Birch", "Dana", other_start.isoformat())
    assert other_status == "200 OK"


def test_post_book_over_the_cap_is_rejected_with_400_mentioning_the_limit() -> None:
    """Checks AC-3 and AC-5 (EC-9)."""
    for i in range(3):
        start, _ = a_future_slot(i)
        book_slot("Alder", "Dana", start.isoformat())

    next_start, _ = a_future_slot(3)
    status, _, body = book_slot("Birch", "Dana", next_start.isoformat())

    assert status == "400 Bad Request"
    assert "limit" in body.lower()


def test_post_book_with_a_slot_both_full_and_over_cap_is_rejected_as_full() -> None:
    """Checks AC-15 (EC-10)."""
    start, _ = a_future_slot()
    book_slot("Alder", "Pat", start.isoformat())

    for i in range(1, 4):
        other_start, _ = a_future_slot(i)
        book_slot("Birch", "Dana", other_start.isoformat())

    status, _, body = book_slot("Alder", "Dana", start.isoformat())

    assert status == "400 Bad Request"
    assert "full" in body.lower()
    assert "limit" not in body.lower()


def test_concurrent_bookings_for_the_same_future_slot_only_one_succeeds() -> None:
    """Checks AC-6 and AC-10 (EC-16)."""
    start, _ = a_future_slot()
    barrier = threading.Barrier(2)
    responses: dict[str, tuple[str, dict[str, str], str]] = {}

    def attempt(name: str) -> None:
        barrier.wait()
        responses[name] = book_slot("Cedar", name, start.isoformat())

    threads = [threading.Thread(target=attempt, args=(name,)) for name in ("Dana", "Sam")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    statuses = [responses["Dana"][0], responses["Sam"][0]]
    assert statuses.count("200 OK") == 1
    assert statuses.count("400 Bad Request") == 1

    cedar = find_room(api_status(), "Cedar")
    matching = [e for e in cedar["upcoming"] if datetime.fromisoformat(e["start"]) == start]
    assert len(matching) == 1


def test_a_slot_immediately_before_a_booked_slot_stays_bookable() -> None:
    """Checks AC-6 (NT-2, boundary)."""
    before_start, booked_start = adjacent_pair()
    book_slot("Alder", "Pat", booked_start.isoformat())

    status, _, _ = book_slot("Alder", "Dana", before_start.isoformat())

    assert status == "200 OK"


def test_a_slot_immediately_after_a_booked_slot_stays_bookable() -> None:
    """Checks AC-6 (NT-2, boundary)."""
    booked_start, after_start = adjacent_pair()
    book_slot("Birch", "Pat", booked_start.isoformat())

    status, _, _ = book_slot("Birch", "Dana", after_start.isoformat())

    assert status == "200 OK"


def test_board_shows_free_and_empty_upcoming_for_an_untouched_room() -> None:
    """Checks AC-8 (EC-13)."""
    alder = find_room(api_status(), "Alder")

    assert alder["status"] == "Free"
    assert alder["upcoming"] == []


def test_board_shows_every_upcoming_booking_sorted_and_untruncated() -> None:
    """Checks AC-9 and AC-17 (EC-14)."""
    slots = rooms.available_slots(datetime.now(UTC))[:4]
    for index, (start, _) in enumerate(slots):
        book_slot("Cedar", f"Name{index}", start.isoformat())

    cedar = find_room(api_status(), "Cedar")

    starts = [datetime.fromisoformat(e["start"]) for e in cedar["upcoming"]]
    assert starts == sorted(starts)
    assert len(cedar["upcoming"]) == 4


def test_an_expired_reservation_disappears_from_the_board_and_from_disk(tmp_path: Path) -> None:
    """Checks EC-15."""
    start, _ = a_future_slot()
    book_slot("Alder", "Dana", start.isoformat())

    reservations_path = tmp_path / "reservations.json"
    reservations = json.loads(reservations_path.read_text())
    past_start = datetime.now(UTC) - timedelta(hours=2)
    past_end = past_start + timedelta(minutes=30)
    reservations["Alder"][0]["start"] = past_start.isoformat()
    reservations["Alder"][0]["end"] = past_end.isoformat()
    reservations_path.write_text(json.dumps(reservations))

    alder = find_room(api_status(), "Alder")
    assert alder["upcoming"] == []

    on_disk = json.loads(reservations_path.read_text())
    assert on_disk.get("Alder", []) == []


def test_legacy_post_without_a_slot_is_blocked_by_an_overlapping_future_reservation() -> None:
    """Checks AC-6 and AC-7 (EC-1a)."""
    now = datetime.now(UTC)
    end = now + timedelta(minutes=30)
    storage.save_reservations({"Alder": [{"name": "Pat", "start": now.isoformat(), "end": end.isoformat()}]})

    status, _, body = call("/book", method="POST", body=urlencode({"room": "Alder", "name": "Sam"}))

    assert status == "200 OK"
    assert "pat" in body.lower()
    assert storage.load() == {}


def test_the_boards_html_shows_the_booked_name_and_time_in_the_rooms_upcoming_list() -> None:
    """Checks AC-9 and AC-17.

    The board's rendered HTML (`GET /`), not only `/api/status`'s JSON, must show the new
    per-room upcoming-slots list: a `render_room` that computes `room["upcoming"]` correctly but
    never passes it to `render_upcoming`, or a `render_upcoming` never called from `render_room`,
    would still pass every other test in this change, so this checks the HTML body itself.
    """
    start, end = a_future_slot()

    booked_status, _, _ = book_slot("Alder", "Dana", start.isoformat())
    assert booked_status == "200 OK"

    _, _, body = call("/")

    section = body.split("<h2>Alder</h2>", 1)[1].split("</section>", 1)[0]
    start_ist = start.astimezone(rooms.IST).strftime("%H:%M")
    end_ist = end.astimezone(rooms.IST).strftime("%H:%M")
    assert "Dana" in section
    assert start_ist in section
    assert end_ist in section


def test_the_boards_html_shows_no_upcoming_placeholder_for_an_untouched_room() -> None:
    """Checks AC-8.

    An untouched room's board section must render an empty upcoming list (no `<ul>`/`<li>`
    markup, no stale or placeholder entry) in the HTML itself, not only in the JSON status. A
    build that never renders `upcoming` at all (no `<ul>` anywhere, for any room) would make the
    old, narrower version of this test pass vacuously, so this also books a slot in a *different*
    room and requires that room's section to show the `<ul>` markup this same test forbids for
    the untouched one - a no-op implementation that renders no upcoming list anywhere fails this.
    """
    start, _ = a_future_slot()
    booked_status, _, _ = book_slot("Alder", "Dana", start.isoformat())
    assert booked_status == "200 OK"

    _, _, body = call("/")

    untouched_section = body.split("<h2>Birch</h2>", 1)[1].split("</section>", 1)[0]
    assert "<ul>" not in untouched_section
    assert "<li>" not in untouched_section

    booked_section = body.split("<h2>Alder</h2>", 1)[1].split("</section>", 1)[0]
    assert "<ul>" in booked_section
    assert "<li>" in booked_section
    assert "Dana" in booked_section


def test_the_existing_immediate_book_form_and_status_ids_are_unchanged() -> None:
    """Checks AC-10, AC-11, AC-12, AC-13 and AC-14 (regression).

    The old immediate-book form, its ids, and its always-200 behaviour must keep working
    exactly as today, but this requirement adds a second, additive "pick a future time" form
    (a `GET` to `/book`) next to it (HLD.md section "src/app.py" - "render_room"). Checking only
    the untouched ids/behaviour would already pass against today's unmodified code, so this also
    asserts the new form is present alongside them - it fails until render_room grows it.
    """
    _, _, body = call("/")
    for name in ROOMS:
        assert f'id="room-{name}-form"' in body
        assert f'id="room-{name}-status"' in body
        assert f'<input type="hidden" name="room" value="{name}">' in body

    assert 'method="get" action="/book"' in body
    assert "pick a future time" in body.lower()

    status, _, _ = call("/book", method="POST", body=urlencode({"room": "Alder", "name": "Dana"}))
    assert status == "200 OK"

    picker_status, _, picker_body = call("/book?room=Alder&name=Dana", method="GET")
    assert picker_status == "200 OK"
    assert "<select" in picker_body
    assert 'name="slot"' in picker_body
