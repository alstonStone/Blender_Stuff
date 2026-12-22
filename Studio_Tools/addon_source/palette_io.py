"""Reads and writes palette files. A palette is [(section name, [(r, g, b), ...]), ...] with 0-255 whole numbers."""
import os
import re
import struct
import zlib

HEX = re.compile(r"(?<![0-9a-fA-F])#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-fA-F])")


def hexes(text):
    """Every hex color in a piece of text: '#ff0000, 0f0 1122aa' -> three colors."""
    out = []
    for m in HEX.finditer(text.replace("0x", " ")):
        h = m.group(1)
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        out.append(tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)))
    return out


def to_hex(c):
    return "%02x%02x%02x" % tuple(int(v) for v in c)


def _flat(sections):
    return [c for _, cols in sections for c in cols]


# ---- writing
def write(path, name, sections):
    sections = [(n, [tuple(int(v) for v in c) for c in cols]) for n, cols in sections if cols]
    kind = os.path.splitext(path)[1].lower()
    flat = _flat(sections)
    if not flat:
        raise ValueError("The palette has no colors yet")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if kind == ".gpl":
        lines = ["GIMP Palette", f"Name: {name}", "Columns: 8", "#"]
        for n, cols in sections:
            lines += ["%3d %3d %3d\t%s %d" % (*c, n, i + 1) for i, c in enumerate(cols)]
        data = ("\n".join(lines) + "\n").encode("utf-8")
    elif kind == ".hex":
        data = ("\n".join(to_hex(c) for c in flat) + "\n").encode()
    elif kind == ".pal":
        data = "\r\n".join(["JASC-PAL", "0100", str(len(flat))] + ["%d %d %d" % c for c in flat] + [""]).encode()
    elif kind == ".png":
        raw = b"\0" + bytes(v for c in flat for v in c)

        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(flat), 1, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    elif kind == ".ase":
        def text(s):
            return struct.pack(">H", len(s.encode("utf-16-be")) // 2 + 1) + s.encode("utf-16-be") + b"\0\0"
        blocks = []
        for n, cols in sections:
            blocks.append((0xC001, text(n)))
            for i, c in enumerate(cols):
                blocks.append((1, text(f"{n} {i + 1}") + b"RGB " + struct.pack(">3f", *(v / 255 for v in c)) + struct.pack(">H", 2)))
            blocks.append((0xC002, b""))
        data = b"ASEF" + struct.pack(">HHI", 1, 0, len(blocks)) + b"".join(
            struct.pack(">HI", t, len(d)) + d for t, d in blocks)
    else:
        raise ValueError(f"'{kind}' is not a palette type. Use .gpl, .hex, .png, .pal or .ase")
    with open(path, "wb") as fh:
        fh.write(data)


# ---- reading
def read(path):
    """Returns (palette name, sections, has_sections). PNG files are read by the caller."""
    kind = os.path.splitext(path)[1].lower()
    name = os.path.splitext(os.path.basename(path))[0]
    with open(path, "rb") as fh:
        b = fh.read()
    if kind in (".ase", ".aseprite") and len(b) > 6 and b[4:6] == b"\xe0\xa5":
        raise ValueError("This is an Aseprite drawing, not a palette. In Aseprite, save the palette as .gpl and import that")
    if kind == ".ase":
        return (name,) + _ase(b)
    if kind == ".pal" and b[:4] == b"RIFF":
        n = struct.unpack_from("<H", b, 22)[0]
        return name, [("Imported", [tuple(b[24 + i * 4:27 + i * 4]) for i in range(n)])], False
    t = b.decode("utf-8-sig", "replace")
    if kind == ".hex":
        cols = hexes(t)
    elif kind == ".pal":
        cols = [tuple(int(v) for v in ln.split()[:3]) for ln in t.splitlines()[3:] if len(ln.split()) >= 3]
    elif kind == ".gpl":
        if not t.startswith("GIMP Palette"):
            raise ValueError("This .gpl file is not a GIMP palette")
        rows = []
        for ln in t.splitlines()[1:]:
            if ln.lower().startswith("name:"):
                name = ln[5:].strip() or name
            m = re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)\s*(.*)$", ln)
            if m:
                rows.append((tuple(min(int(v), 255) for v in m.groups()[:3]), m.group(4).strip()))
        sections, order = {}, []
        for c, label in rows:
            m = re.match(r"(.*\S)\s+\d+$", label)
            if not m:
                return name, [("Imported", [c for c, _ in rows])], False
            if m.group(1) not in sections:
                order.append(m.group(1))
            sections.setdefault(m.group(1), []).append(c)
        return name, [(n, sections[n]) for n in order], True
    else:
        raise ValueError(f"'{kind}' is not a palette type. Use .gpl, .hex, .png, .pal or .ase")
    if not cols:
        raise ValueError("No colors were found in that file")
    return name, [("Imported", cols)], False


def _ase(b):
    if b[:4] != b"ASEF":
        raise ValueError("This .ase file is not an Adobe swatch file")
    count, p, out, loose, current, grouped = struct.unpack_from(">I", b, 8)[0], 12, [], [], None, False
    for _ in range(count):
        kind, size = struct.unpack_from(">HI", b, p)
        d = b[p + 6:p + 6 + size]
        p += 6 + size
        if kind == 0xC002:
            current = None
            continue
        n = struct.unpack_from(">H", d)[0]
        label = d[2:2 + n * 2].decode("utf-16-be", "replace").rstrip("\0")
        q = 2 + n * 2
        if kind == 0xC001:
            current, grouped = [], True
            out.append((label, current))
        elif kind == 1:
            model = d[q:q + 4]
            if model == b"RGB ":
                c = struct.unpack_from(">3f", d, q + 4)
            elif model == b"Gray":
                c = struct.unpack_from(">f", d, q + 4) * 3
            elif model == b"CMYK":
                x = struct.unpack_from(">4f", d, q + 4)
                c = tuple((1 - v) * (1 - x[3]) for v in x[:3])
            else:
                continue
            (loose if current is None else current).append(tuple(int(round(min(max(v, 0), 1) * 255)) for v in c))
    if loose:
        out.append(("Imported", loose))
    out = [(n, c) for n, c in out if c]
    if not out:
        raise ValueError("No RGB colors were found in that swatch file")
    return out, grouped
