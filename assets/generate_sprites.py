"""Procedural 32x32 retro pixel-art sprite generator for Pixel Cat."""

from __future__ import annotations

import json
from pathlib import Path
from PIL import Image, ImageDraw

PALETTE: dict[str, tuple[int, int, int, int]] = {
    ".": (0, 0, 0, 0),            # Transparent
    "O": (35, 31, 32, 255),       # Outline (#231F20)
    "F": (244, 162, 97, 255),     # Primary ginger fur (#F4A261)
    "S": (224, 122, 95, 255),     # Darker tabby stripe/accent (#E07A5F)
    "C": (253, 235, 208, 255),    # Cream belly/muzzle (#FDEBD0)
    "P": (242, 132, 130, 255),    # Pink nose/blush/inner-ear (#F28482)
    "E": (35, 31, 32, 255),       # Eye dark
    "W": (255, 255, 255, 255),    # White eye highlight / keycap
    "B": (133, 193, 233, 255),    # Soft blue (Zzz / sweat)
    "H": (231, 76, 60, 255),      # Heart red
    "Y": (249, 231, 159, 255),    # Sparkle / star yellow
    "K": (86, 101, 115, 255),     # Keyboard dark gray
    "G": (213, 216, 220, 255),    # Keyboard light gray
}


def _new_grid(w: int = 32, h: int = 32) -> list[list[str]]:
    return [["." for _ in range(w)] for _ in range(h)]


def _set(grid: list[list[str]], x: int, y: int, ch: str) -> None:
    if 0 <= y < len(grid) and 0 <= x < len(grid[0]):
        grid[y][x] = ch


def _rect(grid: list[list[str]], x0: int, y0: int, x1: int, y1: int, ch: str) -> None:
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            _set(grid, x, y, ch)


def _draw_base_head(grid: list[list[str]], y_off: int = 0, ear_droop: bool = False) -> None:
    """Draw the consistent cat head and ears."""
    # Ears
    if not ear_droop:
        # Left ear
        for x, y in [(9, 3), (10, 3), (8, 4), (11, 4), (8, 5), (12, 5), (8, 6), (13, 6)]:
            _set(grid, x, y + y_off, "O")
        for x, y in [(9, 4), (10, 4), (9, 5), (11, 5), (9, 6), (12, 6)]:
            _set(grid, x, y + y_off, "F")
        for x, y in [(10, 5), (10, 6), (11, 6)]:
            _set(grid, x, y + y_off, "P")

        # Right ear
        for x, y in [(21, 3), (22, 3), (20, 4), (23, 4), (19, 5), (23, 5), (18, 6), (23, 6)]:
            _set(grid, x, y + y_off, "O")
        for x, y in [(21, 4), (22, 4), (20, 5), (22, 5), (19, 6), (22, 6)]:
            _set(grid, x, y + y_off, "F")
        for x, y in [(21, 5), (20, 6), (21, 6)]:
            _set(grid, x, y + y_off, "P")
    else:
        # Droopy concerned ears
        for x, y in [(7, 5), (8, 5), (6, 6), (9, 6), (7, 7), (10, 7)]:
            _set(grid, x, y + y_off, "O")
        for x, y in [(7, 6), (8, 6), (8, 7), (9, 7)]:
            _set(grid, x, y + y_off, "F")
        for x, y in [(23, 5), (24, 5), (22, 6), (25, 6), (21, 7), (24, 7)]:
            _set(grid, x, y + y_off, "O")
        for x, y in [(23, 6), (24, 6), (22, 7), (23, 7)]:
            _set(grid, x, y + y_off, "F")

    # Head top & bottom outline
    _rect(grid, 10, 6 + y_off, 21, 6 + y_off, "O")
    _rect(grid, 9, 7 + y_off, 22, 7 + y_off, "F")
    _set(grid, 8, 7 + y_off, "O")
    _set(grid, 23, 7 + y_off, "O")

    for y in range(8, 16):
        _set(grid, 7, y + y_off, "O")
        _set(grid, 24, y + y_off, "O")
        _rect(grid, 8, y + y_off, 23, y + y_off, "F")

    # Forehead tabby stripes
    for x in (14, 15, 16, 17):
        _set(grid, x, 7 + y_off, "S")
    _set(grid, 15, 8 + y_off, "S")
    _set(grid, 16, 8 + y_off, "S")

    # Cheek & chin outline
    _set(grid, 8, 16 + y_off, "O")
    _set(grid, 23, 16 + y_off, "O")
    _rect(grid, 9, 16 + y_off, 22, 16 + y_off, "F")
    _rect(grid, 9, 17 + y_off, 22, 17 + y_off, "O")

    # Cream muzzle
    _rect(grid, 13, 13 + y_off, 18, 16 + y_off, "C")
    # Whiskers
    _set(grid, 6, 12 + y_off, "O")
    _set(grid, 5, 12 + y_off, "O")
    _set(grid, 6, 14 + y_off, "O")
    _set(grid, 5, 14 + y_off, "O")
    _set(grid, 25, 12 + y_off, "O")
    _set(grid, 26, 12 + y_off, "O")
    _set(grid, 25, 14 + y_off, "O")
    _set(grid, 26, 14 + y_off, "O")

    # Nose & mouth
    _set(grid, 15, 13 + y_off, "P")
    _set(grid, 16, 13 + y_off, "P")
    _set(grid, 14, 15 + y_off, "O")
    _set(grid, 15, 14 + y_off, "O")
    _set(grid, 16, 14 + y_off, "O")
    _set(grid, 17, 15 + y_off, "O")

    # Blush
    _set(grid, 10, 14 + y_off, "P")
    _set(grid, 21, 14 + y_off, "P")


def _draw_eyes(grid: list[list[str]], style: str = "normal", y_off: int = 0) -> None:
    """Draw eyes with different expressions."""
    if style == "normal":
        for ex in (11, 19):
            _rect(grid, ex, 11 + y_off, ex + 1, 12 + y_off, "E")
            _set(grid, ex, 11 + y_off, "W")
    elif style == "half_blink":
        for ex in (11, 19):
            _rect(grid, ex, 12 + y_off, ex + 1, 12 + y_off, "E")
    elif style == "closed":
        for ex in (11, 19):
            _set(grid, ex, 12 + y_off, "O")
            _set(grid, ex + 1, 12 + y_off, "O")
    elif style == "happy":
        for ex in (11, 19):
            _set(grid, ex, 12 + y_off, "O")
            _set(grid, ex + 1, 11 + y_off, "O")
            _set(grid, ex + 2, 12 + y_off, "O")
    elif style == "wide":
        for ex in (10, 19):
            _rect(grid, ex, 10 + y_off, ex + 2, 12 + y_off, "W")
            _rect(grid, ex + 1, 11 + y_off, ex + 1, 12 + y_off, "E")
    elif style == "confused":
        _rect(grid, 11, 11 + y_off, 12, 12 + y_off, "E")
        _set(grid, 11, 11 + y_off, "W")
        _set(grid, 19, 12 + y_off, "O")
        _set(grid, 20, 11 + y_off, "O")
    elif style == "focused":
        for ex in (11, 19):
            _rect(grid, ex, 11 + y_off, ex + 1, 12 + y_off, "E")
            _set(grid, ex, 11 + y_off, "O")
            _set(grid, ex + 1, 11 + y_off, "W")
    elif style == "concerned":
        _set(grid, 11, 12 + y_off, "E")
        _set(grid, 12, 11 + y_off, "E")
        _set(grid, 12, 12 + y_off, "E")
        _set(grid, 19, 11 + y_off, "E")
        _set(grid, 19, 12 + y_off, "E")
        _set(grid, 20, 12 + y_off, "E")
    elif style == "wink":
        # Left eye winking, right eye normal
        _set(grid, 11, 12 + y_off, "O")
        _set(grid, 12, 11 + y_off, "O")
        _rect(grid, 19, 11 + y_off, 20, 12 + y_off, "E")
        _set(grid, 19, 11 + y_off, "W")
    elif style == "angry":
        # Furrowed brow + sharp eyes
        _set(grid, 11, 10 + y_off, "O")
        _set(grid, 12, 11 + y_off, "O")
        _set(grid, 19, 11 + y_off, "O")
        _set(grid, 20, 10 + y_off, "O")
        _rect(grid, 11, 12 + y_off, 12, 12 + y_off, "E")
        _rect(grid, 19, 12 + y_off, 20, 12 + y_off, "E")
    elif style == "sad":
        # Droopy puppy/kitty eyes + tear glint
        _rect(grid, 11, 11 + y_off, 12, 12 + y_off, "E")
        _set(grid, 11, 12 + y_off, "B")
        _rect(grid, 19, 11 + y_off, 20, 12 + y_off, "E")
        _set(grid, 20, 12 + y_off, "B")
    elif style == "sleepy":
        for ex in (11, 19):
            _set(grid, ex, 12 + y_off, "O")
            _set(grid, ex + 1, 12 + y_off, "O")
    elif style == "shy":
        for ex in (11, 19):
            _set(grid, ex, 12 + y_off, "O")
            _set(grid, ex + 1, 11 + y_off, "O")
        # Extra blush
        _rect(grid, 9, 14 + y_off, 11, 14 + y_off, "P")
        _rect(grid, 20, 14 + y_off, 22, 14 + y_off, "P")
    elif style == "curious":
        _rect(grid, 11, 11 + y_off, 12, 12 + y_off, "W")
        _set(grid, 12, 11 + y_off, "E")
        _rect(grid, 19, 10 + y_off, 20, 12 + y_off, "W")
        _set(grid, 19, 11 + y_off, "E")


def _draw_sitting_body(
    grid: list[list[str]],
    y_off: int = 0,
    tail_phase: int = 0,
    paws_raised: int = 0,
) -> None:
    """Draw sitting body, paws, and tail."""
    for y in range(18, 27):
        _set(grid, 10, y + y_off, "O")
        _set(grid, 21, y + y_off, "O")
        _rect(grid, 11, y + y_off, 20, y + y_off, "F")

    # Cream belly
    _rect(grid, 13, 19 + y_off, 18, 25 + y_off, "C")

    # Bottom outline
    _rect(grid, 11, 27 + y_off, 20, 27 + y_off, "O")

    # Front paws
    if paws_raised == 0:
        _rect(grid, 12, 25 + y_off, 13, 26 + y_off, "C")
        _set(grid, 11, 26 + y_off, "O")
        _set(grid, 14, 26 + y_off, "O")
        _rect(grid, 18, 25 + y_off, 19, 26 + y_off, "C")
        _set(grid, 17, 26 + y_off, "O")
        _set(grid, 20, 26 + y_off, "O")
    elif paws_raised == 1:  # Left paw up
        _rect(grid, 12, 22 + y_off, 13, 23 + y_off, "C")
        _set(grid, 11, 22 + y_off, "O")
        _set(grid, 14, 22 + y_off, "O")
        _rect(grid, 18, 25 + y_off, 19, 26 + y_off, "C")
    elif paws_raised == 2:  # Right paw up
        _rect(grid, 12, 25 + y_off, 13, 26 + y_off, "C")
        _rect(grid, 18, 22 + y_off, 19, 23 + y_off, "C")
        _set(grid, 17, 22 + y_off, "O")
        _set(grid, 20, 22 + y_off, "O")
    elif paws_raised == 3:  # Wave high (greeting)
        _rect(grid, 7, 17 + y_off, 8, 19 + y_off, "C")
        _set(grid, 6, 17 + y_off, "O")
        _set(grid, 9, 17 + y_off, "O")
        _set(grid, 7, 16 + y_off, "O")
        _set(grid, 8, 16 + y_off, "O")

    # Tail
    tail_coords = {
        0: [(22, 25), (23, 24), (24, 23), (24, 22), (24, 21)],
        1: [(22, 25), (23, 25), (24, 24), (25, 23), (25, 22)],
        2: [(22, 25), (23, 24), (23, 23), (23, 22), (22, 21)],
    }[tail_phase % 3]
    for tx, ty in tail_coords:
        _set(grid, tx, ty + y_off, "F")
        _set(grid, tx + 1, ty + y_off, "O")
        _set(grid, tx, ty - 1 + y_off, "O")


def _grid_to_image(grid: list[list[str]]) -> Image.Image:
    img = Image.new("RGBA", (len(grid[0]), len(grid)), (0, 0, 0, 0))
    px = img.load()
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            px[x, y] = PALETTE.get(ch, (0, 0, 0, 0))
    return img


def _make_idle_frames() -> list[Image.Image]:
    frames = []
    for i, (y_off, tail) in enumerate([(0, 0), (0, 1), (0, 0), (0, 2)]):
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "normal", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=tail)
        frames.append(_grid_to_image(g))
    return frames


def _make_blinking_frames() -> list[Image.Image]:
    frames = []
    for style in ("half_blink", "closed", "half_blink"):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, style)
        _draw_sitting_body(g, tail_phase=0)
        frames.append(_grid_to_image(g))
    return frames


def _make_happy_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        y_off = -1 if i % 2 == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "happy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3)
        # Little heart above head
        hx, hy = 25, 4 + (i % 2)
        for dx, dy in [(0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (1, 2)]:
            _set(g, hx + dx, hy + dy, "H")
        frames.append(_grid_to_image(g))
    return frames


def _make_confused_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, "confused")
        _draw_sitting_body(g, tail_phase=i)
        # Question mark pixel art
        qy = 3 + i
        for x, y in [(26, qy), (27, qy), (28, qy + 1), (27, qy + 2), (27, qy + 4)]:
            _set(g, x, y, "Y")
        frames.append(_grid_to_image(g))
    return frames


def _make_surprised_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        y_off = -1 if i == 0 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "wide", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=2)
        # Exclamation mark
        for y in (3, 4, 5, 7):
            _set(g, 26, y, "H")
        frames.append(_grid_to_image(g))
    return frames


def _make_typing_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, "focused" if i % 2 == 0 else "normal")
        _draw_sitting_body(g, tail_phase=i % 3, paws_raised=1 if i % 2 == 0 else 2)
        # Mini pixel keyboard in front
        _rect(g, 9, 27, 22, 30, "K")
        _rect(g, 10, 28, 21, 29, "G")
        for kx in range(10, 22, 2):
            _set(g, kx, 28, "W")
        frames.append(_grid_to_image(g))
    return frames


def _make_sleeping_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        g = _new_grid()
        breath = 1 if i in (1, 2) else 0
        # Curled sleeping cat lower on canvas
        _rect(g, 7, 19 + breath, 24, 27, "F")
        _rect(g, 8, 18 + breath, 23, 18 + breath, "O")
        _rect(g, 8, 28, 23, 28, "O")
        for y in range(19 + breath, 28):
            _set(g, 6, y, "O")
            _set(g, 25, y, "O")
        # Ears tucked
        for x, y in [(9, 16 + breath), (10, 17 + breath), (14, 16 + breath), (13, 17 + breath)]:
            _set(g, x, y, "O")
        _set(g, 10, 18 + breath, "P")
        # Closed eyes
        _set(g, 10, 22 + breath, "O")
        _set(g, 11, 22 + breath, "O")
        _set(g, 14, 22 + breath, "O")
        _set(g, 15, 22 + breath, "O")
        # Cream belly/paws
        _rect(g, 10, 24, 15, 27, "C")
        # Floating Z
        zx, zy = 24, 12 - i
        for x, y in [(zx, zy), (zx + 1, zy), (zx + 2, zy), (zx + 1, zy + 1), (zx, zy + 2), (zx + 1, zy + 2), (zx + 2, zy + 2)]:
            _set(g, x, y, "B")
        frames.append(_grid_to_image(g))
    return frames


def _make_waking_frames() -> list[Image.Image]:
    frames = []
    for i, style in enumerate(("closed", "half_blink", "normal", "happy")):
        y_off = 2 if i == 0 else (1 if i == 1 else 0)
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, style, y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3)
        frames.append(_grid_to_image(g))
    return frames


def _make_walking_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        y_off = -1 if i % 2 == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "normal", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3, paws_raised=(i % 2) + 1)
        frames.append(_grid_to_image(g))
    return frames


def _make_dragging_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=-1)
        _draw_eyes(g, "wide", y_off=-1)
        _draw_sitting_body(g, y_off=0, tail_phase=i, paws_raised=1 if i == 0 else 2)
        frames.append(_grid_to_image(g))
    return frames


def _make_greeting_frames() -> list[Image.Image]:
    frames = []
    for i in range(3):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, "happy")
        _draw_sitting_body(g, tail_phase=i % 3, paws_raised=3)
        if i % 2 == 0:
            _set(g, 26, 7, "Y")
            _set(g, 25, 8, "Y")
            _set(g, 27, 8, "Y")
            _set(g, 26, 9, "Y")
        frames.append(_grid_to_image(g))
    return frames


def _make_concerned_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, ear_droop=True)
        _draw_eyes(g, "concerned")
        _draw_sitting_body(g, tail_phase=0)
        if i == 1:
            _set(g, 24, 9, "B")
            _set(g, 24, 10, "B")
        frames.append(_grid_to_image(g))
    return frames


def _make_excited_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        y_off = -2 if i % 2 == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "wide" if i % 2 == 0 else "happy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3, paws_raised=1 if i % 2 == 0 else 2)
        frames.append(_grid_to_image(g))
    return frames


def _make_curious_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=0)
        _draw_eyes(g, "curious")
        _draw_sitting_body(g, tail_phase=2 if i == 0 else 0, paws_raised=1 if i == 1 else 0)
        frames.append(_grid_to_image(g))
    return frames


def _make_relaxed_frames() -> list[Image.Image]:
    frames = []
    for i in range(3):
        g = _new_grid()
        _draw_base_head(g, y_off=1 if i == 1 else 0)
        _draw_eyes(g, "happy" if i == 1 else "normal", y_off=1 if i == 1 else 0)
        _draw_sitting_body(g, y_off=1 if i == 1 else 0, tail_phase=i % 2)
        frames.append(_grid_to_image(g))
    return frames


def _make_sleepy_frames() -> list[Image.Image]:
    frames = []
    for i in range(3):
        y_off = 1 if i == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off, ear_droop=True)
        _draw_eyes(g, "sleepy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=0)
        frames.append(_grid_to_image(g))
    return frames


def _make_sad_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=1, ear_droop=True)
        _draw_eyes(g, "sad", y_off=1)
        _draw_sitting_body(g, y_off=1, tail_phase=0)
        frames.append(_grid_to_image(g))
    return frames


def _make_annoyed_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, "angry")
        _draw_sitting_body(g, tail_phase=1 if i == 0 else 2)
        frames.append(_grid_to_image(g))
    return frames


def _make_shy_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=1 if i == 1 else 0)
        _draw_eyes(g, "shy", y_off=1 if i == 1 else 0)
        _draw_sitting_body(g, y_off=1 if i == 1 else 0, tail_phase=i)
        frames.append(_grid_to_image(g))
    return frames


def _make_playful_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        y_off = -1 if i % 2 == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "wink" if i == 2 else "happy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3, paws_raised=(i % 2) + 1)
        frames.append(_grid_to_image(g))
    return frames


def _make_focused_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, "focused")
        _draw_sitting_body(g, tail_phase=0)
        frames.append(_grid_to_image(g))
    return frames


def _make_affectionate_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        y_off = -1 if i % 2 == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "shy" if i % 2 == 0 else "happy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3)
        frames.append(_grid_to_image(g))
    return frames


def _make_wink_frames() -> list[Image.Image]:
    frames = []
    for style in ("wink", "wink", "normal"):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, style)
        _draw_sitting_body(g, tail_phase=1)
        frames.append(_grid_to_image(g))
    return frames


def _make_settling_frames() -> list[Image.Image]:
    frames = []
    for i, y_off in enumerate((1, 2, 0)):
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "happy" if i == 2 else "normal", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=i % 3)
        frames.append(_grid_to_image(g))
    return frames


def _make_stretch_frames() -> list[Image.Image]:
    frames = []
    for i in range(3):
        y_off = -1 if i == 1 else 0
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "closed" if i == 1 else "happy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=2 if i == 1 else 0, paws_raised=3 if i == 1 else 0)
        frames.append(_grid_to_image(g))
    return frames


def _make_tail_overlay_frames(phases: list[int]) -> list[Image.Image]:
    """Generate 32x32 transparent tail-only frames for independent tail animation."""
    frames = []
    tail_map = {
        0: [(22, 25), (23, 24), (24, 23), (24, 22), (24, 21)],
        1: [(22, 25), (23, 25), (24, 24), (25, 23), (25, 22)],
        2: [(22, 25), (23, 24), (23, 23), (23, 22), (22, 21)],
        3: [(22, 26), (23, 26), (24, 26), (25, 25)],
    }
    for p in phases:
        g = _new_grid()
        for tx, ty in tail_map.get(p, tail_map[0]):
            _set(g, tx, ty, "F")
            _set(g, tx + 1, ty, "O")
            _set(g, tx, ty - 1, "O")
        frames.append(_grid_to_image(g))
    return frames


def _make_effect_sprites(effects_dir: Path) -> None:
    """Generate minimal 10x10 pixel effect sprites."""
    effects_dir.mkdir(parents=True, exist_ok=True)
    # Heart
    for idx, dy in enumerate((0, -1)):
        g = _new_grid(10, 10)
        for x, y in [(2, 3+dy), (3, 3+dy), (6, 3+dy), (7, 3+dy), (1, 4+dy), (4, 4+dy), (5, 4+dy), (8, 4+dy), (2, 5+dy), (7, 5+dy), (3, 6+dy), (6, 6+dy), (4, 7+dy), (5, 7+dy)]:
            _set(g, x, y, "H")
        for x, y in [(2, 4+dy), (3, 4+dy), (6, 4+dy), (7, 4+dy), (3, 5+dy), (4, 5+dy), (5, 5+dy), (6, 5+dy), (4, 6+dy), (5, 6+dy)]:
            _set(g, x, y, "P")
        _grid_to_image(g).save(effects_dir / f"heart_{idx}.png", format="PNG")

    # Star
    for idx in range(2):
        g = _new_grid(10, 10)
        coords = [(4, 1), (4, 2), (4, 3), (4, 4), (4, 5), (4, 6), (2, 4), (3, 4), (5, 4), (6, 4)] if idx == 0 else [(4, 2), (4, 3), (4, 4), (4, 5), (3, 3), (5, 3), (3, 5), (5, 5)]
        for x, y in coords:
            _set(g, x, y, "Y")
        _grid_to_image(g).save(effects_dir / f"star_{idx}.png", format="PNG")

    # Question mark
    for idx, dy in enumerate((0, -1)):
        g = _new_grid(10, 10)
        for x, y in [(3, 2+dy), (4, 2+dy), (5, 2+dy), (6, 3+dy), (5, 4+dy), (4, 5+dy), (4, 7+dy)]:
            _set(g, x, y, "Y")
        _grid_to_image(g).save(effects_dir / f"question_{idx}.png", format="PNG")

    # Exclamation
    for idx, dy in enumerate((0, -1)):
        g = _new_grid(10, 10)
        for y in (2+dy, 3+dy, 4+dy, 5+dy, 7+dy):
            _set(g, 4, y, "H")
            _set(g, 5, y, "H")
        _grid_to_image(g).save(effects_dir / f"exclamation_{idx}.png", format="PNG")

    # Zzz
    for idx, dy in enumerate((0, -1)):
        g = _new_grid(10, 10)
        for x, y in [(3, 3+dy), (4, 3+dy), (5, 3+dy), (4, 4+dy), (3, 5+dy), (4, 5+dy), (5, 5+dy)]:
            _set(g, x, y, "B")
        _grid_to_image(g).save(effects_dir / f"zzz_{idx}.png", format="PNG")

    # Spark
    for idx in range(2):
        g = _new_grid(10, 10)
        pts = [(4, 2), (4, 6), (2, 4), (6, 4)] if idx == 0 else [(3, 3), (5, 3), (3, 5), (5, 5)]
        for x, y in pts:
            _set(g, x, y, "W")
        _grid_to_image(g).save(effects_dir / f"spark_{idx}.png", format="PNG")

    # Dust puff
    for idx in range(2):
        g = _new_grid(10, 10)
        pts = [(3, 6), (4, 5), (5, 5), (6, 6), (4, 6), (5, 6)] if idx == 0 else [(2, 5), (3, 4), (6, 4), (7, 5), (4, 5), (5, 5)]
        for x, y in pts:
            _set(g, x, y, "G")
        _grid_to_image(g).save(effects_dir / f"dust_{idx}.png", format="PNG")

    # Lightning bolt (charging milestone)
    for idx in range(2):
        g = _new_grid(10, 10)
        pts = [(5, 1), (4, 2), (3, 3), (4, 4), (5, 4), (4, 5), (3, 6), (4, 7), (3, 8)]
        for x, y in pts:
            _set(g, x, y, "Y" if idx == 0 else "W")
        _grid_to_image(g).save(effects_dir / f"bolt_{idx}.png", format="PNG")

    # Steaming chai cup (Chai break)
    for idx in range(2):
        g = _new_grid(10, 10)
        # Cup body + rim + handle
        _rect(g, 2, 5, 6, 8, "W")
        _rect(g, 3, 6, 5, 7, "F")
        _set(g, 7, 6, "O")
        _set(g, 7, 7, "O")
        _rect(g, 2, 9, 6, 9, "O")
        # Rising steam
        steam_x = 3 if idx == 0 else 4
        for sy in (2, 3):
            _set(g, steam_x, sy, "W")
            _set(g, steam_x + 2, sy - 1 if idx == 1 else sy, "G")
        _grid_to_image(g).save(effects_dir / f"chai_{idx}.png", format="PNG")

    # Festive diamond kite (Uttarayan)
    for idx in range(2):
        g = _new_grid(10, 10)
        dx = 0 if idx == 0 else 1
        for x, y in [(4 + dx, 1), (3 + dx, 2), (5 + dx, 2), (2 + dx, 3), (6 + dx, 3), (3 + dx, 4), (5 + dx, 4), (4 + dx, 5)]:
            _set(g, x, y, "H")
        for x, y in [(4 + dx, 2), (3 + dx, 3), (4 + dx, 3), (5 + dx, 3), (4 + dx, 4)]:
            _set(g, x, y, "Y")
        # Kite tail
        _set(g, 4, 6, "B")
        _set(g, 5 - idx, 7, "B")
        _set(g, 4 + idx, 8, "B")
        _grid_to_image(g).save(effects_dir / f"kite_{idx}.png", format="PNG")


def _make_grooming_frames() -> list[Image.Image]:
    frames = []
    for i in range(4):
        g = _new_grid()
        _draw_base_head(g, y_off=1 if i % 2 == 1 else 0)
        _draw_eyes(g, "closed", y_off=1 if i % 2 == 1 else 0)
        _draw_sitting_body(g, y_off=0, tail_phase=i % 2, paws_raised=1 if i % 2 == 1 else 0)
        frames.append(_grid_to_image(g))
    return frames


def _make_pounce_frames() -> list[Image.Image]:
    frames = []
    for i, y_off in enumerate((2, -2, -1)):
        g = _new_grid()
        _draw_base_head(g, y_off=y_off)
        _draw_eyes(g, "wide" if i == 1 else "happy", y_off=y_off)
        _draw_sitting_body(g, y_off=y_off, tail_phase=2, paws_raised=3 if i == 1 else 0)
        frames.append(_grid_to_image(g))
    return frames


def _make_peek_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=1)
        _draw_eyes(g, "curious", y_off=1)
        _draw_sitting_body(g, y_off=2, tail_phase=i, paws_raised=1)
        frames.append(_grid_to_image(g))
    return frames


def _make_yawn_frames() -> list[Image.Image]:
    frames = []
    for i, style in enumerate(("sleepy", "closed", "sleepy")):
        g = _new_grid()
        _draw_base_head(g, y_off=0, ear_droop=True)
        _draw_eyes(g, style)
        if i == 1:
            _rect(g, 15, 14, 16, 15, "P")
        _draw_sitting_body(g, tail_phase=0)
        frames.append(_grid_to_image(g))
    return frames


def _make_skid_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=0, ear_droop=True)
        _draw_eyes(g, "wide" if i == 0 else "confused")
        _draw_sitting_body(g, tail_phase=2, paws_raised=1)
        frames.append(_grid_to_image(g))
    return frames


def _make_dizzy_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=0)
        _draw_eyes(g, "confused" if i == 0 else "wide")
        _draw_sitting_body(g, tail_phase=i, paws_raised=1 if i == 0 else 2)
        _set(g, 15 + i, 4, "Y")
        _set(g, 17 - i, 4, "Y")
        frames.append(_grid_to_image(g))
    return frames


def _make_snip_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g)
        _draw_eyes(g, "focused")
        _draw_sitting_body(g, tail_phase=1, paws_raised=1 if i == 0 else 2)
        frames.append(_grid_to_image(g))
    return frames


def _make_drop_frames() -> list[Image.Image]:
    frames = []
    for i in range(2):
        g = _new_grid()
        _draw_base_head(g, y_off=i)
        _draw_eyes(g, "happy")
        _draw_sitting_body(g, y_off=i, tail_phase=2, paws_raised=3 if i == 0 else 0)
        frames.append(_grid_to_image(g))
    return frames


ANIMATION_SPECS: dict[str, dict] = {
    "idle": {"interval_ms": 420, "loop": True, "frames": _make_idle_frames},
    "blinking": {"interval_ms": 140, "loop": False, "frames": _make_blinking_frames},
    "happy": {"interval_ms": 220, "loop": True, "frames": _make_happy_frames},
    "confused": {"interval_ms": 380, "loop": True, "frames": _make_confused_frames},
    "surprised": {"interval_ms": 240, "loop": False, "frames": _make_surprised_frames},
    "typing": {"interval_ms": 140, "loop": True, "frames": _make_typing_frames},
    "sleeping": {"interval_ms": 550, "loop": True, "frames": _make_sleeping_frames},
    "waking": {"interval_ms": 260, "loop": False, "frames": _make_waking_frames},
    "walking": {"interval_ms": 200, "loop": True, "frames": _make_walking_frames},
    "dragging": {"interval_ms": 200, "loop": True, "frames": _make_dragging_frames},
    "greeting": {"interval_ms": 240, "loop": True, "frames": _make_greeting_frames},
    "concerned": {"interval_ms": 450, "loop": True, "frames": _make_concerned_frames},
    # Phase 2
    "excited": {"interval_ms": 150, "loop": True, "frames": _make_excited_frames},
    "curious": {"interval_ms": 340, "loop": True, "frames": _make_curious_frames},
    "relaxed": {"interval_ms": 450, "loop": True, "frames": _make_relaxed_frames},
    "sleepy": {"interval_ms": 500, "loop": True, "frames": _make_sleepy_frames},
    "sad": {"interval_ms": 520, "loop": True, "frames": _make_sad_frames},
    "annoyed": {"interval_ms": 280, "loop": True, "frames": _make_annoyed_frames},
    "shy": {"interval_ms": 360, "loop": True, "frames": _make_shy_frames},
    "playful": {"interval_ms": 180, "loop": True, "frames": _make_playful_frames},
    "focused": {"interval_ms": 400, "loop": True, "frames": _make_focused_frames},
    "affectionate": {"interval_ms": 240, "loop": True, "frames": _make_affectionate_frames},
    "wink": {"interval_ms": 220, "loop": False, "frames": _make_wink_frames},
    "settling": {"interval_ms": 140, "loop": False, "frames": _make_settling_frames},
    "stretch": {"interval_ms": 280, "loop": False, "frames": _make_stretch_frames},
    "grooming": {"interval_ms": 260, "loop": True, "frames": _make_grooming_frames},
    "pounce": {"interval_ms": 140, "loop": False, "frames": _make_pounce_frames},
    "peek": {"interval_ms": 340, "loop": True, "frames": _make_peek_frames},
    "yawn": {"interval_ms": 320, "loop": False, "frames": _make_yawn_frames},
    "skid": {"interval_ms": 150, "loop": True, "frames": _make_skid_frames},
    "dizzy": {"interval_ms": 200, "loop": True, "frames": _make_dizzy_frames},
    "snip": {"interval_ms": 160, "loop": False, "frames": _make_snip_frames},
    "drop": {"interval_ms": 180, "loop": False, "frames": _make_drop_frames},
}

TAIL_SPECS: dict[str, dict] = {
    "relaxed": {"interval_ms": 450, "phases": [0, 1, 0, 2]},
    "happy": {"interval_ms": 200, "phases": [0, 1, 2, 1]},
    "excited": {"interval_ms": 120, "phases": [1, 2, 0, 2]},
    "annoyed": {"interval_ms": 160, "phases": [1, 0, 1, 2]},
    "sleepy": {"interval_ms": 650, "phases": [3, 0]},
    "curious": {"interval_ms": 320, "phases": [2, 0, 2]},
}


def generate_all_assets(assets_root: Path) -> None:
    """Generate all sprite PNGs, tray icons, and animations.json."""
    sprites_dir = assets_root / "sprites"
    icons_dir = assets_root / "icons"
    sprites_dir.mkdir(parents=True, exist_ok=True)
    icons_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict] = {}
    for name, spec in ANIMATION_SPECS.items():
        frames = spec["frames"]()
        frame_files: list[str] = []
        for idx, img in enumerate(frames):
            filename = f"{name}_{idx}.png"
            img.save(sprites_dir / filename, format="PNG")
            frame_files.append(filename)
        manifest[name] = {
            "interval_ms": spec["interval_ms"],
            "loop": spec["loop"],
            "frames": frame_files,
        }

    (assets_root / "animations.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )

    # Independent tail sprites
    tail_dir = sprites_dir / "tail"
    tail_dir.mkdir(parents=True, exist_ok=True)
    tail_manifest: dict[str, dict] = {}
    for tname, tspec in TAIL_SPECS.items():
        tframes = _make_tail_overlay_frames(tspec["phases"])
        tfiles: list[str] = []
        for idx, img in enumerate(tframes):
            fname = f"tail_{tname}_{idx}.png"
            img.save(tail_dir / fname, format="PNG")
            tfiles.append(fname)
        tail_manifest[tname] = {"interval_ms": tspec["interval_ms"], "frames": tfiles}

    (tail_dir / "tail.json").write_text(
        json.dumps(tail_manifest, indent=2),
        encoding="utf-8",
    )

    # Pixel effects
    _make_effect_sprites(assets_root / "effects")

    # Tray icons (upscaled 64x64 crisp nearest-neighbor from idle_0 and sleeping_0)
    idle_img = Image.open(sprites_dir / "idle_0.png").resize((64, 64), Image.Resampling.NEAREST)
    idle_img.save(icons_dir / "tray_active.png", format="PNG")

    sleep_img = Image.open(sprites_dir / "sleeping_0.png").resize((64, 64), Image.Resampling.NEAREST)
    sleep_img.save(icons_dir / "tray_sleeping.png", format="PNG")


if __name__ == "__main__":
    generate_all_assets(Path(__file__).resolve().parent)
