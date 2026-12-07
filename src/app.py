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
    return room.status + " (" + room.booked_by + ", " + room.minutes_remaining + " min left)";
}
function roomColourClass(room) {
    return room.status === "Free" ? "room-free" : "room-not-free";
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
            var sectionEl = document.getElementById("room-" + room.name);
            if (sectionEl) {
                sectionEl.classList.remove("room-free", "room-not-free");
                sectionEl.classList.add(roomColourClass(room));
            }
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


STYLE = """<style>
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",system-ui,-apple-system,sans-serif;background:#f4f5f7;color:#1f2933}
header{background:#1f2933;color:#fff;padding:28px 40px}
header h1{margin:0;font-size:30px;font-weight:600}
header p{margin:6px 0 0;color:#c7ccd4;font-size:15px}
main{max-width:1100px;margin:0 auto;padding:28px 40px 40px}
.rooms{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:20px}
section.room{background:#fff;border:1px solid #dde1e6;border-radius:12px;padding:22px 24px;
box-shadow:0 1px 3px rgba(31,41,51,.06)}
section.room h2{margin:0 0 4px;font-size:22px}
.where{margin:0;color:#616e7c;font-size:14px}
.facts{list-style:none;padding:0;margin:14px 0;display:flex;flex-wrap:wrap;gap:6px}
.facts li{background:#eef0f3;border-radius:999px;padding:4px 10px;font-size:13px;color:#3e4c59}
.status{font-weight:600;margin:12px 0}
form{display:flex;flex-wrap:wrap;gap:8px}
input[type=text]{flex:1;min-width:0;padding:9px 10px;border:1px solid #cbd2d9;border-radius:8px;font:inherit}
form[hidden]{display:none}
button{white-space:nowrap;padding:9px 14px;border:0;border-radius:8px;background:#1f2933;color:#fff;font:inherit;cursor:pointer}
#banner,#message{background:#fff;border:1px solid #dde1e6;border-radius:10px;padding:12px 16px;margin:0 0 20px}
.label{margin:14px 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:#7b8794}
.schedule{list-style:none;padding:0;margin:0;font-size:14px;color:#3e4c59}
.schedule li{padding:3px 0;border-bottom:1px dashed #e4e7eb}
.schedule span{display:inline-block;width:96px;color:#616e7c;font-variant-numeric:tabular-nums}
footer{color:#7b8794;font-size:13px;margin-top:28px}
section.room.room-free{background:#d1fae5;color:#065f46}
section.room.room-not-free{background:#fee2e2;color:#991b1b}
</style>"""

ROOM_FACTS = {
    "Alder": ("Floor 3, east wing", ("4 seats", "Screen", "Whiteboard")),
    "Birch": ("Floor 3, west wing", ("6 seats", "Screen", "Video calls")),
    "Cedar": ("Floor 4, by the kitchen", ("10 seats", "Projector", "Video calls", "Whiteboard")),
}


def page(title: str, body: str) -> bytes:
    """A whole HTML page around `body` (already escaped)."""
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{html.escape(title)}</title>"
            f"{STYLE}</head><body>{body}</body></html>").encode()


def room_status_class(status: str) -> str:
    """The CSS class for a room's background: 'room-free' when Free, else 'room-not-free'."""
    return "room-free" if status == "Free" else "room-not-free"


def render_room(room: dict[str, Any]) -> str:
    """One room's section of the board: its status and its booking form."""
    name = html.escape(room["name"])
    busy = room["status"] != "Free"
    cls = room_status_class(room["status"])
    if busy:
        booked_by = html.escape(room["booked_by"])
        status_text = f"{room['status']} ({booked_by}, {room['minutes_remaining']} min left)"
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
    where, facts = ROOM_FACTS.get(room["name"], ("", ()))
    facts_html = "".join(f"<li>{html.escape(fact)}</li>" for fact in facts)
    slots = "".join(
        f"<li><span>{datetime.fromisoformat(s['start']).strftime('%H:%M')}–"
        f"{datetime.fromisoformat(s['end']).strftime('%H:%M')}</span> {html.escape(s['label'])}</li>"
        for s in room.get("schedule", [])
    )
    schedule = f'<p class="label">Blocked today (IST)</p><ul class="schedule">{slots}</ul>' if slots else ""
    return (
        f'<section class="room {cls}" id="room-{name}">'
        f"<h2>{name}</h2>"
        f'<p class="where">{html.escape(where)}</p>'
        f'<ul class="facts">{facts_html}</ul>'
        f"{schedule}"
        f'<p class="status" id="room-{name}-status">{status_text}</p>'
        f"{form}"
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
    return (
        "<header><h1>Meeting rooms</h1>"
        f"<p>{html.escape(status.get('today', ''))} · Innovation floor · Book a room for 30 minutes</p></header>"
        f'<main>{message_html}{render_banner(status)}<div class="rooms">{rooms_html}</div>'
        "<footer>Need longer? Book again when your 30 minutes end.</footer></main>"
        f"{REFRESH_SCRIPT}"
    )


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

    if path == "/book" and method == "POST":
        form = parse_form(environ)
        result = rooms.book(form.get("room", ""), form.get("name", ""))
        status = rooms.board_status()
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [page("Meeting room board", render_board(status, result.message, result.end))]

    start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
    return [b"not found"]


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    with make_server("", 8000, app) as server:
        server.serve_forever()
