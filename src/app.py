"""The application: a WSGI app serving its pages (gunicorn serves `app:app` in production)."""

from __future__ import annotations

import html
import json
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs

import rooms

StartResponse = Callable[[str, list[tuple[str, str]]], object]

REFRESH_SCRIPT = """<script>
function roomStatusText(room) {
    if (room.status === "Free") { return "Free"; }
    return "Busy (" + room.booked_by + ", " + room.minutes_remaining + " min left)";
}
function formatTime(iso) {
    var d = new Date(iso);
    var pad = function (n) { return String(n).padStart(2, "0"); };
    return pad(d.getHours()) + ":" + pad(d.getMinutes());
}
function localizeMessage() {
    var el = document.getElementById("message");
    if (el && el.dataset.endIso) {
        el.textContent = el.textContent.replace(/\\d{2}:\\d{2} UTC$/, formatTime(el.dataset.endIso));
    }
}
function refreshBoard() {
    fetch("/api/status").then(function (response) { return response.json(); }).then(function (data) {
        data.rooms.forEach(function (room) {
            var statusEl = document.getElementById("room-" + room.name + "-status");
            if (statusEl) { statusEl.textContent = roomStatusText(room); }
            var formEl = document.getElementById("room-" + room.name + "-form");
            if (formEl) { formEl.hidden = room.status !== "Free"; }
        });
        var bannerEl = document.getElementById("banner");
        if (bannerEl) {
            if (data.any_room_free) {
                bannerEl.hidden = true;
                bannerEl.textContent = "";
            } else {
                bannerEl.hidden = false;
                bannerEl.textContent = "No room is free right now. The next room will be free at "
                    + formatTime(data.next_free_at) + ".";
            }
        }
    });
}
localizeMessage();
refreshBoard();
setInterval(refreshBoard, 30000);
</script>"""


def page(title: str, body: str) -> bytes:
    """A whole HTML page around `body` (already escaped)."""
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
            f"</head><body>{body}</body></html>").encode()


def render_slot_form(room: str, name: str, slots: list[rooms.SlotOption]) -> str:
    """The booking page's form: hidden room/name, a labelled slot dropdown, one submit button."""
    room_esc = html.escape(room)
    name_esc = html.escape(name)
    options = []
    for option in slots:
        value = html.escape(option.start.isoformat())
        label = html.escape(option.label)
        disabled_attr = " disabled" if option.disabled else ""
        options.append(f'<option value="{value}"{disabled_attr}>{label}</option>')
    return (
        '<form method="post" action="/book">'
        f'<input type="hidden" name="room" value="{room_esc}">'
        f'<input type="hidden" name="name" value="{name_esc}">'
        f'<select name="slot">{"".join(options)}</select>'
        '<button type="submit">Book</button>'
        "</form>"
    )


def render_upcoming(entries: list[dict[str, str]]) -> str:
    """An escaped list of a room's upcoming bookings (time range, IST, and name), or "" if none."""
    if not entries:
        return ""
    items = []
    for entry in entries:
        start = datetime.fromisoformat(entry["start"]).astimezone(rooms.IST).strftime("%H:%M")
        end = datetime.fromisoformat(entry["end"]).astimezone(rooms.IST).strftime("%H:%M")
        text = html.escape(f"{start}-{end} (IST) {entry['name']}")
        items.append(f"<li>{text}</li>")
    return f"<ul>{''.join(items)}</ul>"


def render_room(room: dict[str, Any]) -> str:
    """One room's section of the board: its status, its booking forms, and its upcoming list."""
    name = html.escape(room["name"])
    capacity_text = html.escape(f"{room['name']} · seats {rooms.CAPACITY[room['name']]}")
    busy = room["status"] != "Free"
    if busy:
        booked_by = html.escape(room["booked_by"])
        status_text = f"Busy ({booked_by}, {room['minutes_remaining']} min left)"
    else:
        status_text = "Free"
    hidden_attr = " hidden" if busy else ""
    form = (
        f'<form id="room-{name}-form" method="post" action="/book"{hidden_attr}>'
        f'<input type="hidden" name="room" value="{name}">'
        '<input type="text" name="name" placeholder="Your name" maxlength="40">'
        '<button type="submit">Book for 30 minutes</button>'
        "</form>"
    )
    future_form = (
        '<form method="get" action="/book">'
        f'<input type="hidden" name="room" value="{name}">'
        '<input type="text" name="name" placeholder="Your name" maxlength="40">'
        '<button type="submit">Pick a future time</button>'
        "</form>"
    )
    return (
        "<section>"
        f"<h2>{name}</h2>"
        f"<p>{capacity_text}</p>"
        f'<p id="room-{name}-status">{status_text}</p>'
        f"{form}"
        f"{future_form}"
        f"{render_upcoming(room['upcoming'])}"
        "</section>"
    )


def render_banner(status: dict[str, Any]) -> str:
    """The "no room is free" banner, shown only when it applies (AC-12)."""
    if status["any_room_free"]:
        return '<p id="banner" hidden></p>'
    next_free = datetime.fromisoformat(status["next_free_at"]).strftime("%H:%M")
    text = html.escape(f"No room is free right now. The next room will be free at {next_free} UTC.")
    return f'<p id="banner">{text}</p>'


def render_message(message: str | None, end: datetime | None) -> str:
    """The one-line result of a booking attempt, if any.

    When the booking succeeded, `end` is the new booking's UTC end time: it is shown here in
    UTC (clearly labelled, since nothing has run yet to know the visitor's own time zone) via a
    `data-end-iso` attribute the page's script reads to show the same instant in the visitor's
    own local time instead, once it runs (mirrors the "next room free at" banner).
    """
    if not message:
        return ""
    attr = f' data-end-iso="{html.escape(end.isoformat())}"' if end else ""
    return f'<p id="message"{attr}>{html.escape(message)}</p>'


def render_board(status: dict[str, Any], message: str | None = None, end: datetime | None = None) -> str:
    """The whole board: heading, an optional result message, the banner, rooms, and the refresh script."""
    message_html = render_message(message, end)
    rooms_html = "".join(render_room(room) for room in status["rooms"])
    return f"<h1>Hello</h1>{message_html}{render_banner(status)}{rooms_html}{REFRESH_SCRIPT}"


def parse_form(environ: dict[str, Any]) -> dict[str, str]:
    """The form fields of a `POST` request body, with blank values kept (not dropped)."""
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    raw = environ["wsgi.input"].read(length) if length else b""
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        return {}
    parsed = parse_qs(text, keep_blank_values=True)
    return {key: values[0] for key, values in parsed.items()}


def app(environ: dict, start_response: StartResponse) -> Iterable[bytes]:
    """Answer one request."""
    path = environ.get("PATH_INFO", "/")
    method = environ.get("REQUEST_METHOD", "GET")

    if path == "/health":
        start_response("200 OK", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"ok"]

    if path == "/" and method == "GET":
        status = rooms.board_status()
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [page("Meeting room board", render_board(status))]

    if path == "/api/status" and method == "GET":
        status = rooms.board_status()
        start_response("200 OK", [("Content-Type", "application/json; charset=utf-8")])
        return [json.dumps(status).encode()]

    if path == "/book" and method == "GET":
        query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
        room = query.get("room", [""])[0]
        name = query.get("name", [""])[0]
        if not room.strip():
            start_response("400 Bad Request", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"room required"]
        slots = rooms.slots_for(room, name)
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [page("Book a room", render_slot_form(room, name, slots))]

    if path == "/book" and method == "POST":
        form = parse_form(environ)
        result = rooms.book(form.get("room", ""), form.get("name", ""), form.get("slot"))
        if result.bad_request:
            start_response("400 Bad Request", [("Content-Type", "text/plain; charset=utf-8")])
            return [result.message.encode()]
        status = rooms.board_status()
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [page("Meeting room board", render_board(status, result.message, result.end))]

    start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
    return [b"not found"]


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    with make_server("", 8000, app) as server:
        server.serve_forever()
