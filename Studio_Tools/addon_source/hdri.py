"""Light from an HDRI: one sun that casts shadows, plus a soft sky worked out from the direction every surface faces."""
import filecmp
import math
import os
import shutil
import bpy
import numpy as np
from . import capture

LUM = np.array([.2126, .7152, .0722])
LOWEST = 25.0                                                       # a sun below this height would make endless shadows
_known = {}


def read(path, wide=1024):
    """Linear colors, top row first. Blender shrinks the picture by averaging, so a tiny bright sun keeps its power."""
    im = bpy.data.images.load(path, check_existing=False)
    try:
        if im.size[0] < 2:
            raise ValueError("Blender can't read this HDRI")
        w = min(wide, im.size[0])
        h, n = max(w // 2, 1), im.channels
        im.scale(w, h)
        a = np.empty(w * h * n, np.float32)
        im.pixels.foreach_get(a)
    finally:
        bpy.data.images.remove(im)
    a = a.reshape(h, w, n)[::-1]
    return np.clip(np.nan_to_num(a[..., :3] if n > 2 else a[..., :1].repeat(3, -1)), 0, 1e6).astype(float)


def directions(h, w):
    """Where every pixel of the panorama is, and how much of the sky it covers. Same mapping as Blender's Environment Texture."""
    phi, theta = math.pi - 2 * math.pi * (np.arange(w) + .5) / w, math.pi * (np.arange(h) + .5) / h
    st = np.sin(theta)[:, None]
    return (np.stack([st * np.cos(phi), st * np.sin(phi), np.repeat(np.cos(theta)[:, None], w, 1)], -1),
            np.repeat(st, w, 1) * (2 * math.pi / w) * (math.pi / h))


def basis(n):
    x, y, z = n[..., 0], n[..., 1], n[..., 2]
    return np.stack([np.full(x.shape, .282095), .488603 * y, .488603 * z, .488603 * x, 1.092548 * x * y, 1.092548 * y * z,
                     .315392 * (3 * z * z - 1), 1.092548 * x * z, .546274 * (x * x - y * y)], -1)


SOFT = np.array([1.] + [2 / 3] * 3 + [1 / 4] * 5)                     # what a matte surface does to light from all around


def analyse(path):
    """{sun: direction toward it, power: lamp energy per color, sky: 9 numbers per color}. Once per file, about half a second at 4K."""
    info = os.stat(path)
    key = path, info.st_mtime_ns, info.st_size
    if key not in _known:
        env = read(path)
        d, size = directions(*env.shape[:2])
        lum = env @ LUM
        s = d.reshape(-1, 3)[np.argmax(lum * (d[..., 2] > .03))]
        for _ in range(4):                                          # move to the middle of the bright spot
            w = lum * size * (d @ s > math.cos(math.radians(12)))
            s = (d * w[..., None]).sum((0, 1))
            s /= np.linalg.norm(s)
        far = np.degrees(np.arccos(np.clip(d @ s, -1, 1)))
        around = np.median(env[(far > 12) & (far < 21.6)], 0)
        extra = np.where((far <= 12)[..., None], np.maximum(env - around, 0), 0)
        if len(_known) > 3:
            _known.clear()
        _known[key] = dict(sun=s, power=(extra * size[..., None]).sum((0, 1)), sky=np.einsum("hwk,hwc,hw->kc", basis(d), env - extra, size) * SOFT[:, None])
    return _known[key]


def around_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.]])


def rig(view):
    """Rows: right, up, toward the viewer. `n @ rig(view)` turns the normals of a picture back into world directions."""
    return np.array([view.right, view.up, -view.forward])


def shine(sky, n, angle):
    """Light from the sky on surfaces that face n. angle = how far the light is turned: (sun_at or view.a) + Turn, in radians."""
    return np.maximum(basis(n @ around_z(angle)) @ sky, 0)


def toward(elevation, direction):
    e, d = math.radians(elevation), math.radians(direction)
    return np.array([math.cos(e) * math.sin(d), -math.cos(e) * math.cos(d), math.sin(e)])


def tuned(path, turn, bright, tilt, smooth):
    """Everything a capture needs. The brightness is evened out with a plain white ball seen by the same camera, never with the model,
    so every frame, direction and model of a game gets the same light."""
    q = analyse(path)
    s = q["sun"]
    el = max(math.degrees(math.asin(np.clip(s[2], -1, 1))), LOWEST)
    az = math.degrees(math.atan2(s[0], -s[1])) + turn               # same meaning as Sun Direction: 0 = from the camera, + = from the right
    v = capture.View(tilt, False, 1, 0)
    y, x = np.mgrid[40:-41:-1, -40:41] / 40
    k = x * x + y * y < .98
    n = np.stack([x[k], y[k], np.sqrt(1 - x[k] ** 2 - y[k] ** 2)], -1) @ rig(v)
    lum = (shine(q["sky"], n, math.radians(turn)) + np.maximum(n @ toward(el, az), 0)[:, None] * q["power"] / math.pi) @ LUM
    want = .4 + .7 * np.maximum(n @ toward(40, -35), 0)              # the default sun
    gain, off = want.mean() / max(lum.mean(), 1e-9), 0.0
    if not smooth:                                                  # keep the contrast close to the default sun's, so all shades get used
        a, b = np.percentile(lum, [4, 96])
        p, r = np.percentile(want, [4, 96])
        gain = np.clip((b - a) * gain, .65 * (r - p), r - p) / max(b - a, 1e-9)
        off = want.mean() - gain * lum.mean()
    power = q["power"] * gain * bright
    top = max(float(power.max()), 1e-6)
    return dict(elevation=el, direction=az, sun=top, sun_color=tuple(power / top), sky=q["sky"] * gain * bright,
                strength=gain * bright, shift=(off * bright) / .7, turn=math.radians(turn))


def adopt(path, style_file):
    """Keeps a copy in a folder named hdri beside the style file, so the game can move to another computer.
    Returns (the file to use, what went wrong)."""
    if not style_file or not os.path.isfile(path):
        return path, ""
    home = os.path.dirname(os.path.abspath(style_file))
    if os.path.normcase(os.path.realpath(path)).startswith(os.path.join(os.path.normcase(os.path.realpath(home)), "")):
        return path, ""                                             # already in the game's folder
    (name, ext), i, add = os.path.splitext(os.path.basename(path)), 1, ""
    try:
        os.makedirs(os.path.join(home, "hdri"), exist_ok=True)
        open(os.path.join(home, "hdri", ".gdignore"), "a").close()   # Godot doesn't need it
        while True:
            to = os.path.join(home, "hdri", name + add + ext)
            if not os.path.exists(to):
                shutil.copyfile(path, to + ".tmp")
                os.replace(to + ".tmp", to)
                return to, ""
            if filecmp.cmp(path, to, shallow=False):
                return to, ""
            i, add = i + 1, f"_{i + 1}"                             # another picture already has this name
    except OSError as e:
        return path, str(e)
