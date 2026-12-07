"""Acceptance tests for "Free rooms at a glance": a colour cue on each room's card.

tests/test_app.py is the approved acceptance-test file and must not be edited, so all new
coverage for this requirement lives here, next to tests/test_app_refresh.py which does the same
for its own requirement.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from urllib.parse import urlencode

import pytest

import app as app_module
import rooms
from app import app

ROOMS = ("Alder", "Birch", "Cedar")


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh, temporary DATA_DIR per test, as every test file in this project uses."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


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


def section_for(body: str, name: str) -> str:
    """The exact `<section ...>` opening tag the board rendered for room `name`."""
    match = re.search(rf'<section class="[^"]*" id="room-{re.escape(name)}">', body)
    assert match is not None, f"no <section> found for room {name!r}"
    return match.group(0)


def fake_status(rooms_list: list[dict]) -> dict:
    """A `board_status()`-shaped dict, built by hand so a test does not depend on the clock."""
    any_free = any(r["status"] == "Free" for r in rooms_list)
    return {
        "rooms": rooms_list,
        "any_room_free": any_free,
        "next_free_at": None if any_free else "2026-12-07T12:00:00+00:00",
        "today": "Monday 7 December 2026",
    }


def room_entry(
    name: str, status: str, booked_by: str | None = None, minutes: int | None = None
) -> dict:
    """One room's entry, shaped like `board_status()` produces it."""
    return {
        "name": name,
        "status": status,
        "booked_by": booked_by,
        "minutes_remaining": minutes,
        "schedule": [],
    }


def relative_luminance(hex_color: str) -> float:
    """The WCAG relative luminance of a `#rrggbb` colour, 0 (black) to 1 (white)."""
    rgb = [int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4)]

    def channel(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """The WCAG contrast ratio between two `#rrggbb` colours, at least 1.0."""
    lum_a, lum_b = relative_luminance(hex_a), relative_luminance(hex_b)
    lighter, darker = max(lum_a, lum_b), min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


def rule_colors(style: str, selector: str) -> tuple[str, str]:
    """The `background` and `color` hex values (without `#`) of one CSS rule in `style`."""
    block_match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", style)
    assert block_match is not None, f"no rule found for {selector!r} in STYLE"
    body = block_match.group(1)
    bg_match = re.search(r"background:\s*#([0-9a-fA-F]{6})", body)
    color_match = re.search(r"color:\s*#([0-9a-fA-F]{6})", body)
    assert bg_match is not None, f"{selector} has no background colour"
    assert color_match is not None, f"{selector} has no text colour"
    return bg_match.group(1), color_match.group(1)


def test_a_free_room_s_section_carries_the_free_class() -> None:
    """Checks AC-16 and EC-1 (and, since no script has run here, EC-8)."""
    _, _, body = call("/")
    for name in ROOMS:
        assert section_for(body, name) == f'<section class="room free" id="room-{name}">'


def test_a_busy_room_s_section_carries_the_not_free_class() -> None:
    """Checks AC-16 and EC-2."""
    book("Alder", "Dana")
    _, _, body = call("/")
    assert section_for(body, "Alder") == '<section class="room not-free" id="room-Alder">'
    assert section_for(body, "Birch") == '<section class="room free" id="room-Birch">'
    assert section_for(body, "Cedar") == '<section class="room free" id="room-Cedar">'


def test_a_blocked_room_s_section_carries_the_not_free_class_with_its_wording_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checks AC-16, AC-18 and EC-3: Blocked gets the same class token as Busy, and its status
    text keeps exactly today's wording."""
    status = fake_status(
        [
            room_entry("Alder", "Free"),
            room_entry("Birch", "Busy", "Dana", 12),
            room_entry("Cedar", "Blocked", "All-hands", 15),
        ]
    )
    monkeypatch.setattr(rooms, "board_status", lambda *a, **k: status)

    _, _, body = call("/")

    assert section_for(body, "Cedar") == '<section class="room not-free" id="room-Cedar">'
    assert section_for(body, "Birch") == '<section class="room not-free" id="room-Birch">'
    assert section_for(body, "Alder") == '<section class="room free" id="room-Alder">'
    assert '<p class="status" id="room-Cedar-status">Blocked (All-hands, 15 min left)</p>' in body
    assert '<p class="status" id="room-Birch-status">Busy (Dana, 12 min left)</p>' in body


def test_style_defines_a_light_green_free_card_and_a_light_red_not_free_card_both_readable() -> None:
    """Checks AC-17: `.room.free`/`.room.not-free` are light green/red with dark text, each
    reaching at least 4.5:1 contrast between background and text."""
    style = app_module.STYLE

    free_bg, free_text = rule_colors(style, ".room.free")
    not_free_bg, not_free_text = rule_colors(style, ".room.not-free")

    assert contrast_ratio(free_bg, free_text) >= 4.5
    assert contrast_ratio(not_free_bg, not_free_text) >= 4.5

    # Light backgrounds (not a dark theme masquerading as "light").
    assert relative_luminance(free_bg) > 0.6
    assert relative_luminance(not_free_bg) > 0.6
    # Dark text on both.
    assert relative_luminance(free_text) < 0.3
    assert relative_luminance(not_free_text) < 0.3

    # Green-ish for free, red-ish for not-free: the colour, not just the contrast, must differ.
    free_r, free_g, free_b = (int(free_bg[i : i + 2], 16) for i in (0, 2, 4))
    bad_r, bad_g, bad_b = (int(not_free_bg[i : i + 2], 16) for i in (0, 2, 4))
    assert free_g > free_r and free_g > free_b
    assert bad_r > bad_g and bad_r > bad_b


def test_booking_a_room_keeps_its_status_wording_byte_for_byte_unchanged() -> None:
    """Checks AC-18: the status word, holder's name and minutes remaining are exactly what they
    are today, on a card that now also carries the new not-free colour class; wording and colour
    are independent, so both must hold at once."""
    book("Birch", "Dana")
    _, _, body = call("/")

    match = re.search(r'<p class="status" id="room-Birch-status">([^<]*)</p>', body)
    assert match is not None
    assert re.fullmatch(r"Busy \(Dana, (29|30) min left\)", match.group(1))
    assert section_for(body, "Birch") == '<section class="room not-free" id="room-Birch">'


def test_a_name_with_html_never_leaks_into_the_room_s_class() -> None:
    """Checks AC-16 and EC-7: the class comes only from `status`, never from `booked_by`, even
    when the booker's name contains HTML."""
    malicious = "<script>alert(1)</script>"
    book("Alder", malicious)

    _, _, body = call("/")

    assert malicious not in body
    assert section_for(body, "Alder") == '<section class="room not-free" id="room-Alder">'


def test_refresh_script_recolors_the_section_next_to_its_status_text_update() -> None:
    """Checks AC-19: `refreshBoard()` sets the room's `<section>` class, driven by
    `room.status === "Free"`, in the same per-room pass that updates its status text, and
    before the existing `formEl.hidden` line."""
    script = app_module.REFRESH_SCRIPT

    status_line = script.index("statusEl.textContent")
    section_lookup = script.index('getElementById("room-" + room.name)')
    class_assignment = script.index("className", section_lookup)
    status_is_free_check = script.index('room.status === "Free"', class_assignment)
    form_hidden_line = script.index("formEl.hidden")

    assert status_line < section_lookup < class_assignment < status_is_free_check < form_hidden_line


def test_refresh_board_s_live_class_agrees_with_the_server_rendered_class_after_a_change() -> None:
    """Checks AC-19, EC-4 and EC-5: simulating what `refreshBoard()` computes from `/api/status`
    (same rule as the script: "room free" if status is "Free" else "room not-free") matches the
    class the server renders, both before and after a room's status changes."""

    def live_class(status_word: str) -> str:
        return "room free" if status_word == "Free" else "room not-free"

    before = api_status()
    assert live_class(find_room(before, "Alder")["status"]) == "room free"
    assert section_for(call("/")[2], "Alder") == '<section class="room free" id="room-Alder">'

    book("Alder", "Dana")

    after = api_status()
    assert live_class(find_room(after, "Alder")["status"]) == "room not-free"
    assert section_for(call("/")[2], "Alder") == '<section class="room not-free" id="room-Alder">'


def test_refresh_board_s_live_class_is_idempotent_when_a_room_s_status_is_unchanged() -> None:
    """Checks AC-19 and EC-6: polling twice without any status change yields the same class both
    times, with no error."""

    def live_class(status_word: str) -> str:
        return "room free" if status_word == "Free" else "room not-free"

    first = live_class(find_room(api_status(), "Birch")["status"])
    second = live_class(find_room(api_status(), "Birch")["status"])

    assert first == second == "room free"
    assert section_for(call("/")[2], "Birch") == '<section class="room free" id="room-Birch">'


def test_the_api_status_shape_and_book_endpoint_are_unaffected_by_the_new_colour() -> None:
    """Checks AC-20: `/api/status`'s JSON shape and the booking flow's result stay exactly as
    they are today, while the HTML the same booking produces now also carries the new
    server-rendered colour class (AC-16) - the JSON gains nothing, only the HTML does."""
    before = api_status()
    assert set(before) == {"rooms", "any_room_free", "next_free_at", "today"}
    for room in before["rooms"]:
        assert set(room) == {"name", "status", "booked_by", "minutes_remaining", "schedule"}
    assert section_for(call("/")[2], "Alder") == '<section class="room free" id="room-Alder">'

    status, _, body = book("Alder", "Dana")
    assert status == "200 OK"
    assert "Booked Alder for Dana until" in body
    assert section_for(body, "Alder") == '<section class="room not-free" id="room-Alder">'

    after = api_status()
    assert set(after) == {"rooms", "any_room_free", "next_free_at", "today"}
    alder = find_room(after, "Alder")
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"
