"""Writes pictures: sheets, previews and videos."""
import hashlib
import json
import os
import struct
import zlib
import numpy as np

TOOL = "Studio Tools 3.4"


def about(frames, dirs, fw, fh, fps, loop, columns):
    """The layout, written inside the PNG, so a sheet can be read without its data file. dirs: [(name, label, angle)]"""
    return {"format": "studio_sheet", "frames": frames, "directions": len(dirs), "direction_names": [d[1] for d in dirs],
            "direction_angles": [round(d[2], 4) for d in dirs], "frame_width": fw, "frame_height": fh, "columns": columns,
            "fps": round(fps, 4), "loop": loop.lower()}


def png(path, a, info=None):
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    kind = {4: 6, 3: 2}[a.shape[2]]
    raw = np.empty((h, 1 + w * a.shape[2]), np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = a.reshape(h, -1)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, kind, 0, 0, 0))
            + (chunk(b"tEXt", b"Studio Tools\0" + json.dumps(info).encode("ascii")) if info else b"")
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


def video(path, folder, count, fps, w, h):
    """Turns numbered pictures (0001.png) into an MP4, with Blender's own video writer."""
    import bpy
    t = bpy.data.scenes.new("Studio Tools Video")
    try:
        t.view_settings.view_transform = "Standard"
        t.display_settings.display_device = "sRGB"
        r = t.render
        r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
        r.fps, r.fps_base = fps, 1
        t.frame_start, t.frame_end = 1, count
        r.use_sequencer, r.use_compositing = True, False
        ed = t.sequence_editor_create()
        strip = ed.strips.new_image("Spin", os.path.join(folder, "0001.png"), 1, 1)
        for i in range(2, count + 1):
            strip.elements.append(f"{i:04d}.png")
        strip.frame_final_duration = count
        im = r.image_settings
        im.media_type = "VIDEO"
        im.file_format = "FFMPEG"
        f = r.ffmpeg
        f.format, f.codec, f.constant_rate_factor, f.gopsize = "MPEG4", "H264", "HIGH", fps
        f.audio_codec = "NONE"
        r.use_file_extension = False
        r.filepath = path
        with bpy.context.temp_override(scene=t):
            bpy.ops.render.render(animation=True)
        if not os.path.isfile(path):
            raise RuntimeError("Blender could not write the video")
    finally:
        bpy.data.scenes.remove(t)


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
