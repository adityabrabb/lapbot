"""A QR code made of text, so nobody has to type a link into a phone."""

from __future__ import annotations

import os
import sys

try:
    import segno
except ImportError:  # an older copy, updated with nothing but `git pull`
    segno = None

# Two squares fit in one character: the upper and the lower half.
BLOCKS = {
    (0, 0): " ",
    (1, 0): "\u2580",
    (0, 1): "\u2584",
    (1, 1): "\u2588",
}
# True black on true white. A theme may have its own idea of "black", and some
# cameras refuse a code that is light on dark.
INK_ON_PAPER = "\x1b[38;5;16;48;5;231m"
RESET = "\x1b[0m"
MARGIN = 2


def draw(text: str) -> str:
    """The code as lines of text, ready to print."""
    code = segno.make(text, error="l", micro=False)
    squares = [[int(dark) for dark in row] for row in code.matrix_iter(border=MARGIN)]
    if len(squares) % 2:
        squares.append([0] * len(squares[0]))
    lines = []
    for upper, lower in zip(squares[::2], squares[1::2]):
        row = "".join(BLOCKS[pair] for pair in zip(upper, lower))
        lines.append(f"  {INK_ON_PAPER}{row}{RESET}")
    return "\n".join(lines)


def can_draw() -> bool:
    """Only in a real terminal, and only one that can show the blocks."""
    if segno is None or sys.stdout is None or not sys.stdout.isatty():
        return False
    try:
        "".join(BLOCKS.values()).encode(sys.stdout.encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return False
    if os.name == "nt":
        os.system("")  # an empty command switches on colours in old consoles
    return True
