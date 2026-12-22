"""Writes sheets, the data file and Godot's SpriteFrames file."""
import hashlib
import json
import os
import struct
import zlib
import numpy as np

LOOPS = {"ONCE": 0, "LOOP": 1, "PINGPONG": 2}


def png(path, a):
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    kind = {4: 6, 3: 2}[a.shape[2]]
    raw = np.empty((h, 1 + w * a.shape[2]), np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = a.reshape(h, -1)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, kind, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw.tobytes(), 6)) + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def digest(path):
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()


def layout(dirs, frames, fw, fh, limit):
    """Pages of a sheet, in reading order: every frame of a direction, then the next direction.
    Returns [dict(first, count, columns, rows, per_row)]. Pages are only split between directions."""
    cols = limit // fw
    if cols < 1 or fh > limit:
        raise ValueError(f"One frame is {fw} x {fh} pixels, which is larger than the largest picture ({limit}). "
                         "Lower the pixels per meter, or raise Largest Picture in the Style tab")
    rows = limit // fh
    if frames <= cols:
        wide = cols // frames                                     # directions that fit side by side
        per = 1
        while per * 2 <= wide and -(-dirs // per) > rows:
            per *= 2
        if -(-dirs // per) > rows:
            per = wide
        fit = per * rows
        out = []
        for first in range(0, dirs, fit):
            n = min(fit, dirs - first)
            p = min(per, n)
            out.append(dict(first=first, count=n, columns=p * frames, rows=-(-n // p), per_row=p))
        return out
    lines = -(-frames // cols)                                    # one direction needs several rows
    if lines > rows:
        raise ValueError(f"One direction has {frames} frames of {fw} x {fh} pixels, too many for a {limit} picture. "
                         "Set Frame Step to 2, or raise Largest Picture in the Style tab")
    out, first = [], 0
    while first < dirs:
        n = min(max(1, cols * rows // frames), dirs - first)
        out.append(dict(first=first, count=n, columns=cols, rows=-(-n * frames // cols), per_row=0))
        first += n
    return out


def build(page, cells, frames, fw, fh):
    """cells[direction][frame] -> one picture."""
    sheet = np.zeros((page["rows"] * fh, page["columns"] * fw, 4), np.uint8)
    for d in range(page["count"]):
        for f in range(frames):
            row, col = divmod(d * frames + f, page["columns"])
            sheet[row * fh:(row + 1) * fh, col * fw:(col + 1) * fw] = cells[page["first"] + d][f]
    return sheet


def godot_root(folder):
    """The folder with project.godot in it, above this one."""
    p = os.path.abspath(folder)
    while True:
        if os.path.isfile(os.path.join(p, "project.godot")):
            return p
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up


def tres(path, res_folder, anims, dir_names, fw, fh, single):
    """anims: [(name, frames, fps, loop, [(file, page)])]"""
    ext, sub, out = [], [], []
    for name, frames, fps, loop, pages in anims:
        for file, page in pages:
            eid = str(len(ext) + 1)
            ext.append(f'[ext_resource type="Texture2D" path="{res_folder.rstrip("/")}/{file}" id="{eid}"]')
            for d in range(page["count"]):
                got = []
                for f in range(frames):
                    row, col = divmod(d * frames + f, page["columns"])
                    sid = f"f{len(sub)}"
                    sub.append(f'[sub_resource type="AtlasTexture" id="{sid}"]\natlas = ExtResource("{eid}")\n'
                               f"region = Rect2({col * fw}, {row * fh}, {fw}, {fh})\n")
                    got.append('{\n"duration": 1.0,\n"texture": SubResource("%s")\n}' % sid)
                full = (name if single else f"{name}_{dir_names[page['first'] + d]}").replace("\\", "").replace('"', "")
                out.append('{\n"frames": [%s],\n"loop": %d,\n"name": &"%s",\n"speed": %s\n}'
                           % (", ".join(got), LOOPS[loop], full, repr(float(fps))))
    res_folder = res_folder.replace('"', "")
    with open(path, "w", encoding="utf-8", newline="\n") as fh_:
        fh_.write('[gd_resource type="SpriteFrames" format=3]\n\n' + "\n".join(ext) + "\n\n" + "\n".join(sub)
                  + "\n[resource]\nanimations = [" + ", ".join(out) + "]\n")


def gif(path, frames, fps, bg=(70, 72, 84)):
    """A simple looping preview. frames: list of RGBA arrays of one size."""
    flat = []
    for a in frames:
        al = a[..., 3:].astype(float) / 255
        flat.append(np.rint(a[..., :3] * al + np.array(bg) * (1 - al)).astype(np.uint8))
    u = np.unique(np.concatenate([f.reshape(-1, 3) for f in flat]), axis=0)
    if len(u) > 128:                                              # 7-bit colors keep the file simple
        from . import pixels
        u = pixels.reduce_colors(np.concatenate([f.reshape(-1, 3) for f in flat]), 128)
    h, w = flat[0].shape[:2]
    pal = np.zeros((128, 3), np.uint8)
    pal[:len(u)] = u
    out = [b"GIF89a", struct.pack("<HHBBB", w, h, 0xF6, 0, 0), pal.tobytes(), b"\x21\xff\x0bNETSCAPE2.0\x03\x01\0\0\0"]
    uf = u.astype(int)
    for f in flat:
        px = f.reshape(-1, 3).astype(int)
        codes, inv = np.unique(px, axis=0, return_inverse=True)
        near = np.array([((uf - c) ** 2).sum(1).argmin() for c in codes])
        idx = near[inv.ravel()]
        # codes stay 8 bits wide when the table is cleared before it grows past 256
        n = 126
        rows = -(-len(idx) // n)
        padded = np.full(rows * n, -1)
        padded[:len(idx)] = idx
        grid = np.hstack([np.full((rows, 1), 128), padded.reshape(rows, n)]).ravel()
        data = np.append(grid[grid >= 0], 129).astype(np.uint8).tobytes()
        out.append(b"\x21\xf9\x04\x04" + struct.pack("<H", max(2, round(100 / fps))) + b"\0\0")
        out.append(b"\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0) + b"\x07")
        out += [bytes([len(data[i:i + 255])]) + data[i:i + 255] for i in range(0, len(data), 255)] + [b"\0"]
    with open(path, "wb") as fh:
        fh.write(b"".join(out) + b"\x3b")


def old_files(json_path):
    """Files from an earlier render that were edited by hand since."""
    try:
        with open(json_path, encoding="utf-8") as fh:
            files = json.load(fh).get("files", {})
    except (OSError, ValueError):
        return []
    folder = os.path.dirname(json_path)
    out = []
    for name, sha in files.items():
        p = os.path.join(folder, name)
        if os.path.isfile(p) and digest(p) != sha:
            out.append(name)
    return out
