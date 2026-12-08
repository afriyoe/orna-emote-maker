"""R15 bodies used to keep emotes clean on EVERY avatar (Blender axes: x = character's right,
y = front, z = up). Roblox plays an emote as rotations of body parts relative to their parent, applied
about each avatar's own joints. So a pose is checked on two very different bodies at once:
  - blocky : the classic R15 (wide torso, arms hanging outside it, shoulder joint at the torso edge)
  - tall   : a realistic human (official Roblox mannequin proportions, narrow torso, arms at the sides)
A pose that is clean on both is clean on normal avatars."""
from __future__ import annotations

import numpy as np

SIDES = ("Left", "Right")


def _mk(J, seg, torso, head):
    J = {k: np.array(v, float) for k, v in J.items()}
    for n in ("UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot"):
        x, y, z = J["Left" + n]
        J["Right" + n] = np.array((-x, y, z))
    segs = {}
    for side, sg in (("Right", 1), ("Left", -1)):
        for n, (a, b, r) in seg.items():
            segs[side + n] = (np.array((a[0] * sg, a[1], a[2])), np.array((b[0] * sg, b[1], b[2])), r)
    return {"J": J, "segs": segs, "torso": torso, "head": (np.array(head[0], float), head[1])}


BODIES = {
    # x, y(front), z(up). Torso pieces: (x0, x1, z0, z1, half_depth, frame "up"/"low")
    "blocky": _mk(
        {"LowerTorso": (0, 0, 2.0), "UpperTorso": (0, 0, 2.4), "Head": (0, 0, 3.8),
         "LeftUpperArm": (-1.0, 0, 3.76), "LeftLowerArm": (-1.5, 0, 3.03), "LeftHand": (-1.5, 0, 2.28),
         "LeftUpperLeg": (-0.5, 0, 2.0), "LeftLowerLeg": (-0.5, 0, 1.2), "LeftFoot": (-0.5, 0, 0.5)},
        {"UpperArm": ((1.5, 0, 3.6), (1.5, 0, 3.05), 0.45), "LowerArm": ((1.5, 0, 3.0), (1.5, 0, 2.3), 0.42),
         "Hand": ((1.5, 0, 2.25), (1.5, 0, 1.9), 0.38)},
        [(-1.0, 1.0, 2.4, 3.8, 0.5, "up"), (-1.0, 1.0, 1.8, 2.4, 0.5, "low")],
        ((0, 0, 4.4), 0.6)),
    "tall": _mk(
        {"LowerTorso": (0, 0, 3.66), "UpperTorso": (0, 0, 4.13), "Head": (0, 0, 5.85),
         "LeftUpperArm": (-0.79, 0, 5.42), "LeftLowerArm": (-0.79, 0, 4.44), "LeftHand": (-0.79, 0, 3.47),
         "LeftUpperLeg": (-0.41, 0, 3.51), "LeftLowerLeg": (-0.41, 0, 1.95), "LeftFoot": (-0.41, 0, 0.41)},
        {"UpperArm": ((0.79, 0, 5.3), (0.79, 0, 4.52), 0.17), "LowerArm": ((0.79, 0, 4.38), (0.79, 0, 3.55), 0.14),
         "Hand": ((0.79, 0, 3.45), (0.79, 0, 2.85), 0.12)},
        [(-0.62, 0.62, 4.5, 5.85, 0.33, "up"), (-0.55, 0.55, 4.13, 4.5, 0.28, "up"),
         (-0.55, 0.55, 3.95, 4.13, 0.28, "low"), (-0.68, 0.68, 3.25, 3.95, 0.30, "low")],
        ((0, 0, 6.35), 0.38)),
}


def _inside(B, q, r, Rlow):
    """q: point in UpperTorso-local coordinates (origin = UpperTorso joint)."""
    up = B["J"]["UpperTorso"]
    for (x0, x1, z0, z1, hd, fr) in B["torso"]:
        if fr == "up":
            loc = q + up
        else:   # LowerTorso piece, turned relative to the chest (waist joint = UpperTorso joint)
            loc = Rlow.T @ q + up
        if x0 + r * 0.5 < loc[0] < x1 - r * 0.5 and z0 < loc[2] < z1 and abs(loc[1]) < hd - r * 0.3:
            return True
    hc, hr = B["head"]
    return float(np.linalg.norm(q - (hc - up))) < hr


def arm_points(B, side, Ru, Rf, Rh):
    """Collision points of one arm, UpperTorso-local. Ru, Rf, Rh: part rotations relative to the chest."""
    J = B["J"]; up = J["UpperTorso"]
    sh = J[side + "UpperArm"] - up
    el = sh + Ru @ (J[side + "LowerArm"] - J[side + "UpperArm"])
    wr = el + Rf @ (J[side + "Hand"] - J[side + "LowerArm"])
    pts = []
    for part, R, origin, joint in (("UpperArm", Ru, sh, side + "UpperArm"), ("LowerArm", Rf, el, side + "LowerArm"),
                                   ("Hand", Rh, wr, side + "Hand")):
        a, b, r = B["segs"][side + part]
        A = origin + R @ (a - J[joint]); Bp = origin + R @ (b - J[joint])
        ts = (0.45, 0.75, 1.0) if part == "UpperArm" else (0.0, 0.5, 1.0)
        pts += [(part, A + (Bp - A) * t, r) for t in ts]
    return pts


def arm_hits(side, Ru, Rf, Rh, Rlow, bodies=("blocky", "tall")):
    """Names of the arm parts that go into the torso/head on any of the bodies."""
    Ru, Rf, Rh, Rlow = (np.array(m, float) for m in (Ru, Rf, Rh, Rlow))
    hit = set()
    for name in bodies:
        B = BODIES[name]
        for part, q, r in arm_points(B, side, Ru, Rf, Rh):
            if part not in hit and _inside(B, q, r, Rlow):
                hit.add(part)
    return hit
