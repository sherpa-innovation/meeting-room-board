"""Reads and writes the one JSON file the app keeps its bookings in, and the lock that
serializes access to it across every process touching it.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

BOOKINGS_FILENAME = "bookings.json"
LOCK_FILENAME = "bookings.lock"

Bookings = dict[str, dict[str, str]]


def data_dir() -> Path:
    """Where the app keeps its data: `DATA_DIR`, else `./data`."""
    return Path(os.environ.get("DATA_DIR", "data"))


def bookings_path() -> Path:
    """Where the bookings file lives."""
    return data_dir() / BOOKINGS_FILENAME


def lock_path() -> Path:
    """Where the lock file used to serialize bookings lives."""
    return data_dir() / LOCK_FILENAME


@contextmanager
def locked() -> Iterator[None]:
    """Hold an exclusive lock shared by every process that reads or writes the bookings file."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with open(lock_path(), "w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def load_bookings() -> Bookings:
    """The current bookings, or an empty mapping if the file is missing or unreadable."""
    path = bookings_path()
    if not path.exists():
        return {}
    try:
        contents = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        logger.warning("could not read %s, treating it as empty: %s", path, error)
        return {}
    if not isinstance(contents, dict):
        logger.warning("%s did not contain a JSON object, treating it as empty", path)
        return {}
    return contents


def save_bookings(bookings: Bookings) -> None:
    """Write `bookings` atomically: a temp file in the same directory, then an atomic rename."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = bookings_path()
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(bookings), encoding="utf-8")
    os.replace(tmp_path, path)
