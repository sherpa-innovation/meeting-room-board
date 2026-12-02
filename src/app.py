"""The application: a WSGI app serving its pages (gunicorn serves `app:app` in production)."""

from __future__ import annotations

import html
import json
from collections.abc import Callable, Iterable
from datetime import datetime
from urllib.parse import parse_qs

import rooms

StartResponse = Callable[[str, list[tuple[str, str]]], object]

REFRESH_MS = 30000


def page(title: str, body: str) -> bytes:
    """A whole HTML page around `body` (already escaped)."""
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
            f"</head><body>{body}</body></html>").encode()


def _room_section(room: rooms.RoomState) -> str:
    """The HTML for one room: its status and, if it's free, a form to book it."""
    name = html.escape(room.name)
    if room.status == "Free":
        status_text = "Free"
        hidden = ""
    else:
        status_text = f"Busy — booked by {html.escape(room.booked_by or '')}" \
                       f" — {room.minutes_remaining} minute(s) remaining"
        hidden = " hidden"
    form = (
        f'<form id="room-{name}-form" method="post" action="/book"{hidden}>'
        f'<input type="hidden" name="room" value="{name}">'
        f'<label>Name: <input type="text" name="name" maxlength="40"></label>'
        f'<button type="submit">Book {name} for 30 minutes</button>'
        f"</form>"
    )
    return (
        f"<section><h2>{name}</h2>"
        f'<p id="room-{name}-status">{status_text}</p>'
        f"{form}</section>"
    )


def _banner(state: rooms.BoardState) -> str:
    """The "no room is free" banner, hidden when at least one room is free."""
    if state.any_room_free or state.next_free_at is None:
        return '<p id="banner" hidden></p>'
    when = state.next_free_at.strftime("%H:%M")
    text = f"No room is free right now. The earliest a room will free up is {when}."
    return f'<p id="banner">{html.escape(text)}</p>'


def _refresh_script() -> str:
    """The inline script that keeps the page current without a full reload (AC-11)."""
    return f"""<script>
function refresh() {{
  fetch('/api/status').then(function (response) {{ return response.json(); }}).then(function (data) {{
    data.rooms.forEach(function (room) {{
      var status = document.getElementById('room-' + room.name + '-status');
      var form = document.getElementById('room-' + room.name + '-form');
      if (!status || !form) {{ return; }}
      if (room.status === 'Free') {{
        status.textContent = 'Free';
        form.hidden = false;
      }} else {{
        status.textContent = 'Busy — booked by ' + room.booked_by +
          ' — ' + room.minutes_remaining + ' minute(s) remaining';
        form.hidden = true;
      }}
    }});
    var banner = document.getElementById('banner');
    if (data.any_room_free) {{
      banner.hidden = true;
      banner.textContent = '';
    }} else {{
      banner.hidden = false;
      var when = new Date(data.next_free_at);
      banner.textContent = 'No room is free right now. The earliest a room will free up is ' +
        when.toTimeString().slice(0, 5) + '.';
    }}
  }});
}}
setInterval(refresh, {REFRESH_MS});
</script>"""


def render_board(message: str | None) -> bytes:
    """The whole board page: each room, the all-busy banner, and the auto-refresh script."""
    state = rooms.board_state()
    message_html = f'<p id="message">{html.escape(message)}</p>' if message else ""
    body = (
        "<h1>Hello</h1>"
        "<h2>Meeting room board</h2>"
        f"{message_html}"
        f"{_banner(state)}"
        + "".join(_room_section(room) for room in state.rooms)
        + _refresh_script()
    )
    return page("Meeting room board", body)


def render_status_json() -> bytes:
    """The `GET /api/status` body: everything the page's own refresh needs (AC-11, AC-12)."""
    state = rooms.board_state()
    payload = {
        "rooms": [
            {
                "name": room.name,
                "status": room.status,
                "booked_by": room.booked_by,
                "minutes_remaining": room.minutes_remaining,
            }
            for room in state.rooms
        ],
        "any_room_free": state.any_room_free,
        "next_free_at": state.next_free_at.isoformat() if state.next_free_at else None,
    }
    return json.dumps(payload).encode()


def _read_form(environ: dict) -> dict[str, list[str]]:
    """The parsed, form-encoded request body, or an empty mapping if there is none."""
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length <= 0:
        return {}
    body = environ["wsgi.input"].read(length).decode()
    return parse_qs(body, keep_blank_values=True)


def app(environ: dict, start_response: StartResponse) -> Iterable[bytes]:
    """Answer one request."""
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO", "/")

    if method == "GET" and path == "/health":
        start_response("200 OK", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"ok"]

    if method == "GET" and path == "/":
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [render_board(None)]

    if method == "GET" and path == "/api/status":
        start_response("200 OK", [("Content-Type", "application/json; charset=utf-8")])
        return [render_status_json()]

    if method == "POST" and path == "/book":
        form = _read_form(environ)
        room = form.get("room", [""])[0]
        name = form.get("name", [""])[0]
        result = rooms.book_room(room, name, now=datetime.now())  # noqa: DTZ005
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [render_board(result.message)]

    start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
    return [b"not found"]


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    with make_server("", 8000, app) as server:
        server.serve_forever()
