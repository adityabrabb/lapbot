from __future__ import annotations

import io
import re

from lapbot import qr

LINK = "https://t.me/miras_laptop_bot?start=ABCDEFGH"


def rows(text: str) -> list[str]:
    return [re.sub(r"\x1b\[[0-9;]*m", "", line)[2:] for line in text.split("\n")]


def test_the_code_is_square_and_has_a_margin():
    code = rows(qr.draw(LINK))
    width = len(code[0])
    assert all(len(row) == width for row in code)
    assert len(code) == (width + 1) // 2
    assert set(code[0]) == {" "}  # one row of text is a margin of two squares
    assert all(row.startswith("  ") and row.endswith("  ") for row in code)


def test_it_fits_a_small_terminal():
    code = rows(qr.draw(LINK))
    assert len(code[0]) <= 60
    assert len(code) <= 24


def test_no_code_where_nobody_could_scan_it(monkeypatch):
    """With the output in a file or a pipe, the link has to do."""
    monkeypatch.setattr("sys.stdout", io.StringIO())
    assert not qr.can_draw()


def test_an_old_copy_without_the_library_still_works(monkeypatch):
    monkeypatch.setattr(qr, "segno", None)
    assert not qr.can_draw()
