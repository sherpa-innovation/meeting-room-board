"""Colour for the meeting room board: green for a free room's card, red for busy or blocked.

tests/test_app.py is the approved acceptance-test file and must not be edited, so the coverage
this requirement needs lives in its own file (same reason as tests/test_app_refresh.py).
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

EXISTING_ACCEPTANCE_TESTS = (
    "test_the_home_page_answers",
    "test_health_answers_ok",
    "test_an_unknown_path_is_not_found",
    "test_the_board_shows_each_room_as_free_or_busy_with_name_and_minutes",
    "test_booking_a_free_room_makes_it_busy_for_exactly_30_minutes",
    "test_a_busy_room_refuses_a_second_booking_and_names_the_holder",
    "test_concurrent_bookings_for_the_same_room_only_the_first_wins",
    "test_a_blank_or_whitespace_only_name_is_refused",
    "test_a_name_over_40_characters_is_refused_but_exactly_40_is_accepted",
    "test_a_busy_room_becomes_free_once_its_30_minutes_have_passed",
    "test_a_room_whose_end_is_exactly_now_is_already_free",
    "test_no_login_or_account_is_ever_required",
    "test_one_name_can_hold_more_than_one_room_at_once",
    "test_bookings_survive_an_application_or_server_restart",
    "test_the_page_polls_api_status_at_least_every_30_seconds",
    "test_api_status_reflects_a_booking_made_after_the_page_loaded",
    "test_all_rooms_busy_states_plainly_that_none_is_free",
    "test_booker_name_disappears_once_the_booking_ends",
    "test_a_missing_bookings_file_is_treated_as_all_rooms_free",
    "test_an_unreadable_bookings_file_falls_back_to_all_rooms_free",
    "test_a_name_with_html_is_shown_as_plain_text_not_executed",
    "test_booking_an_unknown_or_missing_room_is_refused",
)


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary data folder per test, so bookings never leak between tests."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def call(path: str, method: str = "GET", body: str = "") -> tuple[str, dict[str, str], str]:
    """The app's answer to one request: status, headers, body."""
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


def room_section(body: str, name: str) -> str:
    """The `<section ...>...</section>` markup for room `name`, found in page body `body`."""
    heading_at = body.index(f"<h2>{name}</h2>")
    section_start = body.rindex("<section", 0, heading_at)
    section_end = body.index("</section>", heading_at) + len("</section>")
    return body[section_start:section_end]


def script_text(body: str) -> str:
    """The `<script>...</script>` portion of page body `body`."""
    return body[body.index("<script"):]


def style_text(body: str) -> str:
    """The `<style>...</style>` portion of page body `body`."""
    return body[body.index("<style"): body.index("</style>") + len("</style>")]


def without_style(body: str) -> str:
    """Page body `body` with its `<style>...</style>` block removed, simulating lost colour."""
    return re.sub(r"<style.*?</style>", "", body, flags=re.DOTALL)


def rule_declarations(style: str, class_name: str) -> str:
    """The declaration block (between `{` and `}`) of the CSS rule for `.{class_name}` in `style`."""
    pattern = r"\." + re.escape(class_name) + r"\s*\{([^}]*)\}"
    match = re.search(pattern, style)
    assert match is not None, f"no CSS rule found for .{class_name}"
    return match.group(1)


def colours_for(style: str, class_name: str) -> tuple[str, str]:
    """The (background, text) hex colours the CSS rule for `.{class_name}` declares in `style`."""
    declarations = rule_declarations(style, class_name)
    background = re.search(r"background:\s*(#[0-9a-fA-F]{6})", declarations)
    text = re.search(r"color:\s*(#[0-9a-fA-F]{6})", declarations)
    assert background is not None and text is not None, f"incomplete colour rule for .{class_name}"
    return background.group(1), text.group(1)


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    """An `#rrggbb` string as an (r, g, b) tuple of 0-255 ints."""
    stripped = value.lstrip("#")
    return int(stripped[0:2], 16), int(stripped[2:4], 16), int(stripped[4:6], 16)


def is_greenish(value: str) -> bool:
    """Whether hex colour `value` reads as green (its green channel clearly dominant)."""
    r, g, b = hex_to_rgb(value)
    return g > r and g > b


def is_reddish(value: str) -> bool:
    """Whether hex colour `value` reads as red (its red channel clearly dominant)."""
    r, g, b = hex_to_rgb(value)
    return r > g and r > b


def relative_luminance(value: str) -> float:
    """WCAG relative luminance of hex colour `value`."""
    def channel(c: int) -> float:
        """A single 0-255 colour channel, linearised per the WCAG formula."""
        srgb = c / 255
        return srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = hex_to_rgb(value)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """The WCAG contrast ratio between two `#rrggbb` hex colours."""
    lighter = relative_luminance(hex_a) + 0.05
    darker = relative_luminance(hex_b) + 0.05
    return max(lighter, darker) / min(lighter, darker)


def fake_blocked_board_status(now: object = None) -> dict:
    """A fixed, deterministic board with Cedar blocked, standing in for `rooms.board_status`."""
    return {
        "rooms": [
            {"name": "Alder", "status": "Free", "booked_by": None, "minutes_remaining": None,
             "schedule": []},
            {"name": "Birch", "status": "Free", "booked_by": None, "minutes_remaining": None,
             "schedule": []},
            {"name": "Cedar", "status": "Blocked", "booked_by": "Team stand-up",
             "minutes_remaining": 15, "schedule": []},
        ],
        "any_room_free": True,
        "next_free_at": None,
        "today": "Tuesday 8 December 2026",
    }


def test_a_free_rooms_card_is_marked_and_coloured_green() -> None:
    """Checks AC-1 and EC-1."""
    _, _, body = call("/")
    section = room_section(body, "Alder")
    assert re.search(r'class="room\s+room-free"', section) is not None
    assert 'id="room-Alder"' in section

    background, _ = colours_for(style_text(body), "room-free")
    assert is_greenish(background)


def test_busy_and_blocked_rooms_cards_are_marked_and_coloured_the_same_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checks AC-2, EC-2 and EC-3."""
    book("Alder", "Dana")
    _, _, busy_body = call("/")
    busy_section = room_section(busy_body, "Alder")
    assert re.search(r'class="room\s+room-busy"', busy_section) is not None

    monkeypatch.setattr(rooms, "board_status", fake_blocked_board_status)
    _, _, blocked_body = call("/")
    blocked_section = room_section(blocked_body, "Cedar")
    assert re.search(r'class="room\s+room-busy"', blocked_section) is not None

    style = style_text(blocked_body)
    assert len(re.findall(r"\.room-busy\s*\{", style)) == 1
    background, _ = colours_for(style, "room-busy")
    assert is_reddish(background)


def test_status_wording_is_unchanged_by_the_new_colour(monkeypatch: pytest.MonkeyPatch) -> None:
    """Checks AC-3 and EC-4."""
    _, _, free_body = call("/")
    free_section = room_section(free_body, "Alder")
    assert re.search(r'class="room\s+room-free"', free_section) is not None
    assert "Free" in free_section

    book("Alder", "Dana")
    _, _, busy_body = call("/")
    busy_section = room_section(busy_body, "Alder")
    assert re.search(r'class="room\s+room-busy"', busy_section) is not None
    assert re.search(r"Busy \(Dana, (29|30) min left\)", busy_section)

    monkeypatch.setattr(rooms, "board_status", fake_blocked_board_status)
    _, _, blocked_body = call("/")
    blocked_section = room_section(blocked_body, "Cedar")
    assert re.search(r'class="room\s+room-busy"', blocked_section) is not None
    assert "Blocked (Team stand-up, 15 min left)" in blocked_section


def test_the_refresh_script_maps_each_status_to_the_same_colour_class_as_the_server() -> None:
    """Checks AC-4 and EC-5."""
    _, _, body = call("/")
    script = script_text(body)
    for status, class_name in (("Free", "room-free"), ("Busy", "room-busy"), ("Blocked", "room-busy")):
        assert re.search(rf'"{status}"\s*:\s*"{class_name}"', script) is not None


def test_the_refresh_script_recolours_each_room_by_its_id_on_every_poll() -> None:
    """Checks AC-4 and EC-5."""
    _, _, body = call("/")
    script = script_text(body)
    for_each_body = script[script.index("data.rooms.forEach"):]
    assert re.search(r'getElementById\(\s*"room-"\s*\+\s*room\.name\s*\)', for_each_body) is not None
    assert re.search(r"\.className\s*=.*STATUS_CLASS\[room\.status\]", for_each_body) is not None


def test_the_green_and_red_backgrounds_meet_4_5_to_1_contrast_with_their_text() -> None:
    """Checks AC-5."""
    _, _, body = call("/")
    style = style_text(body)

    free_background, free_text = colours_for(style, "room-free")
    assert contrast_ratio(free_background, free_text) >= 4.5

    busy_background, busy_text = colours_for(style, "room-busy")
    assert contrast_ratio(busy_background, busy_text) >= 4.5

    assert len(re.findall(r"\.room-busy\s*\{", style)) == 1


def test_the_status_word_is_still_fully_readable_with_colour_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checks AC-6 and EC-6."""
    book("Alder", "Dana")
    _, _, busy_body = call("/")
    busy_section_with_style = room_section(busy_body, "Alder")
    assert re.search(r'class="room\s+room-busy"', busy_section_with_style) is not None

    stripped_busy = without_style(busy_body)
    assert "<style" not in stripped_busy
    stripped_busy_section = room_section(stripped_busy, "Alder")
    # The colour class rides along in the markup, but with no <style> block it colours nothing;
    # the room's state must still be readable from the word alone.
    assert re.search(r'class="room\s+room-busy"', stripped_busy_section) is not None
    assert re.search(r"Busy \(Dana, (29|30) min left\)", stripped_busy_section)
    assert "Free" in room_section(stripped_busy, "Birch")

    monkeypatch.setattr(rooms, "board_status", fake_blocked_board_status)
    _, _, blocked_body = call("/")
    stripped_blocked = without_style(blocked_body)
    assert "<style" not in stripped_blocked
    assert "Blocked (Team stand-up, 15 min left)" in room_section(stripped_blocked, "Cedar")


def test_booking_and_api_status_are_unchanged_by_the_colour_feature() -> None:
    """Checks AC-7 and EC-7."""
    status, _, body = book("Alder", "Dana")
    assert status == "200 OK"
    assert "Booked Alder for Dana" in body
    # The booking outcome is unchanged, but the room's card is now coloured for its new status.
    assert re.search(r'class="room\s+room-busy"', room_section(body, "Alder")) is not None

    alder = find_room(api_status(), "Alder")
    assert set(alder.keys()) == {"name", "status", "booked_by", "minutes_remaining", "schedule"}
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"


def test_the_existing_acceptance_suite_keeps_every_test_it_had() -> None:
    """Checks AC-8 and EC-8: tests/test_app.py must run unmodified, none deleted or weakened."""
    source = Path(__file__).with_name("test_app.py").read_text()
    for name in EXISTING_ACCEPTANCE_TESTS:
        assert f"def {name}(" in source, f"{name} is missing from tests/test_app.py"

    # The markup those existing tests rely on (the per-room status/form ids) must still be there,
    # alongside the new colour class and id this change adds to the same `section.room` element.
    _, _, body = call("/")
    for name in ROOMS:
        assert f'id="room-{name}-status"' in body
        assert f'id="room-{name}-form"' in body
        section = room_section(body, name)
        assert f'id="room-{name}"' in section
        assert re.search(r'class="room\s+room-(free|busy)"', section) is not None


def test_the_refresh_scripts_element_lookup_matches_the_servers_rendered_id() -> None:
    """Checks NT-1 from DESIGN_REVIEW.md: the id the script looks up must be the id render_room emits."""
    _, _, body = call("/")
    for name in ROOMS:
        section = room_section(body, name)
        assert f'id="room-{name}"' in section

    script = script_text(body)
    assert 'getElementById("room-" + room.name)' in script


def test_the_embedded_status_class_mapping_is_valid_json_once_spliced_into_the_script() -> None:
    """Checks NT-2 (DESIGN_REVIEW.md): the spliced-in STATUS_CLASS mapping must be valid JSON."""
    _, _, body = call("/")
    script = script_text(body)
    match = re.search(r"var STATUS_CLASS\s*=\s*(\{.*?\});", script)
    assert match is not None, "no `var STATUS_CLASS = {...};` statement found in the script"
    mapping = json.loads(match.group(1))
    assert mapping == {"Free": "room-free", "Busy": "room-busy", "Blocked": "room-busy"}
