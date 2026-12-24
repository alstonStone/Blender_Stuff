#!/usr/bin/env python3
"""
SPRITE GIF MAKER
Turns sprite sheets (or folders of frames) into an Instagram-ready square GIF + MP4.
Works with sheets from Studio Tools (up to 64 directions). They carry their layout inside the PNG, so you can move and rename them.
Compass layouts place every direction at its real compass position, as still pictures. A bigger copy in the middle
plays the animation and turns, while the ring highlights the direction it shows.

RUN (Windows and Linux)
    pip install pillow imageio-ffmpeg        (Linux may also need:  sudo apt install python3-tk)
    python sprite_gif_maker.py               (Windows: py sprite_gif_maker.py)

The MP4 is encoded with the ffmpeg that imageio-ffmpeg downloads, or a system ffmpeg if present.
Older sheets still need their *_sprite_data.json file beside them. Without it, type the number of directions and frames.
"""
from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PIL import Image

APP_NAME = "Sprite GIF Maker"
IMG_EXT = {".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".jpg", ".jpeg"}
DIRS = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
DIRS16 = ["S", "SSE", "SE", "ESE", "E", "ENE", "NE", "NNE",
          "N", "NNW", "NW", "WNW", "W", "WSW", "SW", "SSW"]
# Sprite Studio frame files end in _<direction>_<frame>: compass names, or degrees like "011.25"
DIR_RE = re.compile(r"_(SSE|ESE|ENE|NNE|NNW|WNW|WSW|SSW|SE|SW|NE|NW|S|E|N|W|\d{3}\.\d{2})_(\d+)$", re.I)
DEFAULT_BG = (38, 42, 54)


# =============================================================================
#  CORE (no window code below this line until the "WINDOW" section)
# =============================================================================
def natural_key(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(text))]


def safe_name(text):
    return re.sub(r"[^\w .\-]+", "_", text).strip(" _") or "sprite"


def even(n):
    return max(2, int(n) // 2 * 2)


def direction_angle(name):
    """Degrees from S toward E for a direction name ("S", "ENE", "011.25"), or None."""
    n = str(name).strip().upper().rstrip("°")
    if n in DIRS16:
        return DIRS16.index(n) * 22.5
    try:
        return float(n) % 360.0
    except ValueError:
        return None


def pretty_direction(name):
    """Label text: compass names stay, degree names become e.g. 11.25°."""
    n = str(name)
    try:
        return f"{float(n):g}°"
    except ValueError:
        return n


def load_rgba(path):
    with Image.open(path) as im:
        return im.convert("RGBA")


def read_meta(folder):
    """Finds a Sprite Studio *_sprite_data.json in a folder or its parent."""
    for d in (folder, folder.parent):
        for f in sorted(d.glob("*_sprite_data.json")):
            try:
                with open(f, encoding="utf-8") as fh:
                    return json.load(fh)
            except (OSError, ValueError):
                pass
    return None


def guess_grid(img):
    """Guesses (columns, rows) of cells by looking for empty lines between them."""
    xs, ys = img.getchannel("A").getprojection()

    def best(profile, limit):
        length, found = len(profile), 1
        for n in range(2, limit + 1):
            size = length // n
            if size < 4:
                break
            if length % n == 0 and all(not profile[i * size - 1] and not profile[i * size]
                                       for i in range(1, n)):
                found = n
        return found

    return best(xs, 256), best(ys, 256)


def filled_cells(img, cols, rows):
    """How many cells are used, counting up to the last one that isn't empty."""
    w, h = img.width // cols, img.height // rows
    alpha = img.getchannel("A")
    for i in range(cols * rows - 1, -1, -1):
        r, c = divmod(i, cols)
        if alpha.crop((c * w, r * h, (c + 1) * w, (r + 1) * h)).getbbox():
            return i + 1
    return 1


def find_grid(img, cells):
    """The (columns, rows) that hold this many cells and cut through the fewest visible pixels."""
    alpha = img.getchannel("A")
    best = None
    for cols in range(1, cells + 1):
        rows = -(-cells // cols)
        if img.width % cols or img.height % rows:
            continue
        w, h, hit = img.width // cols, img.height // rows, 0
        for c in range(1, cols):
            hit += sum(1 for v in alpha.crop((c * w - 1, 0, c * w + 1, img.height)).getdata() if v)
        for r in range(1, rows):
            hit += sum(1 for v in alpha.crop((0, r * h - 1, img.width, r * h + 1)).getdata() if v)
        key = (hit / (img.width * rows + img.height * cols), cols * rows - cells, abs(math.log(w / h)))
        if best is None or key < best[0]:
            best = (key, (cols, rows))
    return best[1] if best else (cells, 1)


def names_for(count):
    """Direction names for sheets that don't say."""
    if count == 2:
        return ["right", "left"]
    if count in (4, 8, 16):
        return DIRS16[::16 // count]
    if count > 16:
        return [f"{i * 360.0 / count:06.2f}" for i in range(count)]
    return []


class Source:
    """One sprite sheet or one folder of frames."""

    def __init__(self, name, kind, path):
        self.name, self.kind, self.path = name, kind, path
        self.image = None          # sheets
        self.cols = self.rows = 1  # frames per animation, directions
        self.grid = (1, 1)         # cells across and down the whole sheet
        self.fps = 12.0
        self.row_names = []
        self.angles = None         # degrees from S toward E for each direction (None = unknown)
        self.blocks = 1            # Sprite Studio 2.3: directions split into side-by-side blocks
        self.rows_per_block = 1
        self.seqs = []             # frame folders: [(label, [frames])]
        self.note = ""
        self.picked = None         # set of row numbers ticked for combined output (None = all)

    def picked_rows(self):
        total = len(self.labels())
        return list(range(total)) if self.picked is None else sorted(p for p in self.picked if p < total)

    def labels(self):
        if self.kind == "frames":
            return [label for label, _ in self.seqs]
        names = self.row_names if len(self.row_names) == self.rows else names_for(self.rows)
        return [pretty_direction(n) for n in names] or [f"Direction {r + 1}" for r in range(self.rows)]

    def set_layout(self, frames, directions):
        """New numbers typed by the person. Finds the cells that fit them."""
        self.cols, self.rows = frames, directions
        need = frames * directions
        if self.grid[0] * self.grid[1] < need or filled_cells(self.image, *self.grid) > need:
            old, self.grid = self.grid, find_grid(self.image, need)
            if self.grid[0] * self.grid[1] < need:
                self.grid = old

    def cell(self, direction, frame):
        """The box of one picture on the sheet. Sheets are in reading order: every frame of a direction, then the next direction."""
        cols, rows = self.grid
        w, h = self.image.width // max(1, cols), self.image.height // max(1, rows)
        if self.blocks > 1:                                         # Sprite Studio 2.3: directions in side-by-side blocks
            b, r = divmod(direction, self.rows_per_block)
            c = b * self.cols + frame
        else:
            r, c = divmod(direction * self.cols + frame, cols)
        return c * w, r * h, (c + 1) * w, (r + 1) * h

    def direction_angles(self):
        """Degrees for every direction: from the sheet, from the names, or evenly spread."""
        n = len(self.labels())
        if self.angles and len(self.angles) == n:
            return list(self.angles)
        if self.kind == "frames":
            named = [direction_angle(label) for label in self.labels()]
        else:
            named = [direction_angle(r) for r in self.row_names] if len(self.row_names) == n else []
        if named and all(a is not None for a in named):
            return named
        return [90.0, 270.0] if n == 2 else [i * 360.0 / max(1, n) for i in range(n)]

    def frames(self, index):
        if self.kind == "frames":
            return self.seqs[index][1] if index < len(self.seqs) else []
        if index >= self.rows:
            return []
        out = [self.image.crop(self.cell(index, c)) for c in range(self.cols)]
        while len(out) > 1 and out[-1].getchannel("A").getbbox() is None:
            out.pop()                                  # drop empty cells at the end of an animation
        return out

    def summary(self):
        n = len(self.labels())
        if self.kind == "frames":
            return f"{self.name}  ({n} sequence{'s' if n != 1 else ''}, folder)"
        return f"{self.name}  ({self.rows} direction{'s' if self.rows != 1 else ''}, " + (f"{self.cols} frames each)" if self.cols > 1 else "still)")


def read_inside(path):
    """The layout that Studio Tools 3.2 and later write inside each PNG."""
    try:
        with Image.open(path) as im:
            d = json.loads(im.info["Studio Tools"])
            cols, rows = int(d["columns"]), im.height // int(d["frame_height"])
            return d if im.width // int(d["frame_width"]) == cols and cols * rows >= d["frames"] * d["directions"] else None
    except (KeyError, ValueError, TypeError, OSError, ZeroDivisionError):
        return None


def read_beside(path):
    """The same facts from the *_sprite_data.json file next to the sheet, or None."""
    meta = read_meta(path.parent)
    for info in (meta or {}).get("animations", {}).values():
        pages = info.get("pages") or [{"sheet": info.get("sheet"), "first_direction": 0, "direction_count": meta.get("directions"),
                                       "hframes": info.get("hframes"), "vframes": info.get("vframes")}]
        lists = [[p.get("sheet") for p in pages]] + list((info.get("team_sheets") or {}).values()) + [info.get("normal_sheets") or []]
        for names in lists:
            if path.name in names:
                p, blocks = pages[names.index(path.name)], int(info.get("direction_blocks", 1))
                first, count = int(p.get("first_direction") or 0), int(p.get("direction_count") or info.get("rows", 1))
                frames = int(info["frames"])
                rpb = int(info.get("rows_per_block", count))
                cols = p.get("hframes") or frames * int(info.get("directions_per_row", 1)) * blocks
                per = max(1, int(cols) // frames)
                rows = p.get("vframes") or (rpb if blocks > 1 else -(-count // per))
                return {"frames": frames, "directions": count, "columns": int(cols), "rows": int(rows), "fps": float(info.get("fps", 12)),
                        "direction_names": (meta.get("directions_row_order") or [])[first:first + count],
                        "direction_angles": (meta.get("direction_angles_degrees") or [])[first:first + count], "blocks": blocks, "rpb": rpb}
    return None


def load_sheet(path):
    path = Path(path)
    src = Source(re.sub(r"_sheet$", "", path.stem), "sheet", path)
    src.image = load_rgba(path)
    d = read_inside(path)
    where = "inside the picture"
    if d is None:
        d, where = read_beside(path), "from the data file beside the sheet"
    if d:
        src.cols, src.rows = int(d["frames"]), int(d["directions"])
        src.grid = (int(d["columns"]), int(d.get("rows") or src.image.height // int(d["frame_height"])))
        src.fps, src.row_names = float(d.get("fps", 12)), list(d.get("direction_names", []))
        src.angles = [float(a) for a in d.get("direction_angles", [])] or None
        src.blocks, src.rows_per_block = d.get("blocks", 1), d.get("rpb", 1)
        src.note = f"The layout was read {where}."
    else:
        src.grid = guess_grid(src.image)
        still = re.search(r"static[ _-]*pose", path.stem, re.I)
        src.cols, src.rows = (1, filled_cells(src.image, *src.grid)) if still else src.grid
        src.note = ("This sheet doesn't say how it is laid out. " + ("Its name says it is a still pose, so every picture is a direction. " if still else "")
                    + "Check the two numbers above.")
    return src


def _same_size(frames):
    if not frames:
        return frames
    w, h = max(f.width for f in frames), max(f.height for f in frames)
    if all(f.size == (w, h) for f in frames):
        return frames
    out = []
    for f in frames:
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        canvas.paste(f, ((w - f.width) // 2, (h - f.height) // 2))
        out.append(canvas)
    return out


def load_frames_folder(folder):
    folder = Path(folder)
    files = sorted((p for p in folder.iterdir() if p.suffix.lower() in IMG_EXT and not p.name.startswith(".")),
                   key=lambda p: natural_key(p.name))
    if not files:
        raise ValueError("That folder has no images in it.")
    src = Source(folder.name, "frames", folder)
    groups = {}
    if all(DIR_RE.search(p.stem) for p in files):       # Sprite Studio frames: ..._SE_003.png
        for p in files:
            groups.setdefault(DIR_RE.search(p.stem).group(1).upper(), []).append(p)
        order = sorted(groups, key=lambda d: direction_angle(d) or 0.0)
    else:
        groups["All frames"] = files
        order = ["All frames"]
    for key in order:
        src.seqs.append((pretty_direction(key), _same_size([load_rgba(p) for p in groups[key]])))
    if len(order) > 1:
        src.angles = [direction_angle(k) or 0.0 for k in order]
    meta = read_meta(folder)
    if meta and folder.name in meta.get("animations", {}):
        src.fps = float(meta["animations"][folder.name].get("fps", 12))
    src.note = f"{len(files)} images loaded. Each image is one frame."
    return src


def find_sheets(folder):
    folder = Path(folder)
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXT]
    if not files:
        files = [p for p in folder.rglob("*_sheet.png")] or \
                [p for p in folder.rglob("*") if p.suffix.lower() in IMG_EXT]
    return sorted(files, key=lambda p: natural_key(str(p)))


def find_ffmpeg():
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


# ---------------------------------------------------------------- combining directions
def ring_size(total):
    """Side of the square ring of cells used by the compass: odd, with at least `total` cells
    around it (8 -> 3 x 3, 16 -> 5 x 5, 32 -> 9 x 9, 64 -> 17 x 17)."""
    k = 3
    while 4 * (k - 1) < total:
        k += 2
    return k


def ring_cells(k):
    """Cells around a k x k square, starting at bottom-middle (S) and going toward the right (E),
    up the right side, across the top (N), down the left side (W) and back."""
    m, last = (k - 1) // 2, k - 1
    cells = [(x, last) for x in range(m, last)]                  # bottom, middle -> right corner
    cells += [(last, y) for y in range(last, 0, -1)]              # right side, going up
    cells += [(x, 0) for x in range(last, 0, -1)]                 # top, going left
    cells += [(0, y) for y in range(0, last)]                     # left side, going down
    cells += [(x, last) for x in range(0, m)]                     # bottom, left corner -> middle
    return cells


def compass_positions(angles, total):
    """Grid cell for each direction angle (degrees from S toward E) on the compass ring."""
    k = ring_size(total)
    cells = ring_cells(k)
    n = len(cells)
    return k, [cells[int(round((a % 360.0) / 360.0 * n)) % n] for a in angles]



def _fit_cell(frame, cw, ch):
    if frame.size == (cw, ch):
        return frame
    cell = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    cell.paste(frame, ((cw - frame.width) // 2, (ch - frame.height) // 2))
    return cell


def best_columns(count, cw, ch):
    """Number of columns that lets a grid of cells be drawn biggest inside a square."""
    best, best_cols = 0.0, 1
    for cols in range(1, count + 1):
        scale = min(1 / (cols * cw), 1 / (math.ceil(count / cols) * ch))
        if scale > best + 1e-12:
            best, best_cols = scale, cols
    return best_cols


def _shrink_all(pairs, factor):
    """Scale every frame down by factor (keeps memory small for 32/64-direction pictures)."""
    out = []
    for seq, name in pairs:
        out.append(([f.resize((max(1, round(f.width * factor)), max(1, round(f.height * factor))),
                              Image.LANCZOS) for f in seq], name))
    return out


def _content_box(seq, cw, ch):
    """Box around the visible pixels of a direction's frames (all frames together), in cell pixels."""
    box = None
    for f in seq:
        b = _fit_cell(f, cw, ch).getchannel("A").getbbox()
        if b:
            box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    return box or (cw // 2, ch // 2, cw // 2 + 1, ch // 2 + 1)


def circle_radius(rel, dirs, gap):
    """Smallest ring radius at which no two sprites' visible boxes touch.
    rel: boxes around each sprite's pin (x0, y0, x1, y1); dirs: unit vectors from the centre."""
    if len(rel) < 2:
        return 0.0

    def clash(R):
        rs = [(R * dx + r[0] - gap / 2, R * dy + r[1] - gap / 2, R * dx + r[2] + gap / 2, R * dy + r[3] + gap / 2)
              for (dx, dy), r in zip(dirs, rel)]
        for i in range(len(rs)):
            a = rs[i]
            for b in rs[i + 1:]:
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    return True
        return False

    hi = max(max(r[2] - r[0], r[3] - r[1]) for r in rel) or 1.0
    while clash(hi):
        hi *= 1.6
    lo = 0.0
    for _ in range(28):                                   # shrink as far as possible while nothing touches
        mid = (lo + hi) / 2
        if clash(mid):
            lo = mid
        else:
            hi = mid
    return hi


def _short_degrees(name, count):
    """With many directions, whole degrees keep the names from crowding the ring."""
    if count <= 16:
        return name
    try:
        return f"{round(float(str(name).rstrip('°'))) % 360}°"
    except ValueError:
        return name


def _dimmed(img, amount):
    out = img.copy()
    out.putalpha(img.getchannel("A").point(lambda v: int(v * amount)))
    return out


def turning(pairs):
    """What the middle sprite does: [(direction, frame)]. It plays each direction once and then turns to the next.
    With many directions, or nothing to play, it turns one step per frame, which looks like a smooth spin."""
    n, length = len(pairs), max(len(seq) for seq, _ in pairs)
    if length > 1 and n <= 16 and n * length <= 240:
        return [(d, f) for d in range(n) for f in range(length)]
    count = min(n * length // math.gcd(n, length), 720)
    return [(i % n, i) for i in range(count)]


def _middle(full, rel, zoom):
    """The big copy in the middle, for every direction and frame, made from the full-detail pictures so it stays sharp."""
    def draw(canvas, c, direction, frame):
        f, r = full[direction][frame % len(full[direction])], rel[direction]
        size = (max(1, int(round(f.width * zoom))), max(1, int(round(f.height * zoom))))
        big = f.resize(size, Image.NEAREST if zoom >= 1 else Image.LANCZOS)
        canvas.alpha_composite(big, (max(0, int(round(c + r[0] * zoom))), max(0, int(round(c + r[1] * zoom)))))
    return draw


def _ring(cells, places, size, middle, steps):
    """The outside ring is one still picture for each direction. Only the highlight moves, to the direction the middle shows."""
    still = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dim = [_dimmed(f, 0.38) for f in cells] if middle else cells
    for f, at in zip(dim, places):
        still.alpha_composite(f, at)
    if not middle:
        return [still]
    frames, lit = [], {}
    for d, f in steps:
        if d not in lit:                                    # redraw the ring with this direction at full strength
            base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            for k, at in enumerate(places):
                base.alpha_composite(cells[k] if k == d else dim[k], at)
            lit[d] = base
        canvas = lit[d].copy()
        middle(canvas, size / 2, d, f)
        frames.append(canvas)
    return frames


def _combine_circle(pairs, angles, cw, ch, show_names, max_px):
    """Directions on the tightest ring that keeps them apart, around a bigger copy that plays and turns."""
    n = len(pairs)
    boxes = [_content_box(seq, cw, ch) for seq, _ in pairs]
    dirs = [(math.sin(math.radians(a)), math.cos(math.radians(a))) for a in angles]   # S down, E right
    size_ref = max(max(b[2] - b[0], b[3] - b[1]) for b in boxes)
    gap = max(2.0, size_ref * 0.06)
    rel = [(b[0] - cw / 2, b[1] - ch / 2, b[2] - cw / 2, b[3] - ch / 2) for b in boxes]
    reach = max(max(abs(v) for v in r) for r in rel)
    R = max(circle_radius(rel, dirs, gap), reach * 3.3 + gap)          # always leaves room for a middle twice the size
    label_px = 0.0
    if show_names:
        arc = 2 * math.pi * max(R, 1.0) / max(n, 1)
        label_px = max(6.0, min(size_ref * 0.22, arc / 3.8))
    half = 0.0
    for (dx, dy), r in zip(dirs, rel):
        half = max(half, abs(R * dx + r[0]), abs(R * dx + r[2]), abs(R * dy + r[1]), abs(R * dy + r[3]))
    half += label_px * 2.2 + gap
    size = max(2, int(math.ceil(2 * half)))
    full, full_rel, steps = [[_fit_cell(f, cw, ch).crop(b) for f in seq] for (seq, _), b in zip(pairs, boxes)], list(rel), turning(pairs)
    factor = 1.0
    if max_px and size > max_px:                       # far bigger than the video: shrink first
        factor = max_px / size
        pairs = _shrink_all([(seq[:1], name) for seq, name in pairs], factor)
        cw = max(f.width for s, _ in pairs for f in s)
        ch = max(f.height for s, _ in pairs for f in s)
        boxes = [_content_box(seq, cw, ch) for seq, _ in pairs]
        rel = [(b[0] - cw / 2, b[1] - ch / 2, b[2] - cw / 2, b[3] - ch / 2) for b in boxes]
        R, label_px, size = R * factor, label_px * factor, max(2, int(math.ceil(size * factor)))
    c = size / 2.0
    inner = R - max(max(abs(v) for v in r) for r in rel) - gap * factor
    zoom = 0.9 * inner / max(max(abs(v) for v in r) for r in full_rel)
    if zoom >= 1:
        zoom = float(int(zoom))                        # whole-number zoom keeps pixels square
    cells = [_fit_cell(seq[0], cw, ch).crop(b) for (seq, _), b in zip(pairs, boxes)]
    places = [(int(round(c + R * dx + r[0])), int(round(c + R * dy + r[1]))) for (dx, dy), r in zip(dirs, rel)]
    frames = _ring(cells, places, size, _middle(full, full_rel, zoom), steps)
    tags = None
    if show_names:
        tags = []
        for (dx, dy), r, (_, name) in zip(dirs, rel, pairs):
            out = max(cx * dx + cy * dy for cx in (r[0], r[2]) for cy in (r[1], r[3]))
            d = R + out + label_px * 0.9
            tags.append((_short_degrees(name, n), (c + d * dx) / size, (c + d * dy) / size, label_px / (0.16 * size), "mm"))
    return frames, [tags] * len(frames)


def _combine_square(pairs, angles, total, cw, ch, show_names, max_px):
    """Directions in the outer cells of a square, around a bigger copy that plays and turns."""
    k, pos = compass_positions(angles, total)
    boxes = [_content_box(seq, cw, ch) for seq, _ in pairs]
    full = [[_fit_cell(f, cw, ch).crop(b) for f in seq] for (seq, _), b in zip(pairs, boxes)]
    rel = [(b[0] - cw / 2, b[1] - ch / 2, b[2] - cw / 2, b[3] - ch / 2) for b in boxes]
    steps, side = turning(pairs), max(cw, ch)
    if max_px and k * side > max_px:                   # far bigger than the video: shrink first
        pairs = _shrink_all([(seq[:1], name) for seq, name in pairs], max_px / (k * side))
        cw = max(f.width for s, _ in pairs for f in s)
        ch = max(f.height for s, _ in pairs for f in s)
        side = max(cw, ch)
    size = k * side
    zoom = 0.9 * (k - 2) * side / 2 / max(max(abs(v) for v in r) for r in rel)
    if zoom >= 1:
        zoom = float(int(zoom))
    cells = [_fit_cell(seq[0], cw, ch) for seq, _ in pairs]
    places = [(x * side + (side - cw) // 2, y * side + (side - ch) // 2) for x, y in pos]
    frames = _ring(cells, places, size, _middle(full, rel, zoom), steps)
    tags = [(_short_degrees(name, len(pairs)), (x + 0.5) / k, (y + 1) / k, 1 / k) for (_, name), (x, y) in zip(pairs, pos)] if show_names else None
    return frames, [tags] * len(frames)


def combine(seqs, names, mode, layout, show_names, angles=None, total=None, max_px=None):
    """Merges several direction animations into one.
    mode "grid": all at once in one picture.  mode "sequence": one after another.
    angles/total: each direction's angle and how many directions the sprite has (compass layout).
    Returns (frames, labels) where labels[i] is a list of (text, x, y, cell height) fractions or None."""
    angles = angles if angles is not None else [None] * len(seqs)
    keep = [i for i, s in enumerate(seqs) if s]
    pairs = [(seqs[i], names[i]) for i in keep]
    angles = [angles[i] for i in keep]
    if not pairs:
        return [], []
    cw = max(f.width for s, _ in pairs for f in s)
    ch = max(f.height for s, _ in pairs for f in s)
    frames, labels = [], []
    if mode == "sequence":
        for seq, name in pairs:
            for f in seq:
                frames.append(_fit_cell(f, cw, ch))
                labels.append([(name, 0.5, 1.0, 1.0)] if show_names else None)
        return frames, labels
    count = len(pairs)
    if layout == "circle" and all(a is not None for a in angles):
        return _combine_circle(pairs, angles, cw, ch, show_names, max_px)
    if layout == "compass" and all(a is not None for a in angles):
        return _combine_square(pairs, angles, max(total or count, count), cw, ch, show_names, max_px)
    cols = best_columns(count, cw, ch)
    rows = math.ceil(count / cols)
    pos = [(i % cols, i // cols) for i in range(count)]
    if max_px and max(cols * cw, rows * ch) > max_px:          # far bigger than the video: shrink first
        factor = max_px / max(cols * cw, rows * ch)
        pairs = _shrink_all(pairs, factor)
        cw = max(f.width for s, _ in pairs for f in s)
        ch = max(f.height for s, _ in pairs for f in s)
    width, height = cols * cw, rows * ch
    for i in range(max(len(s) for s, _ in pairs)):          # shorter rows simply loop
        canvas, tags = Image.new("RGBA", (width, height), (0, 0, 0, 0)), []
        for (seq, name), (cx, cy) in zip(pairs, pos):
            canvas.alpha_composite(_fit_cell(seq[i % len(seq)], cw, ch), (cx * cw, cy * ch))
            if show_names:
                tags.append((name, (cx + 0.5) * cw / width, (cy + 1) * ch / height, ch / height))
        frames.append(canvas)
        labels.append(tags or None)
    return frames, labels


def build_output(src, row_index, cfg):
    """The frames (and name labels) that the preview and the export use for one sprite."""
    if cfg["mode"] == "single":
        return src.frames(row_index), None
    names, rows = src.labels(), src.picked_rows()
    angles = src.direction_angles()
    biggest = max(cfg.get("mp4_size", 1080), cfg.get("gif_size", 1080))
    return combine([src.frames(i) for i in rows], [names[i] for i in rows],
                   cfg["mode"], cfg["layout"], cfg["show_names"],
                   angles=[angles[i] for i in rows], total=len(names), max_px=biggest)


# ---------------------------------------------------------------- picture layout
def fit_layout(fw, fh, size, margin, crisp):
    """How big the frame is drawn on the square canvas, and where. The frame's center
    (the sprite's pin point) always lands on the center of the canvas."""
    scale = min(size * (1 - 2 * margin) / fw, size * (1 - 2 * margin) / fh)
    if crisp and scale >= 1:
        scale = float(int(scale))                      # whole-number zoom keeps pixels square
    tw, th = max(1, round(fw * scale)), max(1, round(fh * scale))
    return tw, th, (size - tw) // 2, (size - th) // 2


def _draw_labels(canvas, labels, x, y, tw, th):
    from PIL import ImageDraw, ImageFont
    px = max(9, int(canvas.width * 0.04))
    cell = min((lab[3] for lab in labels if len(lab) > 3), default=1.0)
    px = max(9, min(px, int(th * cell * 0.16)))            # small cells (32/64 directions) get small text
    try:
        font = ImageFont.load_default(size=px)
    except TypeError:
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(canvas)
    for text, fx, fy, *rest in labels:
        centred = len(rest) > 1 and rest[1] == "mm"
        pos = (x + fx * tw, y + fy * th - (0 if centred else px * 0.2))   # cell bottom (grid) or ring label
        style = dict(fill=(255, 255, 255, 255), font=font, stroke_width=max(1, px // 8), stroke_fill=(0, 0, 0, 255))
        try:
            draw.text(pos, text, anchor="mm" if centred else "md", **style)
        except (ValueError, TypeError):                    # very old Pillow: bitmap font cannot anchor
            draw.text((pos[0] - draw.textlength(text, font=font) / 2, pos[1] - px), text, **style)


def render_frame(frame, size, bg, margin, crisp, out=None, labels=None):
    """Returns an RGBA square image. `out` makes a smaller preview of the same picture."""
    tw, th, x, y = fit_layout(frame.width, frame.height, size, margin, crisp)
    if (tw, th) == frame.size:
        sprite = frame
    else:
        sprite = frame.resize((tw, th), Image.NEAREST if (crisp and tw >= frame.width) else Image.LANCZOS)
    if out and out != size:
        r = out / size
        sprite = sprite.resize((max(1, round(tw * r)), max(1, round(th * r))), Image.BOX)
        x, y, size = round(x * r), round(y * r), out
    canvas = Image.new("RGBA", (size, size), bg)
    canvas.alpha_composite(sprite, (x, y))
    if labels:
        _draw_labels(canvas, labels, x, y, sprite.width, sprite.height)
    return canvas


# ---------------------------------------------------------------- GIF
LABEL_COLORS = ((255, 255, 255), (0, 0, 0))             # kept in the palette so name labels stay clean


def make_palette(frames, bg, colors, reserved=()):
    """One shared 256-color palette for the whole GIF. Returns (palette image, colors really used)."""
    n = len(frames)
    fw, fh = frames[0].size
    grid = math.ceil(math.sqrt(n))
    mosaic = Image.new("RGB", (grid * fw, math.ceil(n / grid) * fh), bg)
    for i, f in enumerate(frames):
        base = Image.new("RGBA", f.size, bg + (255,))
        base.alpha_composite(f)
        mosaic.paste(base.convert("RGB"), ((i % grid) * fw, (i // grid) * fh))
    q = mosaic.quantize(colors=colors - len(reserved), method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = q.getpalette()[:(q.getextrema()[1] + 1) * 3]
    for c in reserved:
        pal += list(c)
    count = len(pal) // 3
    pal += pal[:3] * (256 - count)                       # unused slots repeat color 0, never a stray gray
    out = Image.new("P", (1, 1))
    out.putpalette(pal)
    return out, count


def write_gif(path, frames, fps, size, cfg, tick, labels=None):
    bg, transparent = cfg["bg"], cfg["gif_transparent"]
    palette, count = make_palette(frames, bg, 255 if transparent else 256, LABEL_COLORS if labels else ())
    lut = [i if i < count else 0 for i in range(256)]
    pal_list = palette.getpalette()
    canvas_bg = (0, 0, 0, 0) if transparent else bg + (255,)
    images = []
    for i, f in enumerate(frames):
        rgba = render_frame(f, size, canvas_bg, cfg["margin"], cfg["crisp"], labels=labels[i] if labels else None)
        q = rgba.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE).point(lut)
        q.putpalette(pal_list)
        if transparent:
            q.paste(255, mask=rgba.getchannel("A").point(lambda a: 255 if a < 128 else 0))
        images.append(q)
        tick()
    durations, last = [], 0                              # GIF timing is in 10 ms steps; keep tempo exact
    for i in range(1, len(images) + 1):
        t = round(i * 100 / fps) * 10
        durations.append(max(20, t - last))
        last = t
    extra = {"transparency": 255} if transparent else {}
    images[0].save(path, save_all=True, append_images=images[1:], duration=durations,
                   loop=0, disposal=2, optimize=False, **extra)


# ---------------------------------------------------------------- MP4
def pick_video_fps(fps, choice):
    if str(choice).lower() != "auto":
        return int(choice)
    for cand in (24, 30, 60):                           # whole number of video frames per sprite frame
        if abs(cand / fps - round(cand / fps)) < 1e-6 and round(cand / fps) >= 1:
            return cand
    return 30


def video_plan(n, fps, cfg):
    """(video fps, list of sprite-frame indexes for every video frame)."""
    out_fps = pick_video_fps(fps, cfg["mp4_fps"])
    loops = max(1, math.ceil(cfg["mp4_min"] * fps / n - 1e-9))
    total = max(1, round(loops * n * out_fps / fps))
    return out_fps, [int(k * fps / out_fps + 1e-9) % n for k in range(total)]


def write_mp4(path, frames, fps, size, cfg, ffmpeg, tick, labels=None):
    out_fps, order = video_plan(len(frames), fps, cfg)
    bg = cfg["bg"] + (255,)
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size}x{size}", "-r", str(out_fps), "-i", "-",
           "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "14", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-vf", "scale=out_color_matrix=bt709",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-movflags", "+faststart", str(path)]
    cache = {}
    keep = len(frames) * size * size * 3 < 400_000_000
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err, creationflags=flags)
        try:
            for idx in order:
                data = cache.get(idx)
                if data is None:
                    data = render_frame(frames[idx], size, bg, cfg["margin"], cfg["crisp"],
                                        labels=labels[idx] if labels else None).convert("RGB").tobytes()
                    if keep:
                        cache[idx] = data
                proc.stdin.write(data)
                tick()
            proc.stdin.close()
        except BrokenPipeError:
            pass
        proc.wait()
        if proc.returncode != 0:
            err.seek(0)
            raise RuntimeError("ffmpeg could not make the MP4: " + err.read().decode(errors="replace")[-400:])


def job_steps(job, cfg):
    n = len(job["frames"])
    steps = n if cfg["gif"] else 0
    if cfg["mp4"]:
        steps += len(video_plan(n, job["fps"], cfg)[1])
    return steps


def export_job(job, cfg, ffmpeg, tick):
    """Writes <base>.gif and <base>.mp4. Returns the list of files written."""
    base, frames, fps = Path(job["base"]), job["frames"], max(0.1, float(job["fps"]))
    labels, written = job.get("labels"), []
    if cfg["gif"]:
        write_gif(base.with_name(base.name + ".gif"), frames, fps, cfg["gif_size"], cfg, tick, labels)
        written.append(base.with_name(base.name + ".gif"))
    if cfg["mp4"]:
        write_mp4(base.with_name(base.name + ".mp4"), frames, fps, cfg["mp4_size"], cfg, ffmpeg, tick, labels)
        written.append(base.with_name(base.name + ".mp4"))
    return written


# =============================================================================
#  WINDOW
# =============================================================================
MODES = {
    "One direction (the one shown)": "single",
    "Chosen directions together in one picture": "grid",
    "Chosen directions one after another": "sequence",
}
LAYOUTS = {"Circle (still ring, turning middle)": "circle",
           "Square (still ring, turning middle)": "compass",
           "Grid (every direction plays)": "compact"}


def run_app():
    import tkinter as tk
    from tkinter import colorchooser, filedialog, messagebox, ttk
    from PIL import ImageTk

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    class App(tk.Tk):
        PREVIEW = 480

        def __init__(self):
            super().__init__()
            self.title(APP_NAME)
            self.geometry("1060x780")
            self.minsize(1020, 720)
            self.sources, self.cur, self.row_index = [], None, 0
            self.bg = DEFAULT_BG
            self.ffmpeg = find_ffmpeg()
            self.events = queue.Queue()
            self.working = False
            self.out_dir = Path.home()
            self.pframes, self.fi, self.playing = [], 0, True
            self.tick_id = self.refresh_id = None
            self.pick_vars = []
            self._loading = False
            self._build()
            self.after(50, self.fit_window)
            self.after(100, self._poll)

        # ------------------------------------------------------------ layout
        def _build(self):
            style = ttk.Style(self)
            style.configure("Create.TButton", font=("TkDefaultFont", 12, "bold"), padding=(26, 10))
            top = ttk.Frame(self)
            top.pack(fill="x", padx=10, pady=(10, 4))
            ttk.Button(top, text="Open Sprite Sheet...", command=self.open_sheet).pack(side="left", padx=(0, 6))
            ttk.Button(top, text="Open Folder of Frames...", command=self.open_frames).pack(side="left", padx=6)
            ttk.Button(top, text="Open Folder of Sheets...", command=self.open_sheets).pack(side="left", padx=6)

            # The bottom bar is packed before the middle, so the Create button always keeps its full height.
            bottom = ttk.Frame(self)
            bottom.pack(side="bottom", fill="x", padx=10, pady=(4, 12))
            self.progress = ttk.Progressbar(bottom, length=300, mode="determinate")
            self.progress.pack(side="left")
            self.status = ttk.Label(bottom, text="Ready")
            self.status.pack(side="left", padx=12)
            self.create_btn = ttk.Button(bottom, text="Create", style="Create.TButton", command=self.on_create)
            self.create_btn.pack(side="right")

            body = ttk.Frame(self)
            body.pack(fill="both", expand=True, padx=10, pady=4)
            # The left side scrolls when the screen is too small for it (for example with 64 directions).
            self.left_view = tk.Canvas(body, highlightthickness=0, borderwidth=0, background=style.lookup("TFrame", "background") or None)
            self.left_bar = ttk.Scrollbar(body, orient="vertical", command=self.left_view.yview)
            self.left_view.configure(yscrollcommand=self.left_bar.set)
            self.left_view.pack(side="left", fill="y")
            left = self.left = ttk.Frame(self.left_view)
            self.left_view.create_window(0, 0, window=left, anchor="nw")
            left.bind("<Configure>", lambda _e: self._fit_left())
            self.left_view.bind("<Configure>", lambda _e: self._fit_left())
            for name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.bind_all(name, self._wheel, add="+")
            right = ttk.Frame(body)
            right.pack(side="left", fill="both", expand=True, padx=(14, 0))

            box = ttk.LabelFrame(left, text="Loaded")
            box.pack(fill="x", pady=(0, 6))
            self.listbox = tk.Listbox(box, height=4, width=52, exportselection=False)
            self.listbox.pack(fill="x", padx=6, pady=6)
            self.listbox.bind("<<ListboxSelect>>", self._on_pick)

            tabs = ttk.Notebook(left)
            tabs.pack(fill="x")
            t1, t2 = ttk.Frame(tabs), ttk.Frame(tabs)
            tabs.add(t1, text="  Sprite and directions  ")
            tabs.add(t2, text="  Size and style  ")

            # ---- tab 1
            box = ttk.LabelFrame(t1, text="Selected sprite")
            box.pack(fill="x", padx=6, pady=6)
            self.v_cols, self.v_rows = tk.StringVar(value="1"), tk.StringVar(value="1")
            self.v_fps, self.v_row = tk.StringVar(value="12"), tk.StringVar()
            self.sp_rows = self._row(box, 0, "Directions", ttk.Spinbox(box, from_=1, to=64, width=8, textvariable=self.v_rows))
            self.sp_cols = self._row(box, 1, "Frames per animation (1 = still)", ttk.Spinbox(box, from_=1, to=256, width=8, textvariable=self.v_cols))
            self._row(box, 2, "Speed (frames per second, 0 = stop)", ttk.Spinbox(box, from_=0, to=60, width=8, textvariable=self.v_fps))
            self.row_cb = self._row(box, 3, "Direction to show", ttk.Combobox(box, textvariable=self.v_row, state="readonly", width=14))
            self.row_cb.bind("<<ComboboxSelected>>", self._on_row)
            self.note = ttk.Label(box, text="", wraplength=380, foreground="#666")
            self.note.grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=3)

            box = ttk.LabelFrame(t1, text="Combine directions")
            box.pack(fill="x", padx=6, pady=6)
            self.v_mode = tk.StringVar(value=list(MODES)[0])
            self.v_layout = tk.StringVar(value=list(LAYOUTS)[0])
            self.v_names = tk.BooleanVar(value=True)
            self._row(box, 0, "Make", ttk.Combobox(box, textvariable=self.v_mode, state="readonly", width=38, values=list(MODES)))
            self.layout_cb = self._row(box, 1, "Arrangement", ttk.Combobox(box, textvariable=self.v_layout, state="readonly", width=38, values=list(LAYOUTS)))
            r = ttk.Frame(box)
            r.grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=3)
            ttk.Checkbutton(r, text="Write the direction names", variable=self.v_names).pack(side="left")
            r = ttk.Frame(box)
            r.grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(6, 0))
            ttk.Label(r, text="Directions to include:").pack(side="left")
            ttk.Button(r, text="All", width=5, command=lambda: self._set_all_picks(True)).pack(side="left", padx=(10, 4))
            ttk.Button(r, text="None", width=5, command=lambda: self._set_all_picks(False)).pack(side="left")
            self.pick_frame = ttk.Frame(box)
            self.pick_frame.grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=(2, 8))

            # ---- tab 2
            box = ttk.Frame(t2)
            box.pack(fill="x", padx=6, pady=8)
            self.v_gif, self.v_mp4 = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
            r = ttk.Frame(box)
            r.grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=3)
            ttk.Checkbutton(r, text="Make GIF", variable=self.v_gif).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(r, text="Make MP4", variable=self.v_mp4).pack(side="left")
            self.v_msize, self.v_gsize = tk.StringVar(value="1080"), tk.StringVar(value="1080")
            sizes = ("1080", "720", "540", "480", "360")
            self._row(box, 1, "MP4 size (square, px)", ttk.Combobox(box, textvariable=self.v_msize, values=sizes, width=8))
            self._row(box, 2, "GIF size (square, px)", ttk.Combobox(box, textvariable=self.v_gsize, values=sizes, width=8))
            self.v_zoom = tk.StringVar(value="Crisp pixels (whole-number zoom)")
            self._row(box, 3, "Scaling", ttk.Combobox(box, textvariable=self.v_zoom, state="readonly", width=30,
                      values=("Crisp pixels (whole-number zoom)", "Smooth (fit exactly)")))
            self.v_margin = tk.StringVar(value="8")
            self._row(box, 4, "Empty border (%)", ttk.Spinbox(box, from_=0, to=40, width=8, textvariable=self.v_margin))
            self.v_mfps, self.v_min = tk.StringVar(value="Auto"), tk.StringVar(value="3")
            self._row(box, 5, "MP4 frame rate", ttk.Combobox(box, textvariable=self.v_mfps, state="readonly", width=8,
                      values=("Auto", "24", "30", "60")))
            self._row(box, 6, "MP4 minimum length (seconds)", ttk.Spinbox(box, from_=0, to=60, width=8, textvariable=self.v_min))
            r = ttk.Frame(box)
            r.grid(row=7, column=0, columnspan=2, sticky="w", padx=8, pady=6)
            ttk.Label(r, text="Background").pack(side="left")
            self.swatch = tk.Button(r, width=6, relief="solid", command=self.pick_color, bg=self._hex(self.bg),
                                    activebackground=self._hex(self.bg))
            self.swatch.pack(side="left", padx=8)
            self.v_transp = tk.BooleanVar(value=False)
            ttk.Checkbutton(r, text="Transparent GIF", variable=self.v_transp).pack(side="left", padx=6)
            self.v_all = tk.BooleanVar(value=False)
            ttk.Checkbutton(box, text="Export every loaded sheet, not just the selected one", variable=self.v_all)\
                .grid(row=8, column=0, columnspan=2, sticky="w", padx=8, pady=3)

            # ---- preview
            self.canvas = tk.Canvas(right, width=self.PREVIEW, height=self.PREVIEW, bg="#101014", highlightthickness=1,
                                    highlightbackground="#888")
            self.canvas.pack(anchor="n")
            self.canvas_img = self.canvas.create_image(self.PREVIEW // 2, self.PREVIEW // 2)
            self.hint = self.canvas.create_text(self.PREVIEW // 2, self.PREVIEW // 2, fill="#aaa", justify="center",
                                                text="Open a sprite sheet or a folder\nto see the preview here")
            bar = ttk.Frame(right)
            bar.pack(fill="x", pady=8)
            self.play_btn = ttk.Button(bar, text="Pause", width=8, command=self.toggle_play)
            self.play_btn.pack(side="left")
            self.info = ttk.Label(right, text="", justify="left", wraplength=480)
            self.info.pack(anchor="w")

            for var in (self.v_cols, self.v_rows, self.v_fps, self.v_msize, self.v_gsize, self.v_zoom, self.v_margin,
                        self.v_mfps, self.v_min, self.v_transp, self.v_gif, self.v_mp4, self.v_mode, self.v_layout,
                        self.v_names):
                var.trace_add("write", self._changed)

        def _fit_left(self):
            """Match the left side to its contents, and show its scrollbar only when it is needed."""
            w, h = self.left.winfo_reqwidth(), self.left.winfo_reqheight()
            self.left_view.configure(width=w, scrollregion=(0, 0, w, h))
            tall = self.left_view.winfo_height()
            if h > tall + 2 and tall > 1:
                if not self.left_bar.winfo_ismapped():
                    self.left_bar.pack(side="left", fill="y", after=self.left_view)
            elif self.left_bar.winfo_ismapped():
                self.left_bar.pack_forget()
                self.left_view.yview_moveto(0)

        def _wheel(self, event):
            over = str(self.winfo_containing(event.x_root, event.y_root) or "")
            if self.left_bar.winfo_ismapped() and over.startswith(str(self.left_view)) and not over.startswith(str(self.listbox)):
                up = event.num == 4 or getattr(event, "delta", 0) > 0
                self.left_view.yview_scroll(-2 if up else 2, "units")

        def fit_window(self):
            """Grow the window so everything fits, but never past the screen."""
            self.update_idletasks()
            self.left_view.configure(height=self.left.winfo_reqheight())
            self.update_idletasks()
            room_w, room_h = self.winfo_screenwidth() - 40, self.winfo_screenheight() - 110
            w = min(max(self.winfo_width(), self.winfo_reqwidth()), room_w)
            h = min(max(self.winfo_height(), self.winfo_reqheight()), room_h)
            if w > self.winfo_width() or h > self.winfo_height():
                self.geometry(f"{w}x{h}")
            self.after_idle(self._fit_left)

        def _row(self, parent, r, label, widget):
            ttk.Label(parent, text=label).grid(row=r, column=0, sticky="w", padx=8, pady=3)
            widget.grid(row=r, column=1, sticky="w", padx=8, pady=3)
            return widget

        @staticmethod
        def _hex(rgb):
            return "#%02x%02x%02x" % tuple(rgb)

        # ------------------------------------------------------------ opening files
        def open_sheet(self):
            kinds = [("Images", " ".join("*" + e for e in sorted(IMG_EXT))), ("All files", "*.*")]
            path = filedialog.askopenfilename(title="Choose a sprite sheet", filetypes=kinds)
            if path:
                self._load(lambda: [load_sheet(path)])

        def open_frames(self):
            path = filedialog.askdirectory(title="Choose a folder of frame images")
            if path:
                self._load(lambda: [load_frames_folder(path)])

        def open_sheets(self):
            path = filedialog.askdirectory(title="Choose a folder of sprite sheets")
            if path:
                def work():
                    files = find_sheets(path)
                    if not files:
                        raise ValueError("No images found in that folder.")
                    return [load_sheet(f) for f in files]
                self._load(work)

        def _load(self, work):
            self.status.config(text="Loading...")
            self.update_idletasks()
            try:
                sources = work()
            except Exception as e:
                self.status.config(text="Ready")
                messagebox.showerror(APP_NAME, f"Could not open that.\n\n{e}")
                return
            self.sources = sources
            self.listbox.delete(0, "end")
            for s in sources:
                self.listbox.insert("end", s.summary())
            self.status.config(text=f"Loaded {len(sources)} item{'s' if len(sources) != 1 else ''}")
            self.listbox.selection_set(0)
            self._select(0)

        def _on_pick(self, _e=None):
            sel = self.listbox.curselection()
            if sel:
                self._select(sel[0])

        def _select(self, i):
            self.cur = self.sources[i]
            self.row_index = 0
            self._loading = True
            s = self.cur
            sheet = s.kind == "sheet"
            self.v_cols.set(str(s.cols))
            self.v_rows.set(str(s.rows))
            self.v_fps.set(f"{s.fps:g}")
            for w in (self.sp_cols, self.sp_rows):
                w.config(state="normal" if sheet else "disabled")
            self.note.config(text=s.note)
            self._fill_rows(force_picks=True)
            self._loading = False
            self.refresh()

        def _fill_rows(self, force_picks=False):
            labels = self.cur.labels()
            self.row_cb.config(values=labels)
            self.row_index = min(self.row_index, max(0, len(labels) - 1))
            if labels:
                self.v_row.set(labels[self.row_index])
            if force_picks or len(labels) != len(self.pick_vars):
                self._build_picks(reset=len(labels) != len(self.pick_vars))
                self.fit_window()

        def _build_picks(self, reset=False):
            for w in self.pick_frame.winfo_children():
                w.destroy()
            s = self.cur
            if reset:
                s.picked = None
            ticked = set(s.picked_rows())
            self.pick_vars = []
            labels = s.labels()
            per_row = 4 if len(labels) <= 16 else 8            # 32/64 directions: 8 per row keeps it short
            if len(labels) > 16:                               # and whole degrees keep the panel narrow
                angles = s.direction_angles()
                labels = [f"{round(a) % 360}°" if a is not None else lab for a, lab in zip(angles, labels)]
            for i, label in enumerate(labels):
                var = tk.BooleanVar(value=i in ticked)
                var.trace_add("write", lambda *_a, i=i, v=var: self._pick(i, v))
                ttk.Checkbutton(self.pick_frame, text=label, variable=var)\
                    .grid(row=i // per_row, column=i % per_row, sticky="w", padx=(0, 8), pady=0)
                self.pick_vars.append(var)

        def _pick(self, i, var):
            if self._loading or not self.cur:
                return
            s = self.cur
            if s.picked is None:
                s.picked = set(range(len(s.labels())))
            (s.picked.add if var.get() else s.picked.discard)(i)
            self._changed()

        def _set_all_picks(self, state):
            if not self.cur:
                return
            self._loading = True
            for v in self.pick_vars:
                v.set(state)
            self._loading = False
            self.cur.picked = set(range(len(self.pick_vars))) if state else set()
            self._changed()

        def _on_row(self, _e=None):
            self.row_index = max(0, self.row_cb.current())
            self.refresh()

        # ------------------------------------------------------------ settings
        @staticmethod
        def _num(var, default, lo, hi, cast=int):
            try:
                x = cast(float(var.get()))
            except (ValueError, tk.TclError):
                x = default
            return min(max(x, lo), hi)

        def settings(self):
            return {
                "gif": self.v_gif.get(), "mp4": self.v_mp4.get(),
                "mp4_size": even(self._num(self.v_msize, 1080, 64, 4096)),
                "gif_size": even(self._num(self.v_gsize, 1080, 64, 4096)),
                "margin": self._num(self.v_margin, 8, 0, 40) / 100,
                "crisp": self.v_zoom.get().startswith("Crisp"),
                "bg": tuple(self.bg), "gif_transparent": self.v_transp.get(),
                "mp4_fps": self.v_mfps.get(), "mp4_min": self._num(self.v_min, 3, 0, 60, float),
                "mode": MODES.get(self.v_mode.get(), "single"),
                "layout": LAYOUTS.get(self.v_layout.get(), "compact"),
                "show_names": self.v_names.get(),
            }

        def pick_color(self):
            _, hexcode = colorchooser.askcolor(color=self._hex(self.bg), title="Background color")
            if hexcode:
                self.bg = tuple(int(hexcode[i:i + 2], 16) for i in (1, 3, 5))
                self.swatch.config(bg=hexcode, activebackground=hexcode)
                self._changed()

        def _changed(self, *_):
            if self._loading:
                return
            s = self.cur
            if s:
                if s.kind == "sheet":
                    want = self._num(self.v_cols, s.cols, 1, 256), self._num(self.v_rows, s.rows, 1, 64)
                    if want != (s.cols, s.rows):
                        s.set_layout(*want)
                    self._fill_rows()
                s.fps = self._num(self.v_fps, s.fps, 0, 120, float)
                k = self.sources.index(s)
                self.listbox.delete(k)
                self.listbox.insert(k, s.summary())
                self.listbox.selection_set(k)
            grid = MODES.get(self.v_mode.get()) == "grid"
            self.layout_cb.config(state="readonly" if grid else "disabled")
            if self.refresh_id:
                self.after_cancel(self.refresh_id)
            self.refresh_id = self.after(200, self.refresh)

        # ------------------------------------------------------------ preview
        def _show_hint(self, text):
            self.pframes = []
            self.canvas.itemconfigure(self.canvas_img, image="")
            self.canvas.itemconfigure(self.hint, text=text, state="normal")
            self.info.config(text="")

        def refresh(self):
            self.refresh_id = None
            if self.tick_id:
                self.after_cancel(self.tick_id)
                self.tick_id = None
            s = self.cur
            cfg = self.settings()
            if not s:
                return self._show_hint("Open a sprite sheet or a folder\nto see the preview here")
            if cfg["mode"] != "single" and not s.picked_rows():
                return self._show_hint("Tick at least one direction\nunder 'Directions to include'")
            frames, labels = build_output(s, self.row_index, cfg)
            if not frames:
                return self._show_hint("No frames to show.\nCheck Directions and Frames per animation.")
            bg = cfg["bg"] + (255,)
            self.pframes = [ImageTk.PhotoImage(render_frame(f, cfg["mp4_size"], bg, cfg["margin"], cfg["crisp"],
                                                            out=self.PREVIEW, labels=labels[i] if labels else None))
                            for i, f in enumerate(frames)]
            self.canvas.itemconfigure(self.hint, state="hidden")
            self.fi = 0 if self.playing else self.fi % len(frames)
            n, fps = len(frames), s.fps
            if fps <= 0:
                self.info.config(text=f"Speed 0: one still picture, {frames[0].width} x {frames[0].height} px before zoom.")
                return self._tick()
            vfps, order = video_plan(n, fps, cfg)
            what = {"single": "One direction", "grid": f"{len(s.picked_rows())} directions together",
                    "sequence": f"{len(s.picked_rows())} directions one after another"}[cfg["mode"]]
            self.info.config(text=(
                f"{what}: {n} frame{'s' if n != 1 else ''} at {fps:g} fps. One loop takes {n / fps:.2f} s.\n"
                f"Picture size {frames[0].width} x {frames[0].height} px before zoom.\n"
                f"MP4: {cfg['mp4_size']} x {cfg['mp4_size']}, {vfps} fps, {len(order) / vfps:.1f} s "
                f"({round(len(order) * fps / (n * vfps))} loop(s)).   "
                f"GIF: {cfg['gif_size']} x {cfg['gif_size']}, loops forever."))
            self._tick()

        def _tick(self):
            if not self.pframes:
                return
            self.canvas.itemconfigure(self.canvas_img, image=self.pframes[self.fi % len(self.pframes)])
            fps = self.cur.fps if self.cur else 12
            if fps <= 0:
                return                                              # speed 0 really stops
            if self.playing:
                self.fi = (self.fi + 1) % len(self.pframes)
            self.tick_id = self.after(max(10, int(1000 / max(0.1, fps))), self._tick)

        def toggle_play(self):
            self.playing = not self.playing
            self.play_btn.config(text="Pause" if self.playing else "Play")

        # ------------------------------------------------------------ creating files
        def _jobs(self, everything, cfg):
            if not self.sources:
                return []
            jobs = []
            for s in (self.sources if everything else [self.cur]):
                names = s.labels()
                if cfg["mode"] == "single":
                    rows = s.picked_rows() if everything else [self.row_index]
                    for i in rows:
                        frames = s.frames(i)
                        if frames:
                            name = s.name if len(names) == 1 else f"{s.name}_{names[i]}"
                            jobs.append({"name": safe_name(name), "frames": frames, "fps": s.fps})
                else:
                    frames, labels = build_output(s, 0, cfg)
                    if frames:
                        suffix = "grid" if cfg["mode"] == "grid" else "sequence"
                        jobs.append({"name": safe_name(f"{s.name}_{suffix}"), "frames": frames,
                                     "labels": labels, "fps": s.fps})
            for j in jobs:
                if j["fps"] <= 0:                                   # speed 0: the picture shown now, standing still
                    at = self.fi % len(j["frames"])
                    j.update(frames=[j["frames"][at]], labels=j["labels"][at:at + 1] if j.get("labels") else None, fps=1)
            return jobs

        def on_create(self):
            if self.working:
                return
            cfg = self.settings()
            if not self.sources:
                messagebox.showinfo(APP_NAME, "Open a sprite sheet or a folder first.")
                return
            if not (cfg["gif"] or cfg["mp4"]):
                messagebox.showinfo(APP_NAME, "Tick Make GIF, Make MP4, or both.")
                return
            if cfg["mp4"] and not self.ffmpeg:
                if not messagebox.askyesno(APP_NAME, "The MP4 needs ffmpeg, which was not found.\n"
                                           "Run:  pip install imageio-ffmpeg\n\nMake the GIF only?"):
                    return
                cfg["mp4"] = False
            jobs = self._jobs(self.v_all.get(), cfg)
            if not jobs:
                messagebox.showinfo(APP_NAME, "There is nothing to export. Tick at least one direction.")
                return
            if len(jobs) == 1:
                start = filedialog.asksaveasfilename(
                    title="Name the files (both .gif and .mp4 are saved)", initialfile=jobs[0]["name"] + ".mp4",
                    defaultextension=".mp4", filetypes=[("Name for the GIF + MP4", "*.mp4"), ("All files", "*.*")])
                if not start:
                    return
                p = Path(start)
                if p.suffix.lower() in (".gif", ".mp4"):
                    p = p.with_suffix("")
                jobs[0]["base"] = p
                self.out_dir = p.parent
            else:
                folder = filedialog.askdirectory(title=f"Choose a folder for {len(jobs)} GIF/MP4 sets")
                if not folder:
                    return
                self.out_dir, used = Path(folder), set()
                for j in jobs:
                    name, k = j["name"], 2
                    while name in used:
                        name, k = f"{j['name']}_{k}", k + 1
                    used.add(name)
                    j["base"] = self.out_dir / name
            self.working = True
            self.create_btn.config(state="disabled")
            self.progress.config(value=0, maximum=max(1, sum(job_steps(j, cfg) for j in jobs)))
            self.status.config(text="Creating...")
            threading.Thread(target=self._worker, args=(jobs, cfg, self.ffmpeg), daemon=True).start()

        def _worker(self, jobs, cfg, ffmpeg):
            done, written = [0], []

            def tick():
                done[0] += 1
                if done[0] % 3 == 0:
                    self.events.put(("progress", done[0]))
            try:
                for i, job in enumerate(jobs, 1):
                    self.events.put(("status", f"Creating {i} of {len(jobs)}: {job['name']}"))
                    written += export_job(job, cfg, ffmpeg, tick)
                self.events.put(("done", written))
            except Exception as e:
                self.events.put(("error", f"{type(e).__name__}: {e}"))

        def _poll(self):
            try:
                while True:
                    kind, data = self.events.get_nowait()
                    if kind == "progress":
                        self.progress.config(value=data)
                    elif kind == "status":
                        self.status.config(text=data)
                    elif kind in ("done", "error"):
                        self.working = False
                        self.create_btn.config(state="normal")
                        self.progress.config(value=self.progress["maximum"] if kind == "done" else 0)
                        if kind == "error":
                            self.status.config(text="Failed")
                            messagebox.showerror(APP_NAME, data)
                        else:
                            self.status.config(text=f"Saved {len(data)} file{'s' if len(data) != 1 else ''}")
                            lines = [f"{p.name}   ({p.stat().st_size / 1e6:.1f} MB)" for p in data[:8]]
                            if len(data) > 8:
                                lines.append(f"...and {len(data) - 8} more")
                            if messagebox.askyesno(APP_NAME, "Done!\n\n" + "\n".join(lines) + "\n\nOpen the folder?"):
                                self._open_folder(self.out_dir)
            except queue.Empty:
                pass
            self.after(80, self._poll)

        @staticmethod
        def _open_folder(path):
            try:
                if os.name == "nt":
                    os.startfile(str(path))
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", str(path)])
                else:
                    subprocess.Popen(["xdg-open", str(path)])
            except Exception:
                pass

    return App


def main():
    try:
        App = run_app()
    except ImportError as e:
        sys.exit(f"Missing a library: {e}\nInstall with:  pip install pillow imageio-ffmpeg\n"
                 "On Linux you may also need:  sudo apt install python3-tk")
    App().mainloop()


if __name__ == "__main__":
    main()
