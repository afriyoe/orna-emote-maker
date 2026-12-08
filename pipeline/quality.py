"""Pose quality checks on the animated rig (runs inside Blender): broken-looking elbows and arms
going through the body. Used by retarget.validate() and for testing.

- siku terbalik : the forearm bends *backwards* (past straight, towards the back of the upper arm)
- siku miring   : the forearm bends sideways relative to the upper arm (a real elbow is a hinge)
- tembus badan  : elbow / forearm / wrist / hand end is inside the torso
"""
from __future__ import annotations

import numpy as np
from mathutils import Vector


def torso_boxes(arm, shrink: float = 0.15, bins: int = 8):
    """Per torso bone: the body mesh as stacked elliptic slices in the bone's local frame
    (y = along the torso; per slice: centre and half-size in x (sideways) and z (front/back))."""
    boxes = {}
    for bone in ("UpperTorso", "LowerTorso"):
        objs = [o for o in arm.children if o.type == "MESH" and o.parent_type == "BONE" and o.parent_bone == bone]
        if not objs:
            continue
        # the mesh is rigidly attached to the bone: bone-local vertex positions do not depend on the pose
        inv = (arm.matrix_world @ arm.pose.bones[bone].matrix).inverted()
        P = np.array([(inv @ (o.matrix_world @ v.co))[:] for o in objs for v in o.data.vertices])
        y0, y1 = P[:, 1].min(), P[:, 1].max()
        edges = np.linspace(y0, y1, bins + 1)
        sl = []
        for i in range(bins):
            m = (P[:, 1] >= edges[i] - 1e-6) & (P[:, 1] <= edges[i + 1] + 1e-6)
            Q = P[m] if m.any() else P
            lo, hi = Q.min(0), Q.max(0)
            sl.append(((lo[0] + hi[0]) / 2, (hi[0] - lo[0]) / 2 * (1 - shrink),
                       (lo[2] + hi[2]) / 2, (hi[2] - lo[2]) / 2 * (1 - shrink)))
        boxes[bone] = {"y0": y0, "y1": y1, "edges": edges, "slices": np.array(sl)}
    return boxes


def slice_test(box, q, margin: float = 0.0):
    """(inside?, dx, dz, slice) for a bone-local point q."""
    if not (box["y0"] <= q[1] <= box["y1"]):
        return False, 0.0, 0.0, None
    i = int(np.clip(np.searchsorted(box["edges"], q[1]) - 1, 0, len(box["slices"]) - 1))
    cx, hx, cz, hz = box["slices"][i]
    dx, dz = (q[0] - cx) / (hx + margin), (q[2] - cz) / (hz + margin)
    return dx * dx + dz * dz <= 1.0, dx, dz, (cx, hx, cz, hz)


def _inside(arm, boxes, p_world) -> bool:
    for bone, box in boxes.items():
        M = (arm.matrix_world @ arm.pose.bones[bone].matrix).inverted()
        if slice_test(box, (M @ p_world)[:])[0]:
            return True
    return False


def hand_tips(arm) -> dict:
    """Fingertip of each hand mesh, in the hand bone's local frame (farthest vertex from the wrist)."""
    tips = {}
    for side in ("Left", "Right"):
        bone = f"{side}Hand"
        objs = [o for o in arm.children if o.type == "MESH" and o.parent_type == "BONE" and o.parent_bone == bone]
        inv = (arm.matrix_world @ arm.pose.bones[bone].matrix).inverted()
        pts = [inv @ (o.matrix_world @ v.co) for o in objs for v in o.data.vertices]
        if pts:     # robust "farthest": 98th percentile distance (a stray vertex must not decide)
            pts.sort(key=lambda p: p.length)
            tips[side] = pts[int(0.98 * (len(pts) - 1))]
        else:
            tips[side] = Vector((0, arm.data.bones[bone].length, 0))
    return tips


def foot_points(arm) -> dict:
    """Heel and toe of each foot mesh at rest (armature space) and the rest heel->toe direction (flat).
    Feet are posed from these, so the sole stays on the floor for any rig (blocky, Rthro, ...)."""
    out = {}
    inv = arm.matrix_world.inverted()
    for side, s in (("Left", "L"), ("Right", "R")):
        bone = f"{side}Foot"
        objs = [o for o in arm.children if o.type == "MESH" and o.parent_type == "BONE" and o.parent_bone == bone]
        pts = [inv @ (o.matrix_world @ v.co) for o in objs for v in o.data.vertices]
        head = arm.data.bones[f"FK_Foot.{s}"].head_local
        if not pts:
            f0 = Vector((0, 1, 0)); out[s] = {"f0": f0, "pts": [head + f0 * 0.3, head - f0 * 0.1]}
            continue
        zmin = min(p.z for p in pts)
        sole = [p for p in pts if p.z < zmin + 0.15] or pts
        ys = [p.y - head.y for p in sole]
        f0 = Vector((0, 1, 0)) if max(ys) >= -min(ys) else Vector((0, -1, 0))   # toes stick out further than the heel
        toe = max(sole, key=lambda p: (p - head).dot(f0)); heel = min(sole, key=lambda p: (p - head).dot(f0))
        out[s] = {"f0": f0, "pts": [toe.copy(), heel.copy()]}
    return out


def arm_frame_checks(arm, boxes, tips=None) -> dict:
    """Checks for the current frame. Returns {'terbalik': n_sides, 'miring': n_sides, 'tembus': n_sides}."""
    mw = arm.matrix_world; pb = arm.pose.bones
    out = {"terbalik": 0, "miring": 0, "tembus": 0}
    for side in ("Left", "Right"):
        ua, la, hd = pb[f"{side}UpperArm"], pb[f"{side}LowerArm"], pb[f"{side}Hand"]
        S, E, W = mw @ ua.head, mw @ la.head, mw @ hd.head
        y1 = (E - S).normalized(); y2 = (W - E).normalized()
        bend = y1.angle(y2) if y1.length and y2.length else 0.0
        if bend > np.radians(25):
            R = (mw @ ua.matrix).to_3x3().normalized()
            x, z = R.col[0], R.col[2]            # bone axes; front of the arm = -z (rig convention)
            p = y2 - y1 * y1.dot(y2)
            if p.length > 1e-6:
                p.normalize()
                if -p.dot(z) < -0.35:
                    out["terbalik"] += 1
                elif abs(p.dot(x)) > 0.8:
                    out["miring"] += 1
        tip = mw @ (hd.matrix @ tips[side]) if tips else mw @ hd.tail
        pts = [E, E.lerp(W, 0.5), W, W.lerp(tip, 0.5), tip]
        if boxes and any(_inside(arm, boxes, q) for q in pts):
            out["tembus"] += 1
    return out


def clip_checks(arm, sc) -> dict:
    boxes = torso_boxes(arm)
    tips = hand_tips(arm)
    tot = {"terbalik": 0, "miring": 0, "tembus": 0}
    n = 0
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        r = arm_frame_checks(arm, boxes, tips)
        for k in tot:
            tot[k] += 1 if r[k] else 0
        n += 1
    return {k: round(v / max(n, 1) * 100, 1) for k, v in tot.items()}   # % of frames
