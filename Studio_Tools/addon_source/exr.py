"""Reads the uncompressed multilayer EXR files that Blender writes during a capture."""
import json
import struct
import numpy as np

_TYPES = {0: ("<u4", 4), 1: ("<f2", 2), 2: ("<f4", 4)}


def _cstr(b, p):
    e = b.index(b"\0", p)
    return b[p:e].decode("utf-8", "replace"), e + 1


def read(path):
    """Returns ({channel name: float array, top row first}, {header name: text})."""
    with open(path, "rb") as fh:
        b = fh.read()
    if b[:4] != b"\x76\x2f\x31\x01":
        raise RuntimeError("The capture file is not an EXR image")
    if struct.unpack_from("<I", b, 4)[0] & 0x1A00:
        raise RuntimeError("Unexpected EXR layout (tiled, deep or multi-part)")
    p, chans, text, window, comp = 8, [], {}, None, None
    while b[p]:
        name, p = _cstr(b, p)
        kind, p = _cstr(b, p)
        size = struct.unpack_from("<I", b, p)[0]
        p += 4
        d = b[p:p + size]
        p += size
        if kind == "chlist":
            q = 0
            while d[q]:
                c, q = _cstr(d, q)
                chans.append((c, struct.unpack_from("<I", d, q)[0]))
                q += 16
        elif name == "dataWindow":
            window = struct.unpack("<4i", d)
        elif name == "compression":
            comp = d[0]
        elif kind == "string":
            text[name] = d.decode("utf-8", "replace")
    p += 1
    if comp != 0:
        raise RuntimeError("The capture file is compressed, which was not expected")
    x0, y0, x1, y1 = window
    w, h = x1 - x0 + 1, y1 - y0 + 1
    line = sum(_TYPES[t][1] for _, t in chans) * w
    offs = np.frombuffer(b, "<u8", h, p)
    raw = np.empty((h, line), np.uint8)
    for o in offs:
        o = int(o)
        y, n = struct.unpack_from("<ii", b, o)
        raw[y - y0] = np.frombuffer(b, np.uint8, n, o + 8)
    out, q = {}, 0
    for c, t in chans:
        dt, sz = _TYPES[t]
        out[c] = raw[:, q:q + sz * w].copy().view(dt)
        q += sz * w
    return out, text


def layer(chans, name, ends):
    """Stacks channels such as X, Y, Z of one pass. Returns None when the pass is missing."""
    got = [chans.get(f"{name}.{e}") for e in ends]
    if any(g is None for g in got):
        return None
    return np.dstack(got).astype(np.float32) if len(got) > 1 else got[0].astype(np.float32)


def crypto_names(text, layer_name):
    """{id bits: name} for one Cryptomatte layer, read from the file's own list."""
    for k, v in text.items():
        if k.startswith("cryptomatte/") and k.endswith("/name") and v == layer_name:
            m = json.loads(text.get(k[:-4] + "manifest", "{}") or "{}")
            out = {}
            for n, h in m.items():
                i = int(h, 16)
                if (i >> 23) & 255 in (0, 255):      # Blender flips one bit so the id is a valid float
                    i ^= 1 << 23
                out[i] = n
            return out
    return {}
