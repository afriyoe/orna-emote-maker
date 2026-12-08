"""Check a finished .rbxanim the way Roblox plays it, on two bodies: blocky R15 and a tall human
(official mannequin proportions). Reports, in % of frames:
  tembus            elbow / forearm / hand / upper arm inside the torso or head
  putar             a limb twisted about itself beyond what a human joint allows (spinning arm/leg)
  siku_lutut_salah  elbow bending backwards/sideways, knee bending forwards/sideways
  lompatan          a part turning > 35 deg between two frames (snap)
Usage: python tools/rbxcheck.py file.rbxanim [...]"""
from __future__ import annotations

import json
import math
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from r15body import BODIES, arm_hits  # noqa: E402

PARTS = ["LowerTorso", "UpperTorso", "Head", "LeftUpperArm", "LeftLowerArm", "LeftHand", "RightUpperArm",
         "RightLowerArm", "RightHand", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot", "RightUpperLeg",
         "RightLowerLeg", "RightFoot"]
PARENT = {"UpperTorso": "LowerTorso", "Head": "UpperTorso", "LeftUpperArm": "UpperTorso",
          "LeftLowerArm": "LeftUpperArm", "LeftHand": "LeftLowerArm", "RightUpperArm": "UpperTorso",
          "RightLowerArm": "RightUpperArm", "RightHand": "RightLowerArm", "LeftUpperLeg": "LowerTorso",
          "LeftLowerLeg": "LeftUpperLeg", "LeftFoot": "LeftLowerLeg", "RightUpperLeg": "LowerTorso",
          "RightLowerLeg": "RightUpperLeg", "RightFoot": "RightLowerLeg"}
C = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)      # Roblox (x, y up, z back) -> Blender (x, y front, z up)
TWIST_LIM = {"UpperArm": 110, "LowerArm": 95, "Hand": 85, "UpperLeg": 60, "LowerLeg": 30, "Foot": 35}


def load_rotations(path):
    d = json.loads(zlib.decompress(Path(path).read_bytes()))
    out = []
    for kf in d["kfs"]:
        fr = {}
        for p in PARTS:
            v = kf["kf"].get(p)
            Rr = np.eye(3) if v is None else np.array(v[0][3:]).reshape(3, 3)
            fr[p] = C @ Rr @ C.T
        out.append(fr)
    return out


def twist_deg(R):
    """Rotation of a part about its own long axis (z in Blender = along the hanging limb)."""
    w = math.sqrt(max(1 + R[0, 0] + R[1, 1] + R[2, 2], 1e-12)) / 2
    z = (R[1, 0] - R[0, 1]) / (4 * w) if w > 1e-6 else 0.0
    return math.degrees(2 * math.atan2(abs(z), w))


def arm_twist_deg(R, side):
    """Upper-arm twist relative to an untwisted swing from the T-pose (arm out to the side)."""
    out = np.array([-1.0, 0, 0]) if side == "Left" else np.array([1.0, 0, 0])
    d = R @ np.array([0, 0, -1.0])
    c = float(np.dot(out, d))
    ax = np.cross(out, d)
    if np.linalg.norm(ax) < 1e-6:
        return 0.0 if c > 0 else 180.0
    ax /= np.linalg.norm(ax); ang = math.acos(max(-1.0, min(1.0, c)))
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    Rs = np.eye(3) + math.sin(ang) * K + (1 - math.cos(ang)) * K @ K     # swing out -> d
    y0 = Rs @ np.array([0, 1.0, 0]); y0 -= d * np.dot(y0, d)
    y = R @ np.array([0, 1.0, 0]); y -= d * np.dot(y, d)
    if np.linalg.norm(y0) < 1e-6 or np.linalg.norm(y) < 1e-6:
        return 0.0
    y0 /= np.linalg.norm(y0); y /= np.linalg.norm(y)
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(y0, y))))))


def check(path) -> dict:
    frames = load_rotations(path)
    n = len(frames)
    cnt = {"tembus": {}, "putar": {}, "siku_lutut_salah": {}, "lompatan": {}}
    bad = set()
    prev_world = None

    def add(kind, key, i):
        cnt[kind][key] = cnt[kind].get(key, 0) + 1
        bad.add(i)

    for i, fr in enumerate(frames):
        world = {"LowerTorso": fr["LowerTorso"]}
        for p in PARTS[1:]:
            world[p] = world[PARENT[p]] @ fr[p]
        Rlow = fr["UpperTorso"].T                       # LowerTorso relative to the chest
        for side in ("Left", "Right"):
            Ru = fr[side + "UpperArm"]; Rf = Ru @ fr[side + "LowerArm"]; Rh = Rf @ fr[side + "Hand"]
            for part in arm_hits(side, Ru, Rf, Rh, Rlow):
                add("tembus", side + part, i)
            for part, lim in TWIST_LIM.items():
                Rp_ = fr[side + part]
                t = arm_twist_deg(Rp_, side) if part == "UpperArm" else twist_deg(Rp_)
                if t > lim:
                    add("putar", side + part, i)
            for part, front in (("LowerArm", True), ("LowerLeg", False)):
                d = fr[side + part] @ np.array([0, 0, -1.0])     # lower part direction, upper part frame
                bend = math.degrees(math.acos(max(-1.0, min(1.0, -d[2]))))
                if bend > 20:
                    fwd = d[1] if front else -d[1]
                    side_ratio = abs(d[0]) / max(1e-6, math.hypot(d[0], d[1]))
                    if fwd < -0.1 or side_ratio > 0.8:
                        add("siku_lutut_salah", side + part, i)
        if prev_world is not None:
            for p in PARTS[1:]:
                rel = prev_world[p].T @ world[p]
                ang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(rel) - 1) / 2))))
                if ang > 35:
                    add("lompatan", p, i)
        prev_world = world
    out = {k: {kk: round(100 * vv / n, 1) for kk, vv in sorted(v.items())} for k, v in cnt.items()}
    out["frame_bermasalah_persen"] = round(100 * len(bad) / max(n, 1), 1)
    out["frames"] = n
    return out


def summary(res: dict) -> dict:
    """Worst value per category (for the dashboard)."""
    return {k: max(res[k].values()) if res[k] else 0.0 for k in ("tembus", "putar", "siku_lutut_salah", "lompatan")}


if __name__ == "__main__":
    for f in sys.argv[1:]:
        r = check(f)
        print(Path(f).name, json.dumps(summary(r)), "frame bermasalah", r["frame_bermasalah_persen"], "%")
        print("   ", json.dumps({k: r[k] for k in ("tembus", "putar", "siku_lutut_salah", "lompatan")}))
