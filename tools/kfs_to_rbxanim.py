"""Turn a Roblox KeyframeSequence (.rbxm from the asset server) into the same JSON format as our
.rbxanim files (one CFrame per part per frame at 30 fps), so official emotes can be measured with
tools/rbxcheck.py and played on our rigs with tools/rbxview.py. For learning/comparison only."""
from __future__ import annotations

import json
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rbxm  # noqa: E402

PARTS = ["LowerTorso", "UpperTorso", "Head", "LeftUpperArm", "LeftLowerArm", "LeftHand", "RightUpperArm",
         "RightLowerArm", "RightHand", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot", "RightUpperLeg",
         "RightLowerLeg", "RightFoot"]


def _quat(R):
    t = np.trace(R)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2; w = 0.25 * s
        x = (R[2, 1] - R[1, 2]) / s; y = (R[0, 2] - R[2, 0]) / s; z = (R[1, 0] - R[0, 1]) / s
    else:
        i = int(np.argmax(np.diag(R)))
        if i == 0:
            s = np.sqrt(1 + R[0, 0] - R[1, 1] - R[2, 2]) * 2; w = (R[2, 1] - R[1, 2]) / s; x = 0.25 * s
            y = (R[0, 1] + R[1, 0]) / s; z = (R[0, 2] + R[2, 0]) / s
        elif i == 1:
            s = np.sqrt(1 + R[1, 1] - R[0, 0] - R[2, 2]) * 2; w = (R[0, 2] - R[2, 0]) / s
            x = (R[0, 1] + R[1, 0]) / s; y = 0.25 * s; z = (R[1, 2] + R[2, 1]) / s
        else:
            s = np.sqrt(1 + R[2, 2] - R[0, 0] - R[1, 1]) * 2; w = (R[1, 0] - R[0, 1]) / s
            x = (R[0, 2] + R[2, 0]) / s; y = (R[1, 2] + R[2, 1]) / s; z = 0.25 * s
    q = np.array([w, x, y, z]); return q / np.linalg.norm(q)


def _mat(q):
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _slerp(a, b, t):
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        q = a + (b - a) * t; return q / np.linalg.norm(q)
    th = np.arccos(d); return (np.sin((1 - t) * th) * a + np.sin(t * th) * b) / np.sin(th)


def _ease(t, style, direction):
    # EasingStyle: 0 Linear, 1 Constant, 2 Elastic, 3 Cubic, 4 Bounce (Pose enums); approximate
    if style == 1:
        return 0.0
    if style == 3:
        if direction == 0:   # In
            return t ** 3
        if direction == 1:   # Out
            return 1 - (1 - t) ** 3
        return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
    return t


def convert(src: Path, fps: int = 30):
    ins = rbxm.read(src.read_bytes())
    seq = [i for i in ins if i.cls == "KeyframeSequence"]
    if not seq:
        if any(i.cls == "CurveAnimation" for i in ins):
            return convert_curves(ins, fps)
        raise SystemExit("no KeyframeSequence")
    seq = seq[0]
    tracks: dict[str, list] = {p: [] for p in PARTS}
    for kf in seq.children:
        if kf.cls != "Keyframe":
            continue
        t = float(kf.props.get("Time", 0.0))
        stack = list(kf.children)
        while stack:
            p = stack.pop()
            if p.cls != "Pose":
                continue
            stack += p.children
            if p.name in tracks and "CFrame" in p.props and float(p.props.get("Weight", 1.0)) > 0:
                pos, R = p.props["CFrame"]
                tracks[p.name].append((t, pos, _quat(R), int(p.props.get("EasingStyle", 0)), int(p.props.get("EasingDirection", 0))))
    length = max([k[0] for v in tracks.values() for k in v] + [0.0])
    n = max(2, int(round(length * fps)) + 1)
    frames = []
    for f in range(n):
        t = f / fps; kfd = {}
        for p, keys in tracks.items():
            if not keys:
                continue
            keys.sort(key=lambda k: k[0])
            if t <= keys[0][0]:
                pos, q = keys[0][1], keys[0][2]
            elif t >= keys[-1][0]:
                pos, q = keys[-1][1], keys[-1][2]
            else:
                j = next(i for i in range(len(keys) - 1) if keys[i][0] <= t <= keys[i + 1][0])
                a, b = keys[j], keys[j + 1]
                u = (t - a[0]) / max(b[0] - a[0], 1e-6)
                u = _ease(u, a[3], a[4])
                pos = a[1] + (b[1] - a[1]) * u; q = _slerp(a[2], b[2], u)
            R = _mat(q)
            kfd[p] = [list(map(float, pos)) + list(map(float, R.reshape(9)))]
        frames.append({"t": t, "kf": kfd})
    return {"kfs": frames, "export_info": {"source": str(src.name), "loop": bool(seq.props.get("Loop", True)),
                                            "length": length}}


TICKS = 2400.0


def _float_curve(raw: bytes):
    """FloatCurve.ValuesAndTimes -> (times_s, values, modes, tangents_left, tangents_right)."""
    import struct
    if not raw or len(raw) < 16:
        return None
    ver, n = struct.unpack_from("<II", raw, 0)
    if n == 0:
        return None
    o = 8; vals = []; modes = []; tl = []; tr = []
    per = (len(raw) - 16 - 4 * n) // n          # bytes per key (14 with tangents, 6 without)
    for _ in range(n):
        mode, flags = raw[o], raw[o + 1]
        v = struct.unpack_from("<f", raw, o + 2)[0]
        a = b = 0.0
        if per >= 14:
            a, b = struct.unpack_from("<ff", raw, o + 6)
        o += per; vals.append(v); modes.append(mode); tl.append(a); tr.append(b)
    o += 4
    nt = struct.unpack_from("<I", raw, o)[0]; o += 4
    ts = [struct.unpack_from("<I", raw, o + 4 * i)[0] / TICKS for i in range(min(nt, n))]
    return np.array(ts), np.array(vals), modes, np.array(tl), np.array(tr)


def _eval(c, t):
    if c is None:
        return 0.0
    ts, vs, modes, tl, tr = c
    if t <= ts[0]:
        return float(vs[0])
    if t >= ts[-1]:
        return float(vs[-1])
    j = int(np.searchsorted(ts, t) - 1)
    dt = ts[j + 1] - ts[j]; u = (t - ts[j]) / max(dt, 1e-9)
    m = modes[j]
    if m == 0:
        return float(vs[j])
    if m == 2:      # cubic hermite, tangents in units per second
        p0, p1, m0, m1 = vs[j], vs[j + 1], tr[j] * dt, tl[j + 1] * dt
        u2, u3 = u * u, u * u * u
        return float((2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * m0 + (-2 * u3 + 3 * u2) * p1 + (u3 - u2) * m1)
    return float(vs[j] + (vs[j + 1] - vs[j]) * u)


def _rx(a):
    c, s = np.cos(a), np.sin(a); return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _ry(a):
    c, s = np.cos(a), np.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _rz(a):
    c, s = np.cos(a), np.sin(a); return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


ORDERS = {0: "XYZ", 1: "XZY", 2: "YZX", 3: "YXZ", 4: "ZXY", 5: "ZYX"}


def convert_curves(ins, fps: int = 30):
    ca = [i for i in ins if i.cls == "CurveAnimation"][0]
    tracks = {}
    for f in ins:
        if f.cls != "Folder" or f.name not in PARTS:
            continue
        tr = {"pos": [None] * 3, "rot": [None] * 3, "order": 0}
        for ch in f.children:
            if ch.cls == "Vector3Curve":
                for fc in ch.children:
                    if fc.cls == "FloatCurve" and fc.name in "XYZ":
                        tr["pos"]["XYZ".index(fc.name)] = _float_curve(fc.props.get("ValuesAndTimes", b""))
            elif ch.cls == "EulerRotationCurve":
                tr["order"] = int(ch.props.get("RotationOrder", 0))
                for fc in ch.children:
                    if fc.cls == "FloatCurve" and fc.name in "XYZ":
                        tr["rot"]["XYZ".index(fc.name)] = _float_curve(fc.props.get("ValuesAndTimes", b""))
        tracks[f.name] = tr
    ends = [c[0][-1] for tr in tracks.values() for c in tr["pos"] + tr["rot"] if c is not None]
    length = max(ends + [0.0])
    n = max(2, int(round(length * fps)) + 1)
    frames = []
    M = {"X": _rx, "Y": _ry, "Z": _rz}
    for fi in range(n):
        t = fi / fps; kfd = {}
        for p, tr in tracks.items():
            pos = [_eval(c, t) for c in tr["pos"]]
            ang = [_eval(c, t) for c in tr["rot"]]
            R = np.eye(3)
            for ax in ORDERS.get(tr["order"], "XYZ"):
                R = R @ M[ax](ang["XYZ".index(ax)])
            kfd[p] = [pos + list(map(float, R.reshape(9)))]
        frames.append({"t": t, "kf": kfd})
    return {"kfs": frames, "export_info": {"loop": bool(ca.props.get("Loop", True)), "length": length, "format": "curve"}}


if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    d = convert(src)
    dst.write_bytes(zlib.compress(json.dumps(d).encode()))
    print(dst, len(d["kfs"]), "frames", round(d["export_info"]["length"], 2), "s")
