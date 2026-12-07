"""Domain logic for the meeting room board: validation, room state, and booking."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, timezone
from typing import Any

import storage

ROOMS = ("Alder", "Birch", "Cedar")
BOOKING_MINUTES = 30
MAX_NAME_LENGTH = 40

OFFICE_TZ = timezone(timedelta(hours=5, minutes=30), "IST")
"""The office's clock: blocked slots and the board's date are in office time."""

BLOCKED: dict[str, tuple[tuple[str, str, str], ...]] = {
    "Alder": (("09:30", "10:00", "Team stand-up"), ("16:00", "17:00", "Design review")),
    "Birch": (("11:00", "12:00", "Customer call"), ("15:00", "15:30", "Interviews")),
    "Cedar": (("13:00", "14:00", "All-hands"), ("17:30", "18:00", "Cleaning")),
}
"""Each room's slots blocked every day (office time): nobody can book over them."""


@dataclass
class BookingResult:
    """The outcome of one booking attempt."""

    ok: bool
    message: str
    end: datetime | None = None
    """The new booking's end time (UTC, aware), if `ok`, else `None`; lets a page convert the
    time named in `message` to the visitor's own local time once its script has run."""


def validate_room(room: str) -> str | None:
    """`None` if `room` is one of the three rooms, else a refusal message."""
    if room not in ROOMS:
        return "unknown room"
    return None


def validate_name(name: str) -> str | None:
    """`None` if `name` is acceptable (not blank, 40 characters or fewer), else a refusal message."""
    if not name.strip():
        return "name required"
    if len(name) > MAX_NAME_LENGTH:
        return "name too long"
    return None


def blocked_today(room: str, now: datetime) -> list[dict[str, str]]:
    """`room`'s blocked slots on `now`'s office date, as label and aware ISO start and end."""
    day = now.astimezone(OFFICE_TZ).date()
    slots = []
    for start, end, label in BLOCKED.get(room, ()):
        begins = datetime.combine(day, time.fromisoformat(start), OFFICE_TZ)
        ends = datetime.combine(day, time.fromisoformat(end), OFFICE_TZ)
        slots.append({"label": label, "start": begins.isoformat(), "end": ends.isoformat()})
    return slots


def _blocking(room: str, start: datetime, end: datetime) -> dict[str, str] | None:
    """The first blocked slot of `room` that overlaps `start` to `end`, if any."""
    for slot in blocked_today(room, start):
        if datetime.fromisoformat(slot["start"]) < end and datetime.fromisoformat(slot["end"]) > start:
            return slot
    return None


def _active(bookings: storage.Bookings, now: datetime) -> storage.Bookings:
    """`bookings` with any room whose booking has ended (inclusive) dropped back to free."""
    return {room: entry for room, entry in bookings.items() if datetime.fromisoformat(entry["end"]) > now}


def _minutes_remaining(end: datetime, now: datetime) -> int:
    """How many whole minutes remain until `end`, rounded up, never negative."""
    return max(0, math.ceil((end - now).total_seconds() / 60))


def board_status(now: datetime | None = None) -> dict[str, Any]:
    """The current state of all three rooms, self-cleaning any expired booking as it goes."""
    now = now or datetime.now(UTC)
    with storage.locked():
        stored = storage.load()
        active = _active(stored, now)
        if active != stored:
            storage.save(active)

    room_list = []
    ends = []
    for room in ROOMS:
        entry = active.get(room)
        schedule = blocked_today(room, now)
        blocked = _blocking(room, now, now + timedelta(seconds=1))
        if entry is None and blocked is not None:
            end = datetime.fromisoformat(blocked["end"])
            ends.append(end)
            room_list.append({"name": room, "status": "Blocked", "booked_by": blocked["label"],
                              "minutes_remaining": _minutes_remaining(end, now), "schedule": schedule})
        elif entry is None:
            room_list.append({"name": room, "status": "Free", "booked_by": None, "minutes_remaining": None,
                              "schedule": schedule})
        else:
            end = datetime.fromisoformat(entry["end"])
            ends.append(end)
            room_list.append(
                {
                    "name": room,
                    "status": "Busy",
                    "booked_by": entry["name"],
                    "minutes_remaining": _minutes_remaining(end, now),
                    "schedule": schedule,
                }
            )

    any_room_free = any(r["status"] == "Free" for r in room_list)
    next_free_at = min(ends).isoformat() if not any_room_free and ends else None
    today = now.astimezone(OFFICE_TZ)
    return {"rooms": room_list, "any_room_free": any_room_free, "next_free_at": next_free_at,
            "today": f"{today:%A} {today.day} {today:%B %Y}"}


def book(room: str, name: str, now: datetime | None = None) -> BookingResult:
    """Attempt to book `room` for `name` starting now, for exactly `BOOKING_MINUTES` minutes."""
    now = now or datetime.now(UTC)
    room_error = validate_room(room)
    if room_error:
        return BookingResult(False, room_error)
    name_error = validate_name(name)
    if name_error:
        return BookingResult(False, name_error)

    with storage.locked():
        stored = storage.load()
        active = _active(stored, now)
        existing = active.get(room)
        if existing is not None:
            end = datetime.fromisoformat(existing["end"])
            remaining = _minutes_remaining(end, now)
            message = f"{room} is taken by {existing['name']} for {remaining} more minute(s)"
            return BookingResult(False, message)

        end = now + timedelta(minutes=BOOKING_MINUTES)
        blocked = _blocking(room, now, end)
        if blocked is not None:
            begins = datetime.fromisoformat(blocked["start"]).strftime("%H:%M")
            ends = datetime.fromisoformat(blocked["end"]).strftime("%H:%M")
            return BookingResult(False, f"{room} is blocked for {blocked['label']} from {begins} to {ends} IST")
        active[room] = {"name": name, "start": now.isoformat(), "end": end.isoformat()}
        storage.save(active)
        message = f"Booked {room} for {name} until {end.strftime('%H:%M')} UTC"
        return BookingResult(True, message, end=end)
