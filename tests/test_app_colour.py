"""Colour cues for the board: a status-based CSS class, server-rendered and refresh-updated.

tests/test_app.py is the protected acceptance-test file and is not edited here; this sibling
file (the project's own pattern, see tests/test_app_refresh.py) holds every new test for this
requirement instead.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from urllib.parse import urlencode

import pytest

import rooms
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


def room_section(body: str, name: str) -> str:
    """The `class` attribute's value of room `name`'s `<section id="room-{name}">` in `body`."""
    match = re.search(rf'<section class="([^"]*)" id="room-{name}">', body)
    assert match is not None, f"no section with id=room-{name} found in: {body!r}"
    return match.group(1)


def room_status_text(body: str, name: str) -> str:
    """The text of room `name`'s `<p id="room-{name}-status">` in `body`."""
    match = re.search(rf'<p class="status" id="room-{name}-status">([^<]*)</p>', body)
    assert match is not None, f"no status paragraph for room {name} found in: {body!r}"
    return match.group(1)


def _linearize_channel(value: float) -> float:
    """The linear-light value of one sRGB channel (0..1), per the WCAG contrast formula."""
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_colour: str) -> float:
    """The WCAG relative luminance of a 6-digit hex colour (no leading '#')."""
    channels = (int(hex_colour[i:i + 2], 16) / 255 for i in (0, 2, 4))
    r, g, b = (_linearize_channel(channel) for channel in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(hex_a: str, hex_b: str) -> float:
    """The WCAG contrast ratio between two 6-digit hex colours (no leading '#')."""
    lum_a, lum_b = _relative_luminance(hex_a), _relative_luminance(hex_b)
    lighter, darker = max(lum_a, lum_b), min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


def _style_rule_colours(body: str, selector: str) -> tuple[str, str]:
    """The (background, text) hex colours (no leading '#') of CSS `selector` in `body`'s `<style>`."""
    pattern = re.escape(selector) + r"\{background:#([0-9a-fA-F]{6});color:#([0-9a-fA-F]{6})\}"
    match = re.search(pattern, body)
    assert match is not None, f"no CSS rule found for {selector}"
    return match.group(1), match.group(2)


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary `DATA_DIR` per test; `tests/conftest.py` already clears `rooms.BLOCKED`."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_a_free_rooms_section_carries_the_free_class_on_first_load() -> None:
    """Checks AC-1 and EC-1."""
    _, _, body = call("/")
    for name in ROOMS:
        classes = room_section(body, name).split()
        assert "room" in classes
        assert "room-free" in classes
        assert "room-not-free" not in classes


def test_a_busy_rooms_section_carries_the_not_free_class_on_first_load() -> None:
    """Checks AC-1 and EC-2."""
    book("Alder", "Dana")
    _, _, body = call("/")

    alder_classes = room_section(body, "Alder").split()
    assert "room" in alder_classes
    assert "room-not-free" in alder_classes
    assert "room-free" not in alder_classes

    for name in ("Birch", "Cedar"):
        classes = room_section(body, name).split()
        assert "room-free" in classes
        assert "room-not-free" not in classes


def test_a_blocked_room_carries_the_same_not_free_class_as_a_busy_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checks AC-4, AC-7 and EC-3."""
    monkeypatch.setattr(rooms, "BLOCKED", {"Cedar": (("00:00", "23:59:59.999999", "Deep clean"),)})
    book("Alder", "Dana")

    _, _, body = call("/")
    busy_classes = set(room_section(body, "Alder").split())
    blocked_classes = set(room_section(body, "Cedar").split())

    assert "room-not-free" in blocked_classes
    assert blocked_classes == busy_classes

    cedar_status = room_status_text(body, "Cedar")
    assert cedar_status.startswith("Blocked (")
    assert "Busy" not in cedar_status


def test_status_wording_is_unchanged_for_free_and_busy_rooms() -> None:
    """Checks AC-5.

    Reads the status word from the same new `section.room` markup AC-1 adds (via
    `room_section()`, which requires the new `id="room-{name}"` attribute), so this test fails
    until that markup exists, rather than passing against today's unmodified rendering.
    """
    _, _, body = call("/")
    assert "room-free" in room_section(body, "Cedar").split()
    assert room_status_text(body, "Cedar") == "Free"

    book("Alder", "Dana")
    _, _, body = call("/")
    assert "room-not-free" in room_section(body, "Alder").split()
    assert re.fullmatch(r"Busy \(Dana, (29|30) min left\)", room_status_text(body, "Alder"))


def test_room_data_and_the_api_status_payload_shape_are_unchanged() -> None:
    """Checks AC-6.

    The payload-shape assertions alone would pass even without this feature built (the API is
    supposed to stay untouched), so this also confirms the new per-room section markup (AC-1)
    is present on the same page, which fails until the change is made.
    """
    status = api_status()
    assert set(status.keys()) == {"rooms", "any_room_free", "next_free_at", "today"}
    assert [r["name"] for r in status["rooms"]] == list(ROOMS)
    for room in status["rooms"]:
        assert set(room.keys()) == {"name", "status", "booked_by", "minutes_remaining", "schedule"}

    _, _, body = call("/")
    for name in ROOMS:
        classes = room_section(body, name).split()
        assert "room" in classes
        assert "room-free" in classes or "room-not-free" in classes


def test_free_and_not_free_backgrounds_meet_the_contrast_minimum_with_dark_text() -> None:
    """Checks AC-2 and NT-1 (DESIGN_REVIEW.md)."""
    _, _, body = call("/")
    free_bg, free_fg = _style_rule_colours(body, "section.room.room-free")
    not_free_bg, not_free_fg = _style_rule_colours(body, "section.room.room-not-free")

    assert _contrast_ratio(free_bg, free_fg) >= 4.5
    assert _contrast_ratio(not_free_bg, not_free_fg) >= 4.5

    free_r, free_g, free_b = (int(free_bg[i:i + 2], 16) for i in (0, 2, 4))
    assert free_g > free_r and free_g > free_b

    not_free_r, not_free_g, not_free_b = (int(not_free_bg[i:i + 2], 16) for i in (0, 2, 4))
    assert not_free_r > not_free_g and not_free_r > not_free_b


def test_the_refresh_script_sets_the_colour_class_in_the_same_loop_as_the_status_text() -> None:
    """Checks AC-3 and EC-4."""
    _, _, body = call("/")
    script = body[body.index("<script"): body.index("</script>") + len("</script>")]

    assert re.search(
        r'room\.status\s*===\s*"Free"\s*\?\s*"room-free"\s*:\s*"room-not-free"', script
    ) is not None

    foreach_match = re.search(
        r"data\.rooms\.forEach\(function \(room\) \{(.*?)\}\s*\)\s*;", script, re.DOTALL
    )
    assert foreach_match is not None
    loop_body = foreach_match.group(1)

    assert "statusEl" in loop_body
    assert 'getElementById("room-" + room.name)' in loop_body
    assert "classList.remove" in loop_body
    assert "classList.add" in loop_body
    assert "room-free" in loop_body
    assert "room-not-free" in loop_body
