"""Step 3 (Blender / bpy): put the cleaned motion on the ORNA R15 rig, bake .rbxanim, validate.

Writes: ORNA_<name>.blend, ORNA_<name>.rbxanim, validation.json, joints.npz (for previews).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import zlib
from pathlib import Path

import numpy as np

import bpy
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import ARMATURE_NAME, FPS  # noqa: E402

FK = ["TORSO", "UpTorso", "LowTorso", "HEAD",
      "FK_UpperArm.L", "FK_LowerArm.L", "FK_Hand.L", "FK_UpperArm.R", "FK_LowerArm.R", "FK_Hand.R",
      "FK_UpperLeg.L", "FK_LowerLeg.L", "FK_Foot.L", "FK_UpperLeg.R", "FK_LowerLeg.R", "FK_Foot.R"]
SWITCHES = ("ARM_IK_FK.L", "ARM_IK_FK.R", "LEG_IK_FK.L", "LEG_IK_FK.R")
CHECK_PARTS = ["Head", "UpperTorso", "LowerTorso", "LeftHand", "RightHand", "LeftFoot", "RightFoot",
               "LeftLowerArm", "RightLowerArm", "LeftLowerLeg", "RightLowerLeg"]
UP = Vector((0, 0, 1))
REST_FOOT_Z = 0.05


def frame(xv: Vector, zv: Vector) -> Matrix:
    z = zv.normalized(); x = (xv - z * xv.dot(z)).normalized(); y = z.cross(x)
    return Matrix((x, y, z)).transposed()


class Retargeter:
    def __init__(self, arm):
        self.arm = arm; self.pb = arm.pose.bones; self.vl = bpy.context.view_layer
        self.prev_basis: dict[str, Matrix] = {}
        self.prev_hinge: dict[str, Vector] = {}
        # Body proportions come from the rig's rest pose (blocky R15, Rthro Normal, Rthro Slender, ...):
        # joint-to-joint vectors, so offsets like the blocky arm hanging outside the shoulder are included.
        B = arm.data.bones
        self.armgeo, self.leggeo = {}, {}
        for side in ("L", "R"):
            ua, la, hd = (B[f"FK_{n}.{side}"] for n in ("UpperArm", "LowerArm", "Hand"))
            o1 = la.head_local - ua.head_local
            o2 = hd.head_local - la.head_local
            self.armgeo[side] = {"o1": o1.copy(), "o2": o2.copy(), "l1": o1.length, "l2": o2.length,
                                 "half_w": abs(hd.head_local.x)}
            ul, ll, ft = (B[f"FK_{n}.{side}"] for n in ("UpperLeg", "LowerLeg", "Foot"))
            self.leggeo[side] = {"o1": ll.head_local - ul.head_local, "o2": ft.head_local - ll.head_local}
        self.torso_z = B["TORSO"].head_local.z
        self.rest_foot_z = min(B["FK_Foot.L"].tail_local.z, B["FK_Foot.R"].tail_local.z)

    def set_abs(self, name, R, loc=None):
        b = self.pb[name]
        M = R.to_4x4() @ b.bone.matrix_local
        M.translation = loc if loc is not None else b.matrix.translation
        b.matrix = M; self.vl.update()

    def swing(self, name, target: Vector):
        b = self.pb[name]
        if name in self.prev_basis:  # start from last frame's pose -> no twist/flip jumps
            b.matrix_basis = self.prev_basis[name]; self.vl.update()
        if target.length < 1e-6:
            return
        M = b.matrix.copy()
        q = M.col[1].to_3d().normalized().rotation_difference(target.normalized())
        nm = (q.to_matrix() @ M.to_3x3().normalized()).to_4x4(); nm.translation = M.translation
        b.matrix = nm; self.vl.update()

    def foot(self, name, fwd: Vector):
        b = self.pb[name]
        if name in self.prev_basis:
            b.matrix_basis = self.prev_basis[name]; self.vl.update()
        if fwd.length < 1e-6:
            return
        M = b.matrix.copy()
        R0 = M.to_3x3().normalized() @ b.bone.matrix_local.to_3x3().inverted()
        q = (R0 @ Vector((0, 1, 0))).normalized().rotation_difference(fwd.normalized())
        nm = (q.to_matrix() @ M.to_3x3().normalized()).to_4x4(); nm.translation = M.translation
        b.matrix = nm; self.vl.update()

    def aim(self, name, ydir: Vector, hinge: Vector, hinge_rest: Vector):
        """Point the bone along ydir with a fixed roll: the bone's rest hinge axis follows `hinge`.
        Elbows/knees bend in one plane, so the limb never twists (texture faces stay put)."""
        if ydir.length < 1e-6:
            return
        b = self.pb[name]
        Mr = b.bone.matrix_local.to_3x3().normalized()
        y = ydir.normalized()
        n = hinge - y * hinge.dot(y)
        if n.length < 1e-6:
            n = hinge_rest - y * hinge_rest.dot(y)
            if n.length < 1e-6:
                return
        n.normalize()
        yl = Vector((0, 1, 0))
        hl = Mr.transposed() @ hinge_rest
        hl = (hl - yl * hl.dot(yl)).normalized()
        Fl = Matrix((hl, yl, hl.cross(yl))).transposed()
        Fw = Matrix((n, y, n.cross(y))).transposed()
        M = (Fw @ Fl.transposed()).to_4x4()
        M.translation = b.matrix.translation
        b.matrix = M; self.vl.update()

    def aim_vec(self, name, rest_vec: Vector, rest_side: Vector, ydir: Vector, side: Vector):
        """Rotate a bone (from its rest pose) so that its rest joint vector points along `ydir`, with the
        rest side axis turning into `side`. Works for any rig layout (straight or angled limbs)."""
        if ydir.length < 1e-6 or rest_vec.length < 1e-6:
            return
        def fr(v, sd):
            v = v.normalized(); x = sd - v * sd.dot(v)
            if x.length < 1e-6:
                x = Vector((0, 1, 0)) - v * v.y
            x.normalize()
            return Matrix((x, v, x.cross(v))).transposed()
        b = self.pb[name]
        R = fr(ydir, side) @ fr(rest_vec, rest_side).transposed()
        M = (R @ b.bone.matrix_local.to_3x3()).to_4x4()
        M.translation = b.matrix.translation
        b.matrix = M; self.vl.update()

    def hinge_axis(self, key: str, upper: Vector, lower: Vector, default: Vector, body: Matrix, sign: float) -> Vector:
        """Normal of the elbow/knee bend plane. Its side (`sign`) is decided for the whole clip
        beforehand (plan_hinge_signs), so limbs never flip. Straight limbs blend to the previous axis."""
        default = default.normalized()
        prev_local = self.prev_hinge.get(key)            # relative to the body: no lag during turns
        prev = (body @ prev_local).normalized() if prev_local is not None else None
        ref = prev if prev is not None else default
        nb = upper.cross(lower)
        denom = max(upper.length * lower.length, 1e-9)
        w = min(1.0, nb.length / denom / 0.35)            # sin(bend angle) -> confidence
        v = nb.normalized() * sign * w + ref * (1 - w) if nb.length > 1e-9 else ref.copy()
        if prev is not None:
            v = v * 0.75 + prev * 0.25
        v = v.normalized() if v.length > 1e-9 else default
        self.prev_hinge[key] = (body.transposed() @ v).normalized()
        return v

    def _roll_axis(self, key, y, chest_x, Rc):
        """Side axis of an arm block. It is carried over from last frame (always continuous, so the
        block never flips) and pulled gently towards the body's sideways axis (faces keep facing
        front/back like a normal Roblox arm)."""
        prev_local = self.prev_hinge.get(key)
        prev = (Rc @ prev_local).normalized() if prev_local is not None else chest_x
        x = prev - y * prev.dot(y)
        tgt = chest_x - y * chest_x.dot(y)
        if x.length < 1e-4:
            x = tgt if tgt.length > 1e-4 else Rc.col[1].to_3d()
        x.normalize()
        if tgt.length > 1e-4:
            pull = 0.18 * min(1.0, tgt.length / 0.5)       # weaker when the arm points sideways
            x = x * (1 - pull) + tgt.normalized() * pull
            x = x - y * x.dot(y)
            x = x.normalized() if x.length > 1e-6 else tgt.normalized()
        self.prev_hinge[key] = (Rc.transposed() @ x).normalized()
        return x

    def arm_ik(self, side, P, Rc, depth, ids):
        """Place the rig's wrist where the dancer's wrist is *relative to her body*, rescaled to Roblox
        proportions (wide shoulders, short arms), keep her elbow bend, then solve the 2-bone arm.
        The arm blocks keep a natural roll (side faces sideways), the elbow goes where hers goes."""
        sh, el, wr = ids
        g = self.armgeo[side]
        Ls, Rs = P[11], P[12]
        Ch = (Ls + Rs) / 2
        hw = max((Rs - Ls).length / 2, 1e-3)
        arm_len = max((P[el] - P[sh]).length + (P[wr] - P[el]).length, 1e-3)
        reach = g["l1"] + g["l2"]
        s_arm = reach / arm_len
        RcT = Rc.transposed()
        S = self.pb[f"FK_UpperArm.{side}"].head.copy()
        other = self.pb[f"FK_UpperArm.{'R' if side == 'L' else 'L'}"].head
        Cr = (S + other) / 2
        chest_x = Rc.col[0].to_3d().normalized()
        out = chest_x if side == "R" else -chest_x

        def to_rig(pt):
            v = RcT @ (pt - Ch)
            x = v.x
            ax = abs(x)
            xr = x * g["half_w"] / hw if ax <= hw else (g["half_w"] + (ax - hw) * s_arm) * (1 if x > 0 else -1)
            loc = Vector((xr, v.y * depth * s_arm, v.z * s_arm))
            # keep hands in front of the torso block, not inside it (smooth, no popping)
            wx = min(1.0, max(0.0, (g["half_w"] - 0.2 - abs(loc.x)) / 0.5))
            wz = min(1.0, max(0.0, (loc.z + 1.8) / 0.4)) * min(1.0, max(0.0, (0.5 - loc.z) / 0.4))
            if wx * wz > 0:
                loc.y = max(loc.y, 0.6 * wx * wz)
            return Cr + Rc @ loc

        T = to_rig(P[wr])
        # elbow direction of the dancer (sideways from the shoulder-wrist line), same body frame
        hu = P[wr] - P[sh]
        he = P[el] - P[sh]
        hu_n = hu.normalized() if hu.length > 1e-6 else Vector((0, 0, -1))
        pole_h = he - hu_n * he.dot(hu_n)
        pole_h = Vector((pole_h.x, pole_h.y * depth, pole_h.z))
        ext = min(1.0, hu.length / arm_len)          # keep her elbow bend
        l1, l2 = g["l1"], g["l2"]
        y1 = (T - S).normalized() if (T - S).length > 1e-6 else Vector((0, 0, -1))
        for _ in range(1):
            Sp = S                              # shoulder joint; elbow/wrist offsets are in the joint vectors
            d_vec = T - Sp
            dirT = d_vec.normalized() if d_vec.length > 1e-6 else Vector((0, 0, -1))
            # Roblox arms are short for the wide body: reach the mapped hand position, but never bend
            # more than the dancer does (a straight human arm stays straight)
            d = min(max(reach * ext, min(d_vec.length, reach), abs(l1 - l2) + 1e-3), l1 + l2 - 1e-3)
            a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
            h = max(l1 * l1 - a * a, 0.0) ** 0.5
            pole = pole_h - dirT * pole_h.dot(dirT)
            if pole.length < 1e-4:
                pole = out - dirT * out.dot(dirT)
                if pole.length < 1e-4:
                    pole = Rc.col[1].to_3d()
            pole.normalize()
            E = Sp + dirT * a + pole * h
            W_ = Sp + dirT * d
            y1 = (E - Sp).normalized()
        y2 = (W_ - E).normalized()
        x1 = self._roll_axis(f"ua{side}", y1, chest_x, Rc)
        # the forearm bends as one piece with the upper arm (no twist at the elbow = no "broken arm")
        x2 = y1.rotation_difference(y2).to_matrix() @ x1
        x2 = (x2 - y2 * x2.dot(y2)).normalized()
        return y1, y2, x1, x2

    def _peek_roll(self, key, y, chest_x, Rc):
        saved = self.prev_hinge.get(key)
        x = self._roll_axis(key, y, chest_x, Rc)
        if saved is None:
            self.prev_hinge.pop(key, None)
        else:
            self.prev_hinge[key] = saved
        return x

    def pose_frame(self, P, rootx: float, depth: float, signs: dict | None = None):
        signs = signs or {}
        D = lambda v: Vector((v.x, v.y * depth, v.z))  # noqa: E731
        Lh, Rh, Ls, Rs = P[23], P[24], P[11], P[12]
        spine = (Ls + Rs) / 2 - (Lh + Rh) / 2
        Rp = frame(Rh - Lh, spine.normalized() * 0.3 + UP * 0.7)
        Rc = frame(Rs - Ls, D(spine))
        hx = P[8] - P[7]
        hz = hx.cross(P[0] - (P[7] + P[8]) / 2).normalized()
        Rhd = frame(hx, hz * 0.5 + Rc.col[2] * 0.5)
        for b in ("TORSO", "UpTorso", "LowTorso", "HEAD"):
            self.pb[b].location = (0, 0, 0); self.pb[b].rotation_euler = (0, 0, 0)
        self.vl.update()
        base = Vector((rootx, 0, self.torso_z))
        self.set_abs("TORSO", Rp, base)
        self.set_abs("LowTorso", Rp)
        self.set_abs("UpTorso", Rc)
        self.set_abs("HEAD", Rhd)
        X = Vector((1, 0, 0))
        chest_x, pelvis_x = Rc.col[0].to_3d(), Rp.col[0].to_3d()
        for side, (sh, el, wr, ix, hp, kn, an, he, to) in {
                "L": (11, 13, 15, 19, 23, 25, 27, 29, 31), "R": (12, 14, 16, 20, 24, 26, 28, 30, 32)}.items():
            up_a, lo_a = D(P[el] - P[sh]), D(P[wr] - P[el])
            y1, y2, x1, x2 = self.arm_ik(side, P, Rc, depth, (sh, el, wr))
            g = self.armgeo[side]
            self.aim_vec(f"FK_UpperArm.{side}", g["o1"], X, y1, x1)
            self.aim_vec(f"FK_LowerArm.{side}", g["o2"], X, y2, x2)
            # hands: keep the wrist straight (finger landmarks are too noisy)
            self.aim_vec(f"FK_Hand.{side}", g["o2"], X, y2, x2)
            up_l, lo_l = D(P[kn] - P[hp]), D(P[an] - P[kn])
            n_leg = self.hinge_axis("leg" + side, up_l, lo_l, -pelvis_x, Rp, signs.get("leg" + side, 1.0))          # knees flex backward -> -X at rest
            lg = self.leggeo[side]
            self.aim_vec(f"FK_UpperLeg.{side}", lg["o1"], -X, up_l, n_leg)
            self.aim_vec(f"FK_LowerLeg.{side}", lg["o2"], -X, lo_l, n_leg)
            fwd = P[to] - P[he]
            fwd = Vector((fwd.x, fwd.y, 0)) if Vector((fwd.x, fwd.y, 0)).length > 1e-6 else Rp.col[1].to_3d()
            n_foot = lo_l.normalized().cross(fwd.normalized())       # = +X at rest
            if n_foot.length < 1e-6:
                n_foot = -n_leg
            self.aim(f"FK_Foot.{side}", lo_l, n_foot, X)
        low = min(self.pb["FK_Foot.L"].tail.z, self.pb["FK_Foot.R"].tail.z)
        self.set_abs("TORSO", Rp, base + Vector((0, 0, self.rest_foot_z - low)))
        for b in FK:
            self.prev_basis[b] = self.pb[b].matrix_basis.copy()


SPEED_LIMIT = 0.85   # studs per frame (Roblox rejects emotes that move > 1 stud between frames)


def _load_rig(rig: Path, action_name: str):
    bpy.ops.wm.open_mainfile(filepath=str(rig))
    sc = bpy.context.scene
    sc.render.fps = FPS; sc.render.fps_base = 1.0
    arm = bpy.data.objects.get(ARMATURE_NAME)
    if arm is None or arm.type != "ARMATURE":
        raise RuntimeError(f"Armature '{ARMATURE_NAME}' tidak ditemukan di file rig.")
    for t in list(bpy.data.texts):
        bpy.data.texts.remove(t)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    arm.animation_data_create()
    P = arm.pose.bones["PROPERTIES"]
    for k in SWITCHES:
        P[k] = 0.0
    arm.animation_data.action = bpy.data.actions.new(action_name)
    return arm, sc


def _reset_pose(arm):
    for b in arm.pose.bones:
        b.location = (0, 0, 0); b.rotation_euler = (0, 0, 0)
        b.rotation_quaternion = (1, 0, 0, 0); b.scale = (1, 1, 1)


LIMBS = {"armL": (11, 13, 15, "arm"), "armR": (12, 14, 16, "arm"),
         "legL": (23, 25, 27, "leg"), "legR": (24, 26, 28, "leg")}


def _np_frame(xv, zv):
    z = zv / (np.linalg.norm(zv) + 1e-9); x = xv - z * xv.dot(z); x /= (np.linalg.norm(x) + 1e-9)
    return np.stack([x, np.cross(z, x), z], axis=1)


def plan_hinge_signs(W, depthf, keys) -> list[dict]:
    """Choose, for the whole clip, which side each elbow/knee bends to (Viterbi over 2 states):
    agree with anatomy when the bend clearly shows it, and avoid flipping between frames."""
    plans = [dict() for _ in keys]
    up = np.array([0, 0, 1.0])
    for key, (a, b, c, kind) in LIMBS.items():
        nloc, conf, anat = [], [], []
        for i in keys:
            P = W[i]; dm = np.array([1, depthf[i], 1])
            spine = (P[11] + P[12]) / 2 - (P[23] + P[24]) / 2
            if kind == "arm":
                body = _np_frame(P[12] - P[11], spine * dm); default = body[:, 0]
            else:
                body = _np_frame(P[24] - P[23], spine / (np.linalg.norm(spine) + 1e-9) * 0.3 + up * 0.7); default = -body[:, 0]
            u, l = (P[b] - P[a]) * dm, (P[c] - P[b]) * dm
            nb = np.cross(u, l); nl = np.linalg.norm(nb); w = nl / (np.linalg.norm(u) * np.linalg.norm(l) + 1e-9)
            nb = nb / (nl + 1e-9)
            nloc.append(body.T @ nb); conf.append(min(1.0, w / 0.35)); anat.append(float(nb.dot(default)))
        n = len(keys); INF = 1e9
        cost = np.zeros((n, 2)); back = np.zeros((n, 2), int); states = (1.0, -1.0)
        def unary(t, s):
            d = anat[t] * s
            return (1.5 * conf[t] if d < -0.5 else 0.0)        # clearly against anatomy
        for s_i, s in enumerate(states):
            cost[0, s_i] = unary(0, s)
        for t in range(1, n):
            for s_i, s in enumerate(states):
                best, arg = INF, 0
                for p_i, ps in enumerate(states):
                    flip = (nloc[t] * s).dot(nloc[t - 1] * ps) < 0
                    c_ = cost[t - 1, p_i] + (3.0 * min(conf[t], conf[t - 1]) if flip else 0.0)
                    if c_ < best:
                        best, arg = c_, p_i
                cost[t, s_i] = best + unary(t, s); back[t, s_i] = arg
        s_i = int(np.argmin(cost[-1]))
        for t in range(n - 1, -1, -1):
            plans[t][key] = states[s_i]; s_i = back[t, s_i]
    return plans


def _solve(arm, W, rootx, depthf, keys, loop: bool):
    _reset_pose(arm)
    rt = Retargeter(arm)
    poses = []
    plans = plan_hinge_signs(W, depthf, keys)
    for k, i in enumerate(keys):
        rt.pose_frame([Vector(p) for p in W[i]], float(rootx[i]), float(depthf[i]), plans[k])
        poses.append({b: arm.pose.bones[b].matrix_basis.copy() for b in FK})
    if loop:
        _close_loop(poses, keys)
    return poses


def _close_loop(poses, keys):
    """Bone twist can drift during turns: blend the last ~0.45 s back to the first pose (seamless loop)."""
    if len(poses) <= 4:
        return
    n = max(2, min(len(poses) // 4, int(round(0.45 * FPS / max(1, keys[1] - keys[0])))))
    first = poses[0]
    for k in range(n):
        u = (k + 1) / n; u = u * u * (3 - 2 * u)
        pz = poses[len(poses) - n + k]
        for b in FK:
            q = pz[b].to_quaternion().slerp(first[b].to_quaternion(), u)
            loc = pz[b].translation.lerp(first[b].translation, u)
            pz[b] = Matrix.Translation(loc) @ q.to_matrix().to_4x4()


def _soften_poses(poses, centers, radius: int, width: int):
    """Local moving average of bone rotations (quaternions) / translations around the given keys."""
    nk = len(poses); out = [dict(p) for p in poses]
    mask = np.zeros(nk)
    for c in centers:
        lo, hi = max(0, c - radius), min(nk, c + radius + 1)
        mask[lo:hi] = np.maximum(mask[lo:hi], 1 - np.abs(np.arange(lo, hi) - c) / (radius + 1))
    for k in np.flatnonzero(mask > 0):
        js = range(max(0, k - width), min(nk, k + width + 1))
        for b in poses[k]:
            q0 = poses[k][b].to_quaternion()
            acc = np.zeros(4); loc = Vector((0, 0, 0))
            for j in js:
                q = poses[j][b].to_quaternion()
                if q.dot(q0) < 0:
                    q = -q
                acc += np.array(q[:]); loc += poses[j][b].translation
            qa = Quaternion(acc / (np.linalg.norm(acc) + 1e-12)); loc /= len(js)
            qm = q0.slerp(qa, float(mask[k]))
            lm = poses[k][b].translation.lerp(loc, float(mask[k]))
            out[k][b] = Matrix.Translation(lm) @ qm.to_matrix().to_4x4()
    return out


def _write_keys(arm, sc, poses, keys, n):
    act = arm.animation_data.action
    name = act.name
    arm.animation_data.action = None
    bpy.data.actions.remove(act)
    arm.animation_data.action = bpy.data.actions.new(name)
    _reset_pose(arm)
    P = arm.pose.bones["PROPERTIES"]
    prev = {}
    for i, pose in zip(keys, poses):
        fr = i + 1
        for b in FK:
            pbn = arm.pose.bones[b]
            pbn.matrix_basis = pose[b]
            e = pose[b].to_euler("XYZ", prev[b]) if b in prev else pose[b].to_euler("XYZ")
            pbn.rotation_euler = e; prev[b] = e.copy()
            pbn.keyframe_insert("rotation_euler", frame=fr)
            if b == "TORSO":
                pbn.keyframe_insert("location", frame=fr)
    for k in SWITCHES:
        P[k] = 0.0
        P.keyframe_insert(f'["{k}"]', frame=1)
    sc.frame_start = 1; sc.frame_end = n
    sc.frame_set(1)


def _part_speeds(arm, sc) -> np.ndarray:
    pb = arm.pose.bones
    names = [n for n in CHECK_PARTS if n in pb]
    pts = []
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        pts.append([list(pb[n].head) + list(pb[n].tail) for n in names])
    pts = np.array(pts)
    sp = np.maximum(np.linalg.norm(np.diff(pts[:, :, :3], axis=0), axis=2),
                    np.linalg.norm(np.diff(pts[:, :, 3:], axis=0), axis=2)).max(axis=1)
    return sp  # sp[k] = motion between frame k+1 and k+2


def _soften(arr: np.ndarray, frames: np.ndarray, radius: int = 6, width: int = 7) -> np.ndarray:
    """Local moving-average around the given frames (keeps the rest untouched)."""
    out = arr.copy(); n = len(arr)
    mask = np.zeros(n)
    for f in frames:
        lo, hi = max(0, f - radius), min(n, f + radius + 1)
        mask[lo:hi] = np.maximum(mask[lo:hi], 1 - np.abs(np.arange(lo, hi) - f) / (radius + 1))
    k = np.ones(width) / width; h = width // 2
    pad = np.pad(arr, [(h, h)] + [(0, 0)] * (arr.ndim - 1), mode="edge")
    sm = np.apply_along_axis(lambda v: np.convolve(v, k, mode="valid"), 0, pad)
    m = mask.reshape((-1,) + (1,) * (arr.ndim - 1))
    return out * (1 - m) + sm * m


def _rotz_frames(P: np.ndarray, ang: np.ndarray) -> np.ndarray:
    c, s_ = np.cos(ang)[:, None], np.sin(ang)[:, None]
    out = P.copy()
    out[..., 0] = c * P[..., 0] - s_ * P[..., 1]
    out[..., 1] = s_ * P[..., 0] + c * P[..., 1]
    return out


def retarget(rig: Path, motion: Path, action_name: str, step: int = 2):
    d = np.load(motion)
    W, rootx, depthf = d["W"].copy(), d["rootx"].copy(), d["depthf"]
    yaw = d["yaw"].copy() if "yaw" in d else np.zeros(len(W))
    loop = bool(d["loop"]) if "loop" in d else True
    n = len(W)
    keys = list(range(0, n, step))
    if keys[-1] != n - 1:
        keys.append(n - 1)
    arm, sc = _load_rig(rig, action_name)
    softened = 0
    # Speed limit (Roblox: < 1 stud per frame). Smooth the *solved rig motion* around the fast frames:
    # low-pass on the output always converges (smoothing the input could create new spikes in the IK).
    poses = _solve(arm, W, rootx, depthf, keys, loop)
    karr = np.array(keys)
    MAX_IT = 24
    for it in range(MAX_IT + 1):
        _write_keys(arm, sc, poses, keys, n)
        sp = _part_speeds(arm, sc)
        fast = np.flatnonzero(sp >= SPEED_LIMIT)
        if not len(fast) or it == MAX_IT:
            break
        softened += 1
        kfast = sorted({int(np.argmin(np.abs(karr - (f + 1)))) for f in fast} |
                       {int(np.argmin(np.abs(karr - f))) for f in fast})
        poses = _soften_poses(poses, kfast, radius=2 + it // 3, width=1 + it // 4)
        if loop:
            _close_loop(poses, keys)
    return arm, sc, softened


def bake_rbxanim(arm, sc, addon_dir: Path, out: Path) -> dict:
    if str(addon_dir) not in sys.path:
        sys.path.insert(0, str(addon_dir))
    import roblox_animations  # noqa: WPS433 (Cautioned's RBXMonkey add-on, GPL-3.0)
    try:
        roblox_animations.register()
    except ValueError:
        pass  # already registered
    s = sc.rbx_anim_settings
    s.rbx_anim_armature = arm.name
    if hasattr(s, "rbx_full_range_bake"):
        s.rbx_full_range_bake = True
    bpy.context.view_layer.objects.active = arm
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    res = bpy.ops.object.rbxanims_bake_file(filepath=str(out))
    if "FINISHED" not in res or not out.exists():
        raise RuntimeError("Bake .rbxanim gagal.")
    data = json.loads(zlib.decompress(out.read_bytes()))
    return {"keyframes": len(data.get("kfs", [])), "seconds": round(float(data.get("t", 0)), 3)}


def validate(arm, sc) -> tuple[dict, np.ndarray, list[str]]:
    pb = arm.pose.bones
    names = [n for n in CHECK_PARTS if n in pb]
    pos = []
    first_q = {}
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        pos.append([list((arm.matrix_world @ pb[n].head)) + list((arm.matrix_world @ pb[n].tail)) for n in names])
        if f == sc.frame_start:
            first_q = {n: pb[n].matrix.to_quaternion() for n in names}
    last_q = {n: pb[n].matrix.to_quaternion() for n in names}
    pos = np.array(pos)  # (F, parts, 6)
    heads = pos[:, :, :3]
    tails = pos[:, :, 3:]
    speed = max(np.linalg.norm(np.diff(heads, axis=0), axis=2).max(),
                np.linalg.norm(np.diff(tails, axis=0), axis=2).max()) if len(heads) > 1 else 0.0
    root_i = names.index("LowerTorso")
    drift = np.linalg.norm(heads[:, root_i] - heads[0, root_i], axis=1).max()
    seam = max(min(a := math.degrees(first_q[n].rotation_difference(last_q[n]).angle), 360 - a) for n in names)
    dur = (sc.frame_end - sc.frame_start) / FPS
    checks = {
        "durasi_detik": {"value": round(dur, 2), "limit": "< 10", "ok": dur < 10.0},
        "gerak_tercepat_stud_per_frame": {"value": round(float(speed), 3), "limit": "< 1.0",
                                          "ok": bool(speed < 1.0), "warn": bool(0.9 <= speed < 1.0)},
        "geser_badan_maks_stud": {"value": round(float(drift), 3), "limit": "sekecil mungkin (< 1.0)",
                                  "ok": bool(drift < 1.0), "warn": bool(0.6 <= drift < 1.0)},
        "sambungan_loop_derajat": {"value": round(seam, 1), "limit": "kecil = loop mulus", "ok": True,
                                   "warn": bool(seam > 30)},
    }
    return checks, pos, names


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rig", type=Path, required=True)
    ap.add_argument("--motion", type=Path, required=True)
    ap.add_argument("--addon", type=Path, required=True)
    ap.add_argument("--outdir", type=Path, required=True)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--name", required=True)
    a = ap.parse_args(argv)
    a.outdir.mkdir(parents=True, exist_ok=True)
    arm, sc, softened = retarget(a.rig, a.motion, f"ORNA_{a.name}")
    checks, pos, names = validate(arm, sc)
    checks["gerak_tercepat_stud_per_frame"]["dihaluskan_otomatis"] = softened
    sc.frame_set(1)
    blend = a.outdir / f"ORNA_{a.name}.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    bak = blend.with_suffix(".blend1")
    if bak.exists():
        bak.unlink()
    bake = bake_rbxanim(arm, sc, a.addon, a.outdir / f"ORNA_{a.name}.rbxanim")
    np.savez_compressed(a.workdir / "joints.npz", pos=pos, names=np.array(names))
    result = {"checks": checks, "bake": bake, "blender": bpy.app.version_string}
    (a.workdir / "validation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
