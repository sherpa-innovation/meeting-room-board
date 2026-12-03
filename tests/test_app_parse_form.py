"""Extra coverage for app.py's request-body parsing.

tests/test_app.py is the approved acceptance-test file and must not be edited, so the one
additional case needed here (a malformed `CONTENT_LENGTH` header) lives in its own file.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from app import app


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_a_non_numeric_content_length_is_treated_as_an_empty_body() -> None:
    """A malformed `CONTENT_LENGTH` header never crashes the app; the body is just read as empty."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"] = status

    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": "/book",
        "CONTENT_LENGTH": "not-a-number",
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "wsgi.input": io.BytesIO(b"room=Alder&name=Dana"),
    }
    body = b"".join(app(environ, start_response)).decode()

    assert said["status"] == "200 OK"
    assert "unknown room" in body.lower()


def test_a_body_that_is_not_valid_utf_8_is_refused_not_crashed_on() -> None:
    """A body that can't be decoded as UTF-8 never raises; it is just read as no fields given."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"] = status

    raw = b"room=Alder&name=\xff\xfe"
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": "/book",
        "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "wsgi.input": io.BytesIO(raw),
    }
    body = b"".join(app(environ, start_response)).decode()

    assert said["status"] == "200 OK"
    assert "unknown room" in body.lower()
