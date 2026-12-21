"""Tests for feature 010: generic Logger."""

from __future__ import annotations

import re

from bot_dofus_3.infrastructure.logger import Logger

_TIMESTAMPED = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ")


def _message(line: str) -> str:
    """Strip the leading "<timestamp> " prefix, leaving the plain message."""
    match = _TIMESTAMPED.match(line)
    assert match is not None, line
    return line[match.end() :].strip()


def test_log_stdout_formats_line_and_returns_it(capsys):
    # AC-1: sink=None writes a "<timestamp> <message>" line to stdout and returns it.
    logger = Logger()
    line = logger.log("hi")

    assert _TIMESTAMPED.match(line)
    assert _message(line) == "hi"
    # stdout output equals the returned line (the logger writes exactly what it returns).
    assert capsys.readouterr().out.strip() == line


def test_log_file_sink_appends_line_and_returns_it(tmp_path):
    # AC-2: a file sink appends the line and log returns the exact line.
    sink = tmp_path / "log.txt"
    logger = Logger(sink=sink)
    line = logger.log("hi")

    assert _TIMESTAMPED.match(line)
    assert _message(line) == "hi"
    # File stores the exact line (sans trailing newline) that log returned.
    assert sink.read_text(encoding="utf-8").strip() == line


def test_log_file_sink_appends_multiple_lines(tmp_path):
    # EC-2: two log calls append (truncation-free) so the file accumulates entries.
    sink = tmp_path / "log.txt"
    logger = Logger(sink=sink)
    logger.log("first")
    logger.log("second")

    lines = sink.read_text(encoding="utf-8").strip().splitlines()
    assert [_message(ln) for ln in lines] == ["first", "second"]


def test_log_file_sink_creates_missing_parent_dir(tmp_path):
    # EC-1: a sink path with no existing parent directory has it created.
    sink = tmp_path / "nested" / "deep" / "log.txt"
    logger = Logger(sink=sink)

    line = logger.log("hi")

    assert sink.exists()
    assert sink.read_text(encoding="utf-8").strip() == line
    assert _TIMESTAMPED.match(line)
