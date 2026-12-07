"""Reads and writes the one JSON file the board keeps its bookings in, under `DATA_DIR`."""

from __future__ import annotations

import fcntl
import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

Bookings = dict[str, dict[str, str]]
ReservationBookings = dict[str, list[dict[str, str]]]

logger = logging.getLogger(__name__)


def data_dir() -> Path:
    """Where the app keeps its data: `DATA_DIR`, else `./data`."""
    return Path(os.environ.get("DATA_DIR", "data"))


def _bookings_path() -> Path:
    """The path of the bookings file."""
    return data_dir() / "bookings.json"


def _reservations_path() -> Path:
    """The path of the reservations file."""
    return data_dir() / "reservations.json"


def _lock_path() -> Path:
    """The path of the lock file used to serialize booking transactions."""
    return data_dir() / "bookings.lock"


@contextmanager
def locked() -> Iterator[None]:
    """An exclusive, cross-process lock held for the duration of one booking transaction."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with open(_lock_path(), "w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def load() -> Bookings:
    """The stored bookings, or an empty (all rooms free) mapping if missing or unreadable."""
    path = _bookings_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("could not read bookings file %s; falling back to all rooms free", path)
        return {}
    if not isinstance(data, dict):
        logger.warning("bookings file %s did not hold a mapping; falling back to all rooms free", path)
        return {}
    return data


def save(bookings: Bookings) -> None:
    """Write `bookings` atomically: a full temp file, then a single rename."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = _bookings_path()
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(bookings), encoding="utf-8")
    os.replace(tmp_path, path)


def load_reservations() -> ReservationBookings:
    """The stored reservations, or an empty mapping if missing or unreadable."""
    path = _reservations_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("could not read reservations file %s; falling back to none", path)
        return {}
    if not isinstance(data, dict):
        logger.warning("reservations file %s did not hold a mapping; falling back to none", path)
        return {}
    return data


def save_reservations(reservations: ReservationBookings) -> None:
    """Write `reservations` atomically: a full temp file, then a single rename."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = _reservations_path()
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(reservations), encoding="utf-8")
    os.replace(tmp_path, path)
