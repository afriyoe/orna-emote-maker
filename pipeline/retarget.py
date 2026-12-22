"""Step 3 (Blender / bpy): put the cleaned motion on the ORNA R15 rig, bake .rbxanim, validate.

Writes: ORNA_<name>.blend, ORNA_<name>.rbxanim, validation.json, joints.npz (for previews).
"""
from __future__ import annotations

import argparse
import json
import math
import os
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


def frame_x(xv: Vector, zv: Vector) -> Matrix:
    """Like frame() but the x axis (e.g. the hip line) is kept exactly and 'up' adapts to it."""
    x = xv.normalized(); z = (zv - x * zv.dot(x)).normalized(); y = z.cross(x)
    return Matrix((x, y, z)).transposed()


_CORR: dict = {}
FK2DEF = {"UpTorso": "UpperTorso", "LowTorso": "LowerTorso", "HEAD": "Head"}
for _s, _S in (("L", "Left"), ("R", "Right")):
    for _n in ("UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot"):
        FK2DEF[f"FK_{_n}.{_s}"] = _S + _n


def _rest_corrections(arm) -> dict:
    """World-space rotation that turns each control bone's rest orientation into the Roblox standard one
    (what the exporter measures against). Identity for the blocky rig; fixes the tilted Rthro torso."""
    from bpy_extras.io_utils import axis_conversion
    T2B = axis_conversion(from_forward="Z", from_up="Y", to_forward="-Y", to_up="Z").to_3x3()
    B = arm.data.bones; out = {}
    for fk, de in FK2DEF.items():
        b = B.get(de)
        if b is None or "nicetransform" not in b or "transform" not in b:
            continue
        canon = T2B @ Matrix(b["transform"]).to_3x3() @ Matrix(b["nicetransform"]).to_3x3()
        out[fk] = canon @ b.matrix_local.to_3x3().inverted()
    return out


class Retargeter:
    def __init__(self, arm):
        global _CORR
        _CORR = _rest_corrections(arm)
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
                                 "half_w": abs(hd.head_local.x), "hand_len": B[f"{'Left' if side == 'L' else 'Right'}Hand"].length}
            ul, ll, ft = (B[f"FK_{n}.{side}"] for n in ("UpperLeg", "LowerLeg", "Foot"))
            self.leggeo[side] = {"o1": ll.head_local - ul.head_local, "o2": ft.head_local - ll.head_local}
        # Where a relaxed hanging hand sits sideways: outside the torso mesh by half a hand. (The rest pose
        # can't be used: Rthro rigs rest in an A-pose with the hands far out.) Blocky R15 -> 1.5 as before.
        inv = arm.matrix_world.inverted()
        def mesh_x(bone):
            objs = [o for o in arm.children if o.type == "MESH" and o.parent_type == "BONE" and o.parent_bone == bone]
            return [(inv @ (o.matrix_world @ v.co)).x for o in objs for v in o.data.vertices]
        tx = [abs(x) for b_ in ("UpperTorso", "LowerTorso") for x in mesh_x(b_)]
        for side, nm in (("L", "LeftHand"), ("R", "RightHand")):
            hx_ = mesh_x(nm)
            if tx and hx_:
                hx_.sort()
                half_hand = (hx_[int(0.98 * (len(hx_) - 1))] - hx_[int(0.02 * (len(hx_) - 1))]) / 2
                self.armgeo[side]["half_w"] = max(tx) + half_hand + 0.02
        self.torso_len = (B["FK_UpperArm.L"].head_local.z + B["FK_UpperArm.R"].head_local.z) / 2 - \
            (B["FK_UpperLeg.L"].head_local.z + B["FK_UpperLeg.R"].head_local.z) / 2
        self.torso_z = B["TORSO"].head_local.z
        hip_z = (B["FK_UpperLeg.L"].head_local.z + B["FK_UpperLeg.R"].head_local.z) / 2
        self.low_len = max(B["UpTorso"].head_local.z - hip_z, 1e-3)          # hips -> waist joint
        self.up_len = max(self.torso_len - self.low_len, 1e-3)               # waist joint -> shoulders
        from quality import hand_tips, torso_boxes
        self.tboxes = torso_boxes(arm, shrink=-0.08)      # body volume (rig torso meshes) + safety margin
        # fingertip offset from the wrist at rest (armature space), to keep the whole hand out of the body
        tips = hand_tips(arm)
        self.tip_rest = {s_[0]: (B[f"{s_}Hand"].matrix_local @ tips[s_]) - B[f"{s_}Hand"].head_local for s_ in ("Left", "Right")}
        from quality import foot_points
        self.feet = foot_points(arm)
        self.rest_foot_z = min(p.z for s_ in ("L", "R") for p in self.feet[s_]["pts"])
        self.prev_foot: dict[str, Vector] = {}
        self.prev_hand: dict[str, Quaternion] = {}
        self.prev_fore: dict[str, Vector] = {}
        self.plant: dict[str, dict] = {}
        self.pitch0: dict[str, float] = {}
        self.front_hand: dict[str, bool] = {}
        self.prev_front: dict[str, Vector] = {}
        self.prev_phi: dict[str, float] = {}
        self.arm_unsolved: dict[str, bool] = {}
        self.rest_leg_h = B["FK_UpperLeg.L"].head_local.z - B["FK_Foot.L"].head_local.z
        def _f3(v, sd):
            v = v.normalized(); x = sd - v * sd.dot(v)
            x = x.normalized() if x.length > 1e-6 else Vector((1, 0, 0))
            return Matrix((x, v, x.cross(v))).transposed()
        self._f3 = _f3
        self.Fl2 = {s_: _f3(self.armgeo[s_]["o2"], Vector((1, 0, 0))).transposed() for s_ in ("L", "R")}

    def set_abs(self, name, R, loc=None):
        """Give a bone the PART orientation R (Roblox part frame: identity = standing straight). The rest
        orientation stored for Roblox is used, not the rig's own (Rthro torsos rest slightly tilted)."""
        b = self.pb[name]
        M = (R.to_3x3() @ _CORR.get(name, Matrix.Identity(3))).to_4x4() @ b.bone.matrix_local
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

        tl_h = max(((P[23] + P[24]) / 2 - Ch).length, 1e-3)
        s_torso = self.torso_len / tl_h

        def to_rig(pt):
            v = RcT @ (pt - Ch)
            x = v.x
            ax = abs(x)
            xr = x * g["half_w"] / hw if ax <= hw else (g["half_w"] + (ax - hw) * s_arm) * (1 if x > 0 else -1)
            # below the shoulders: height relative to the body (hand at the belly stays at the belly);
            # above: relative to the arm (reach)
            zr = v.z * (s_torso if v.z < 0 else s_arm)
            loc = Vector((xr, v.y * depth * s_arm, zr))
            return Cr + Rc @ loc

        T = to_rig(P[wr])
        # A hand seen over the body in the video is in FRONT of it (MediaPipe often puts it only a few cm
        # ahead of the shoulders, i.e. inside the belly): bring it forward until it clears the rig's torso.
        vh = RcT @ (P[wr] - Ch)
        tl = max(((P[23] + P[24]) / 2 - Ch).length, 1e-3)
        self.front_hand[side] = False
        if abs(vh.x) < 1.05 * hw and -1.2 * tl < vh.z < 0.15 * tl and vh.y > -0.06:
            fwd = Rc.col[1].to_3d().normalized()
            tip = self.armgeo[side]["hand_len"]
            for _ in range(40):
                if not (self._hit_body(T, 0.08) or self._hit_body(T + fwd * 0.0 - Rc.col[2].to_3d() * tip * 0.6, 0.05)):
                    break
                T = T + fwd * 0.05
            self.front_hand[side] = True
        # elbow direction of the dancer (sideways from the shoulder-wrist line), same body frame
        hu = P[wr] - P[sh]
        he = P[el] - P[sh]
        hu_n = hu.normalized() if hu.length > 1e-6 else Vector((0, 0, -1))
        pole_h = he - hu_n * he.dot(hu_n)
        pole_h = Vector((pole_h.x, pole_h.y * depth, pole_h.z))
        ext = min(1.0, hu.length / arm_len)          # keep her elbow bend
        l1, l2 = g["l1"], g["l2"]
        key = f"ua{side}"

        def solve(T, pole_hint):
            d_vec = T - S
            dirT = d_vec.normalized() if d_vec.length > 1e-6 else Vector((0, 0, -1))
            # Roblox arms have other proportions than human ones. Like an animator, keep the dancer's ELBOW
            # ANGLE (the shape reads) and the shoulder->hand direction; the exact hand distance gives way.
            # A relaxed arm keeps a slight bend unless the dancer's arm is really straight.
            ext_r = ext if ext > 0.985 else min(ext, 0.96)
            d = 0.75 * reach * ext_r + 0.25 * min(d_vec.length, reach * ext_r if ext_r < 0.96 else reach)
            d = min(max(d, abs(l1 - l2) + 1e-3), l1 + l2 - 1e-3)
            a_ = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
            h_ = max(l1 * l1 - a_ * a_, 0.0) ** 0.5
            pole = pole_hint - dirT * pole_hint.dot(dirT)
            if pole.length < 1e-4:
                pole = out - dirT * out.dot(dirT)
                if pole.length < 1e-4:
                    pole = Rc.col[1].to_3d()
            pole.normalize()
            cands = []
            side_ax = dirT.cross(pole)
            # elbow direction: the dancer's first, then rotated around the shoulder->hand line
            for ang in (0, 30, -30, 60, -60, 90, -90, 120, -120, 150, -150, 180):
                ra = math.radians(ang)
                pl = pole * math.cos(ra) + side_ax * math.sin(ra)
                E = S + dirT * a_ + pl * h_
                W_ = S + dirT * d
                y1 = (E - S).normalized(); y2 = (W_ - E).normalized()
                bend = y1.angle(y2) if y2.length > 1e-6 else 0.0
                xn = self._peek_roll(key, y1, chest_x, Rc)          # natural roll of the upper arm
                hx = y1.cross(y2)
                if hx.length > 1e-6:
                    hx.normalize()
                    twist = math.degrees(hx.angle(xn)) if xn.length > 1e-6 else 0.0
                else:
                    hx, twist = xn.copy(), 0.0
                # elbow = hinge: the upper arm rolls so the forearm always bends *forward* (anatomical);
                # avoid twisting the shoulder beyond a human range and elbows/forearms inside the body
                cost = abs(ang) / 180.0 + max(0.0, twist - 100.0) / 20.0
                if h_ > 1e-3 and (self._hit_body(E) or self._hit_body(E.lerp(S, 0.5)) or self._hit_body(E.lerp(W_, 0.5))):
                    cost += 3.0
                cands.append((cost, E, W_, y1, y2, bend, xn, hx))
                if ang == 0 and cost < 0.05:
                    break
            return min(cands, key=lambda c: c[0])

        def rolls(c):
            _, E, W_, y1, y2, bend, xn, hx = c
            w = min(1.0, bend / math.radians(25))      # straight arm: hinge axis undefined -> natural roll
            x1 = hx * w + xn * (1 - w)
            x1 = x1 - y1 * x1.dot(y1)
            x1 = x1.normalized() if x1.length > 1e-6 else xn
            # the forearm turns about the hinge only: no twist at the elbow
            x2 = y1.rotation_difference(y2).to_matrix() @ x1
            x2 = (x2 - y2 * x2.dot(y2)).normalized()
            return x1, x2

        def frame3(v, sd):
            v = v.normalized(); x = sd - v * sd.dot(v)
            x = x.normalized() if x.length > 1e-6 else Vector((1, 0, 0))
            return Matrix((x, v, x.cross(v))).transposed()

        Fl2 = frame3(g["o2"], Vector((1, 0, 0))).transposed()
        best = solve(T, pole_h)
        # keep elbow, forearm and the whole hand out of the torso: push the hand target out and solve again
        for _ in range(6):
            _, E, W_, y1, y2, bend, xn, hx = best
            x1, x2 = rolls(best)
            tip = (frame3(y2, x2) @ Fl2) @ self.tip_rest[side]     # exactly how the hand will be turned
            pts = (E, E.lerp(W_, 0.5), W_, W_ + tip * 0.5, W_ + tip)
            hit = [p for p in pts if self._hit_body(p)]
            if not hit:
                break
            T = T + self._push_out(hit[-1])
            best = solve(T, pole_h)
        _, E, W_, y1, y2, bend, xn, hx = best
        x1, x2 = rolls(best)
        self.prev_hinge[key] = (Rc.transposed() @ x1).normalized()
        return y1, y2, x1, x2

    def _torso_local(self, bone, p):
        M = self.pb[bone].matrix.inverted()
        return M @ p

    def _hit_body(self, p, margin: float = 0.0) -> bool:
        from quality import slice_test
        return any(slice_test(box, self._torso_local(bone, p)[:], margin)[0] for bone, box in self.tboxes.items())

    def _push_out(self, p) -> Vector:
        """Move (armature space) that brings point p out of the torso volume: mostly towards the front of
        the body (arms crossing the chest pass in front of it), a bit outwards, just past the surface."""
        from quality import slice_test
        best = None
        for bone, box in self.tboxes.items():
            q = self._torso_local(bone, p)
            inside, dx, dz, sl = slice_test(box, q[:])
            if not inside:
                continue
            cx, hx, cz, hz = sl
            fwd = self.pb[bone].bone.matrix_local.to_3x3().transposed() @ Vector((0, 1, 0))  # body front, bone-local
            rad = Vector((dx, 0, dz))
            dirl = Vector((fwd.x, 0, fwd.z)).normalized() * 1.0 + (rad.normalized() * 0.5 if rad.length > 1e-6 else Vector())
            dirl.normalize()
            # distance t along dirl to leave the ellipse (x-cx)^2/hx^2 + (z-cz)^2/hz^2 = 1, plus 8 %
            ux, uz = dirl.x / hx, dirl.z / hz
            px, pz = (q.x - cx) / hx, (q.z - cz) / hz
            A = ux * ux + uz * uz; Bq = 2 * (px * ux + pz * uz); C = px * px + pz * pz - 1.0
            t = (-Bq + max(Bq * Bq - 4 * A * C, 0.0) ** 0.5) / (2 * A) if A > 1e-9 else 0.0
            t = t * 1.08 + 0.03
            mv = self.pb[bone].matrix.to_3x3() @ (dirl * t)
            if best is None or mv.length < best.length:
                best = mv
        return best if best is not None else Vector((0, 0, 0))

    def _peek_roll(self, key, y, chest_x, Rc):
        saved = self.prev_hinge.get(key)
        x = self._roll_axis(key, y, chest_x, Rc)
        if saved is None:
            self.prev_hinge.pop(key, None)
        else:
            self.prev_hinge[key] = saved
        return x

    def plant_feet(self, legs, pelvis_x, Rp):
        """Feet that stand on the floor stay where they are (no skating); a foot steps to its new place
        only when it lifts or drifts too far. Ankles keep a minimum gap so legs never pass through each other.
        Returns the final shin direction per side (for the foot)."""
        X = Vector((1, 0, 0))
        pb = self.pb
        ank = {s: pb[f"FK_Foot.{s}"].head.copy() for s in ("L", "R")}
        hip = {s: pb[f"FK_UpperLeg.{s}"].head.copy() for s in ("L", "R")}
        lens = {s: (self.leggeo[s]["o1"].length, self.leggeo[s]["o2"].length) for s in ("L", "R")}
        leg = sum(lens["L"]) 
        zmin = min(ank["L"].z, ank["R"].z)
        tgt = {}
        STEP_KEYS = 3                                   # a step takes ~0.2 s
        for s in ("L", "R"):
            a = ank[s]; prev = self.plant.get(s) or {}
            vc = getattr(self, "contact", None)
            if vc is not None and getattr(self, "cur_i", None) is not None and self.cur_i < len(vc):
                contact = bool(vc[self.cur_i, 0 if s == "L" else 1])     # what the video shows
            else:
                contact = (a.z - zmin) < 0.06 * leg
            st = {"pin": None, "off": Vector(), "step": None}
            if contact:
                pin = prev.get("pin")
                if pin is None:                          # touching down (ease in from where the foot was)
                    pin = a + prev.get("off", Vector()) * 0.5
                step = prev.get("step")
                if step is None and (Vector((a.x - pin.x, a.y - pin.y, 0))).length > 0.2 * leg:
                    step = {"from": pin.copy(), "k": 0}  # body moved away: take a quick step
                if step is not None:
                    step["k"] += 1
                    u = min(step["k"] / STEP_KEYS, 1.0); u = u * u * (3 - 2 * u)
                    f0 = step["from"]
                    t = Vector((f0.x + (a.x - f0.x) * u, f0.y + (a.y - f0.y) * u, a.z + math.sin(math.pi * u) * 0.05 * leg))
                    if step["k"] >= STEP_KEYS:
                        pin, step = a.copy(), None
                    else:
                        pin = t.copy()
                else:
                    t = Vector((pin.x, pin.y, a.z))
                st.update(pin=pin, step=step)
            else:
                t = a + prev.get("off", Vector()) * 0.5      # ease out of the pinned spot (no pop)
            st["off"] = t - a
            self.plant[s] = st
            tgt[s] = t
        # Feet that stand on the floor in the video stand on the floor here too, at the same height: the
        # higher one comes down (if a wide stance can't reach, the hips sink a little - knees bend).
        vc = getattr(self, "contact", None)
        if vc is not None and getattr(self, "cur_i", None) is not None and self.cur_i < len(vc):
            down = [s_ for s_, j in (("L", 0), ("R", 1)) if vc[self.cur_i, j]]
            if len(down) == 2:
                zfloor = min(tgt[s_].z for s_ in down)
                for s_ in down:
                    L = sum(lens[s_]) * 0.985
                    hd = Vector((tgt[s_].x - hip[s_].x, tgt[s_].y - hip[s_].y, 0)).length
                    zr = hip[s_].z - math.sqrt(max(L * L - hd * hd, 0.0))     # lowest reachable ankle height
                    zfloor = max(zfloor, zr)
                for s_ in down:
                    tgt[s_] = Vector((tgt[s_].x, tgt[s_].y, zfloor))
            # a foot on its ball: the ankle rises with the heel, the ball stays on the floor
            hu = _MOTION_I.get("heel_up")
            if hu is not None and self.cur_i < len(hu):
                for s_, j in (("L", 0), ("R", 1)):
                    if hu[self.cur_i, j] > 0.5:
                        tgt[s_] = tgt[s_] + Vector((0, 0, 0.12 * leg * math.sin(math.radians(float(hu[self.cur_i, j])))))
        # Roblox: the body may not travel far from its start, a deep crouch counts too -> soft-limit how far
        # the hips sink below standing (legs straighten a little, the bend still reads)
        H0 = max(hip["L"].z, hip["R"].z)
        tmin = min(tgt["L"].z, tgt["R"].z)
        drop = self.rest_leg_h - (H0 - tmin)
        cap = CROUCH_CAP * leg
        if drop > CROUCH_SOFT * cap:
            soft = CROUCH_SOFT * cap + (1 - CROUCH_SOFT) * cap * math.tanh((drop - CROUCH_SOFT * cap) / ((1 - CROUCH_SOFT) * cap))
            for s in tgt:
                tgt[s] = tgt[s] - Vector((0, 0, drop - soft))
        # keep the ankles apart (legs crossing through each other look broken)
        hipw = (hip["R"] - hip["L"]).length
        dvec = tgt["R"] - tgt["L"]; dvec.z = 0
        dmin = 0.55 * hipw
        if dvec.length < dmin:
            dirv = dvec.normalized() if dvec.length > 1e-4 else Vector((pelvis_x.x, pelvis_x.y, 0)).normalized()
            push = (dmin - dvec.length) / 2
            tgt["R"] += dirv * push; tgt["L"] -= dirv * push
        out = {}
        for s in ("L", "R"):
            t, a, H = tgt[s], ank[s], hip[s]
            K0 = pb[f"FK_LowerLeg.{s}"].head.copy()
            l1, l2 = lens[s]
            if (t - a).length < 1e-4:
                up, lo = K0 - H, a - K0
            else:
                d = t - H; dist = min(d.length, (l1 + l2) * 0.999); dist = max(dist, abs(l1 - l2) + 1e-3)
                dn = d.normalized()
                pole = (K0 - H) - dn * (K0 - H).dot(dn)
                if pole.length < 1e-6:
                    pole = Vector((-pelvis_x.y, pelvis_x.x, 0))
                pole.normalize()
                ca = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist)
                sa = max(0.0, 1 - ca * ca) ** 0.5
                K = H + dn * (l1 * ca) + pole * (l1 * sa)
                up, lo = K - H, (H + dn * dist) - K
            up, lo = self._knee_within_limits(s, H, up, lo, Rp)
            out[s] = self.leg_parts(s, up, lo, Rp, legs[s][1])
        return out

    def _leg_twist(self, up, lo, Rp):
        """Thigh twist (rad) that a knee bending towards lo needs, relative to an untwisted swing."""
        RpT = Rp.to_3x3().transposed()
        ul = (RpT @ up).normalized(); fl = (RpT @ lo).normalized()
        y0 = Vector((0, 0, -1)).rotation_difference(ul) @ Vector((0, 1, 0)); y0 = y0 - ul * y0.dot(ul)
        fp = fl - ul * fl.dot(ul)
        if y0.length < 1e-6 or fp.length < 1e-3:
            return 0.0
        y0.normalize(); want = -fp.normalized()
        return math.atan2(y0.cross(want).dot(ul), y0.dot(want))

    def _knee_within_limits(self, s, H, up, lo, Rp, lim_deg: float = 45.0):
        """Same hip and ankle, but the knee placed on its circle (around the hip-ankle line) as close as
        possible to where the dancer's knee points while the hip twist stays possible. So the foot still
        lands exactly where it should (no floating foot from a clamped twist)."""
        T = H + up + lo
        lim = math.radians(lim_deg)
        bend = up.angle(lo) if up.length > 1e-6 and lo.length > 1e-6 else 0.0
        if bend < math.radians(12) or abs(self._leg_twist(up, lo, Rp)) <= lim:
            return up, lo
        l1, l2 = up.length, lo.length
        d = T - H; dist = d.length
        if dist < 1e-6:
            return up, lo
        dn = d / dist
        ca = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist)
        ca = max(-1.0, min(1.0, ca)); sa = math.sqrt(max(0.0, 1 - ca * ca))
        C = H + dn * (l1 * ca); r = l1 * sa
        K0 = H + up
        e1 = K0 - C - dn * (K0 - C).dot(dn)
        if e1.length < 1e-6:
            return up, lo
        e1.normalize(); e2 = dn.cross(e1)
        best = None
        for k in range(1, 37):
            for sg in (1, -1):
                a = sg * k * math.radians(5)
                K = C + (e1 * math.cos(a) + e2 * math.sin(a)) * r
                u2, l2v = K - H, T - K
                if abs(self._leg_twist(u2, l2v, Rp)) <= lim:
                    best = (u2, l2v); break
            if best:
                break
        return best if best else (up, lo)

    def foot_world(self, s):
        b = self.pb[f"FK_Foot.{s}"]
        M = b.matrix @ b.bone.matrix_local.inverted()
        return [M @ p for p in self.feet[s]["pts"]]

    def foot_part(self, s, d: Vector, Rs):
        """Foot = shin rotation + an ankle pitch only (no ankle twist: the foot's heading comes from the
        hip). The sole stays flat on the floor; the heel lifts only for a real tiptoe in the video, or
        when the shin leans far over the toes. Ankle range: 25 deg up, 50 deg down."""
        Rs = Rs.to_3x3()
        pitch = math.atan2(-d.z, max(Vector((d.x, d.y, 0)).length, 1e-6)) if d.length > 1e-6 else 0.0
        pitch -= self.pitch0.get(s, 0.0)
        target = max(math.radians(-8), min(math.radians(50), pitch * 0.8))     # toes down = +
        vc = getattr(self, "contact", None)
        planted = vc is not None and getattr(self, "cur_i", None) is not None and self.cur_i < len(vc) \
            and bool(vc[self.cur_i, 0 if s == "L" else 1])
        if planted:
            target = 0.0          # standing on the floor: sole flat
            hu = _MOTION_I.get("heel_up")      # ...unless the free foot stands on its ball (on-beat legs)
            if hu is not None and self.cur_i < len(hu):
                target = math.radians(float(hu[self.cur_i, 0 if s == "L" else 1]))
        a = Rs @ Vector((0, 1, 0)); b = Rs @ Vector((0, 0, 1))
        # toe direction t(phi) = cos(phi) a + sin(phi) b ; want t.z = -sin(target)
        want = -math.sin(target)
        Rm = math.hypot(a.z, b.z)
        if Rm > 1e-6:
            al = math.atan2(b.z, a.z)
            c = max(-1.0, min(1.0, want / Rm))
            cands = [al + math.acos(c), al - math.acos(c)]
            phi = min(cands, key=lambda x: abs((x + math.pi) % (2 * math.pi) - math.pi))
            phi = (phi + math.pi) % (2 * math.pi) - math.pi
        else:
            phi = 0.0
        # a planted foot stays flat even with the knee far forward (crouch / plie): a 25 deg ankle stopped
        # it and both feet stood on tiptoe for half the dance
        up_lim = math.radians(ANKLE_UP_PLANTED if planted else 25)
        phi = max(math.radians(-50), min(up_lim, phi))
        if s in self.prev_phi:
            phi = self.prev_phi[s] + (phi - self.prev_phi[s]) * 0.6
        self.prev_phi[s] = phi
        self.set_abs(f"FK_Foot.{s}", Rs @ Matrix.Rotation(phi, 3, "X"))

    def place_foot(self, s, d: Vector, shin: Vector, Rp):
        """Sole flat on the floor, turned like the dancer's foot (heel->toe), never twisted far from the hips.
        The heel lifts (toes down) when the video shows it, or when the shin leans too far over the toes."""
        f0 = self.feet[s]["f0"]; Z = Vector((0, 0, 1))
        pf = Rp.to_3x3() @ f0; pf.z = 0
        pf = pf.normalized() if pf.length > 1e-6 else f0.copy()
        h = Vector((d.x, d.y, 0))
        if d.length < 1e-6 or h.length < 0.3 * d.length:
            h = pf.copy()
        h.normalize()
        a = math.atan2(pf.cross(h).z, pf.dot(h))
        lim = math.radians(35)
        a = max(-lim, min(lim, a))
        h = Matrix.Rotation(a, 3, "Z") @ pf
        pitch = math.atan2(-d.z, max(Vector((d.x, d.y, 0)).length, 1e-6)) if d.length > 1e-6 else 0.0
        # relative to how this dancer normally stands (camera angle tilts the heel->toe line): only a real
        # heel lift / pointed toe tilts the foot
        pitch -= self.pitch0.get(s, 0.0)
        pitch = max(math.radians(-8), min(math.radians(50), pitch * 0.8))
        up_shin = -shin.normalized() if shin.length > 1e-6 else Z
        for _ in range(12):                       # ankle can't bend much past 25 deg: lift the heel instead
            fd = h * math.cos(pitch) - Z * math.sin(pitch)
            if math.degrees(up_shin.angle(fd)) >= 65 or pitch > math.radians(60):
                break
            pitch += math.radians(5)
        fd = (h * math.cos(pitch) - Z * math.sin(pitch)).normalized()
        if s in self.prev_foot:
            fd = self.prev_foot[s].lerp(fd, 0.6).normalized()
        self.prev_foot[s] = fd.copy()
        up = Z - fd * Z.dot(fd)
        self.aim_vec(f"FK_Foot.{s}", f0, Z, fd, up)

    def wrist(self, side, P, D, lo_a, y2, x2, ids):
        """Hand direction: the dancer's wrist bend (wrist -> knuckles, max 40 deg) plus a little drag
        against fast forearm swings (follow-through), smoothed so finger-landmark noise doesn't shake it."""
        wr, ix = ids
        hd = D((P[ix] + P[ix - 2]) / 2 - P[wr])   # middle of index and pinky knuckles
        q = Quaternion()
        if hd.length > 1e-6 and lo_a.length > 1e-6:
            qm = lo_a.normalized().rotation_difference(hd.normalized())
            w = max(0.0, min(1.0, hd.length / (0.25 * lo_a.length)))      # foreshortened hand -> trust less
            ang = min(qm.angle, math.radians(40)) * 0.75 * w
            if qm.angle > 1e-6:
                q = Quaternion(qm.axis, ang)
        prev = self.prev_fore.get(side)
        if prev is not None and y2.angle(prev) > 1e-4:
            qd = y2.rotation_difference(prev)
            q = Quaternion(qd.axis, min(qd.angle * 0.35, math.radians(15))) @ q
        if side in self.prev_hand:
            q = self.prev_hand[side].slerp(q, 0.5)
        self.prev_fore[side] = y2.copy()
        # never bend the hand into the body: less bend until the whole hand (exact mesh tip) stays outside
        Wp = self.pb[f"FK_Hand.{side}"].head.copy()
        tip_rest = self.tip_rest[side]
        def hits(qq):
            tip = (self._f3(qq @ y2, qq @ x2) @ self.Fl2[side]) @ tip_rest
            return self._hit_body(Wp + tip, 0.02) or self._hit_body(Wp + tip * 0.5, 0.02)
        if hits(q):
            base_hit = hits(Quaternion())
            for k in (0.6, 0.3, 0.0):
                qq = Quaternion().slerp(q, k)
                if not hits(qq):
                    q = qq; break
            else:
                if not base_hit:
                    q = Quaternion()
                else:   # straight hand is inside too: bend it away from the body instead
                    best = None
                    for ax in (x2, -x2, x2.cross(y2), -x2.cross(y2)):
                        qq = Quaternion(ax.normalized(), math.radians(35))
                        if not hits(qq):
                            best = qq; break
                    q = best if best is not None else Quaternion()
        hy, hx = q @ y2, q @ x2
        self.prev_hand[side] = q.copy()
        return hy, hx

    # ------------------------------------------------------------------------------------------
    # Anatomical limbs (part rotations, like an animator posing a Roblox avatar). Every rotation below is
    # the part's rotation relative to its parent part, in the parent's frame (x right, y front, z up);
    # parts rest hanging down. The exported emote is exactly these rotations, on any avatar.
    def _hinge(self, key, u, f, ref_front, flex_front: bool, twist_lim: float, heading=None, out_dir=None):
        """Upper part along u, lower part along f, bending like a hinge only: elbows close towards the
        front of the upper arm, knees towards the back of the thigh. The upper part's twist about its own
        axis stays within +-twist_lim of the natural one (no 180/360 deg spins).
        Returns (R_upper, R_lower_rel, bend)."""
        ul = u.normalized() if u.length > 1e-6 else Vector((0, 0, -1))
        fl = f.normalized() if f.length > 1e-6 else ul.copy()
        bend = min(ul.angle(fl), math.radians(150))
        def proj(v):
            w = v - ul * v.dot(ul)
            return w.normalized() if w.length > 1e-4 else None
        # natural (untwisted) orientation: for arms a pure swing from the T-pose (arm straight out to the
        # side) - never singular, an arm can't point into the body; for legs a pure swing from hanging down
        if out_dir is not None:
            y0 = proj(out_dir.rotation_difference(ul) @ Vector((0, 1, 0)))
        else:
            y0 = proj(Vector((0, 0, -1)).rotation_difference(ul) @ Vector((0, 1, 0)))
        y0 = y0 or proj(ref_front) or Vector((0, 1, 0))
        fperp = proj(fl)
        want = None
        if fperp is not None:
            want = fperp if flex_front else -fperp
        w = max(0.0, min(1.0, (math.degrees(bend) - 6.0) / 14.0))     # straight limb: bend plane undefined
        prev = self.prev_front.get(key)
        fallback = proj(heading) if heading is not None else None
        if fallback is None:
            fallback = proj(prev) if prev is not None else y0
        fallback = fallback or y0
        yd = fallback if want is None else (want * w + fallback * (1 - w))
        yd = proj(yd) or y0
        # twist limit relative to the natural (front facing) orientation
        tw = math.atan2(y0.cross(yd).dot(ul), y0.dot(yd))
        # continuity: the same twist +-360 closest to last frame's (no jump from +lim to -lim), then limit
        ptw = self.prev_front.get(key + "_tw")
        if ptw is not None:
            tw += 2 * math.pi * round((ptw - tw) / (2 * math.pi))
        lim = math.radians(twist_lim)
        tw_raw = tw
        tw = max(-lim, min(lim, tw))
        if ptw is not None:                       # and never more than 25 deg of twist change per key
            # fast twists only when the elbow is clearly bent (its plane is well defined); a nearly straight
            # or hidden elbow has a wobbly plane and flicked 30+ deg per frame
            fast = ARM_TW_STEP if (bend > math.radians(35) or not TW_BEND_GATE) else 25.0
            step = math.radians(max(40, fast) if abs(ptw) > lim else fast)   # unwind faster beyond the limit
            if key.startswith("leg"):
                step = math.radians(70)        # the knee's direction follows the leg's geometry
            tw = ptw + max(-step, min(step, tw - ptw))
        if os.environ.get("ORNA_DEBUG_HINGE") and key == os.environ["ORNA_DEBUG_HINGE"]:
            print("HINGE", getattr(self, "cur_i", -1), round(math.degrees(tw_raw), 1), round(math.degrees(tw), 1),
                  round(math.degrees(bend), 1), flush=True)
        self.prev_front[key + "_tw"] = tw
        yd = (Quaternion(ul, tw) @ y0).normalized()
        self.prev_front[key] = yd.copy()
        z = -ul
        x = yd.cross(z)
        Ru = Matrix((x, yd, z)).transposed()
        Rl = Matrix.Rotation(bend if flex_front else -bend, 3, "X")
        return Ru, Rl, bend

    def _arm_candidates(self, side, prefer_front: bool):
        out_sign = -1.0 if side == "L" else 1.0
        dirs = []
        fwd, back = Vector((1, 0, 0)), Vector((-1, 0, 0))
        outw = Vector((0, -out_sign, 0))          # rotation about front axis that swings the arm outwards
        first = (fwd, (fwd + outw).normalized(), outw) if prefer_front else (back, (back + outw).normalized(), outw)
        second = ((back + outw).normalized(), back) if prefer_front else ((fwd + outw).normalized(), fwd)
        for deg in range(5, 95, 5):
            for ax in first:
                dirs.append(Quaternion(ax, math.radians(deg)).to_matrix())
            if deg >= 15:
                for ax in second:
                    dirs.append(Quaternion(ax, math.radians(deg)).to_matrix())
        return dirs

    def arm_parts(self, side, P, D, Rc, Rp, ids):
        """Pose one arm: shoulder->elbow and elbow->wrist directions of the dancer, a real elbow hinge,
        a limited wrist, then keep elbow, forearm and hand OUT of the body on both test bodies (blocky
        and tall human): the arm turns at the shoulder just enough (forwards for hands in front of the
        body, backwards for hands behind it, outwards otherwise)."""
        from r15body import arm_hits
        sh, el, wr, ix = ids
        RcT = Rc.to_3x3().transposed()
        u = RcT @ D(P[el] - P[sh]); f = RcT @ D(P[wr] - P[el])
        Ch = (P[11] + P[12]) / 2
        hw = max((P[12] - P[11]).length / 2, 1e-3)
        tl = max(((P[23] + P[24]) / 2 - Ch).length, 1e-3)
        vh = RcT @ (P[wr] - Ch)
        over_body = abs(vh.x) < 1.1 * hw and -1.25 * tl < vh.z < 0.2 * tl
        behind = over_body and vh.y < -0.07
        hkey = "arm" + side
        hstate = (self.prev_front.get(hkey), self.prev_front.get(hkey + "_tw"))
        odir = Vector((-1, 0, 0)) if side == "L" else Vector((1, 0, 0))
        Ru, Rl, bend = self._hinge(hkey, u, f, Vector((0, 1, 0)), True, 100.0, out_dir=odir)
        Rf = Ru @ Rl
        # wrist: the dancer's hand bend, limited and smoothed (in the forearm's frame)
        Rh_rel = self.hand_bend(side, P, D, RcT, Rf, (wr, ix))
        Rh = Rf @ Rh_rel
        Rlow = RcT @ Rp.to_3x3()
        S = "Left" if side == "L" else "Right"
        hits = arm_hits(S, Ru, Rf, Rh, Rlow)
        if hits:
            if hits == {"Hand"}:
                for k in (0.5, 0.0):
                    Rh2 = Rf @ Matrix.Identity(3).lerp(Rh_rel, k) if k else Rf
                    if not arm_hits(S, Ru, Rf, Rh2, Rlow):
                        Rh, hits = Rh2, set(); break
            if hits and IK_DEPTH:
                # keep the hand where the camera sees it, only move it forward (or back) out of the body:
                # two-bone IK to the same wrist pushed in depth; shoulder AND elbow adapt
                from r15body import BODIES
                Jt = BODIES["tall"]["J"]
                Lu = float(np.linalg.norm(Jt[S + "LowerArm"] - Jt[S + "UpperArm"]))
                Lf = float(np.linalg.norm(Jt[S + "Hand"] - Jt[S + "LowerArm"]))
                e0 = u.normalized() * Lu; w0 = e0 + f.normalized() * Lf
                sgn = -1.0 if behind else 1.0
                for kd in (0.12, 0.24, 0.36, 0.5, 0.65, 0.8, 1.0, 1.2):
                    w1 = w0 + Vector((0, sgn * kd * Lu, 0))
                    dist = min(w1.length, (Lu + Lf) * 0.999); dist = max(dist, abs(Lu - Lf) + 1e-3)
                    dn = w1.normalized()
                    pole = e0 - dn * e0.dot(dn)
                    if pole.length < 1e-4:
                        continue
                    pole.normalize()
                    ca = max(-1.0, min(1.0, (Lu * Lu + dist * dist - Lf * Lf) / (2 * Lu * dist)))
                    e1 = dn * (Lu * ca) + pole * (Lu * math.sqrt(max(0.0, 1 - ca * ca)))
                    u1, f1 = e1, dn * dist - e1
                    self.prev_front[hkey], self.prev_front[hkey + "_tw"] = hstate
                    Ru2, Rl2, _ = self._hinge(hkey, u1, f1, Vector((0, 1, 0)), True, 100.0, out_dir=odir)
                    Rf2 = Ru2 @ Rl2; Rh2 = Rf2 @ Rh_rel
                    if not arm_hits(S, Ru2, Rf2, Rh2, Rlow):
                        Ru, Rf, Rh, hits = Ru2, Rf2, Rh2, set()
                        break
                if hits:      # nothing found: restore the hinge memory of the original solve
                    self.prev_front[hkey], self.prev_front[hkey + "_tw"] = hstate
                    self._hinge(hkey, u, f, Vector((0, 1, 0)), True, 100.0, out_dir=odir)
            if hits:
                cands = ([q.to_matrix() for q in _ranked_cands(side, not behind, Rc.to_3x3(), Ru, Rf)]
                         if DEPTH_FIRST else self._arm_candidates(side, not behind))
                for Q in cands:
                    Q = _untwisted(Q, Ru, side)
                    if not arm_hits(S, Q @ Ru, Q @ Rf, Q @ Rh, Rlow):
                        Ru, Rf, Rh = Q @ Ru, Q @ Rf, Q @ Rh
                        hits = set(); break
        self.arm_unsolved[side] = bool(hits)
        R3 = Rc.to_3x3()
        self.set_abs(f"FK_UpperArm.{side}", R3 @ Ru)
        self.set_abs(f"FK_LowerArm.{side}", R3 @ Rf)
        self.set_abs(f"FK_Hand.{side}", R3 @ Rh)

    def _palm_twist(self, side, P, D, RcT, Rf, ids, q):
        """Which way the palm faces, read from the wrist / index / pinky points. Without it the palm just
        followed the forearm's roll and often faced the camera flat with the fingers up (a stiff 'stop'
        hand); dancers' palms face the body, the floor, or the camera as the video shows."""
        wr, ix = ids
        pk = ix - 2
        a = P[ix] - P[wr]; b = P[pk] - P[wr]
        n = a.cross(b) if hasattr(a, "cross") else None
        if n is None or n.length < 1e-9:
            return q
        if side == "L":
            n = -n
        nt = RcT @ D(n)
        Rh = q.to_matrix() @ Rf
        axis = Rh @ Vector((0, 0, -1))
        cur = Rh @ Vector((1.0 if side == "L" else -1.0, 0, 0))
        nt = nt - axis * nt.dot(axis); cur = cur - axis * cur.dot(axis)
        if nt.length < 1e-6 or cur.length < 1e-6:
            return q
        nt.normalize(); cur.normalize()
        ang = math.atan2(cur.cross(nt).dot(axis), cur.dot(nt))
        # confidence: the hand must look big enough in the 3D points (tiny hands = noise)
        w_ = max(0.0, min(1.0, (a.length + b.length) / (0.5 * max((P[wr] - P[wr - 2]).length, 1e-3)) - 0.3))
        ang = max(-math.radians(PALM_TWIST), min(math.radians(PALM_TWIST), ang)) * PALM_GAIN * w_
        return Quaternion(axis, ang) @ q

    def hand_bend(self, side, P, D, RcT, Rf, ids):
        """Wrist bend relative to the forearm (max 40 deg, smoothed) + a little drag on fast swings."""
        wr, ix = ids
        hd = RcT @ D((P[ix] + P[ix - 2]) / 2 - P[wr])
        fore = Rf @ Vector((0, 0, -1))
        q = Quaternion()
        if hd.length > 1e-6:
            qm = fore.rotation_difference(hd.normalized())
            w_ = max(0.0, min(1.0, hd.length / (0.25 * max((P[wr] - P[wr - 2]).length, 1e-3))))
            if qm.angle > 1e-6:
                q = Quaternion(qm.axis, min(qm.angle, math.radians(WRIST_BEND_MAX)) * WRIST_GAIN * w_)
        prev = self.prev_fore.get(side)
        if prev is not None and fore.angle(prev) > 1e-4:
            qd = fore.rotation_difference(prev)
            q = Quaternion(qd.axis, min(qd.angle * 0.3, math.radians(12))) @ q
        if PALM_TWIST > 0:
            q = self._palm_twist(side, P, D, RcT, Rf, ids, q)
        if side in self.prev_hand and WRIST_SPRING <= 0:
            q = self.prev_hand[side].slerp(q, 0.5)
        self.prev_fore[side] = fore.copy(); self.prev_hand[side] = q.copy()
        # to the forearm's own frame, and never more than 40 deg
        rel = Rf.transposed() @ q.to_matrix() @ Rf
        qr = rel.to_quaternion()
        if qr.angle > math.radians(WRIST_BEND_MAX):
            qr = Quaternion(qr.axis, math.radians(WRIST_BEND_MAX))
        return qr.to_matrix()

    def leg_parts(self, side, up, lo, Rp, heading):
        """Thigh along up, shin along lo, knee hinge bending backwards only, thigh twist +-45 deg (the
        toes point where the knee points: feet turn from the hip, not by twisting the ankle)."""
        RpT = Rp.to_3x3().transposed()
        hd = RpT @ heading if heading is not None and heading.length > 1e-6 else None
        if hd is not None:
            hd = Vector((hd.x, hd.y, 0))
            hd = hd.normalized() if hd.length > 1e-6 else None
        Rt, Rl, bend = self._hinge("leg" + side, RpT @ up, RpT @ lo, Vector((0, 1, 0)), False, 52.0, heading=hd)
        # the shin goes EXACTLY where the foot must land (a nearly straight knee's plane is invisible, a
        # foot off the floor is not); a bent knee stays a pure hinge because its plane already matches
        fl = Rt.transposed() @ (RpT @ lo)
        if fl.length > 1e-6:
            Rl = Vector((0, 0, -1)).rotation_difference(fl.normalized()).to_matrix()
        R3 = Rp.to_3x3()
        self.set_abs(f"FK_UpperLeg.{side}", R3 @ Rt)
        self.set_abs(f"FK_LowerLeg.{side}", R3 @ Rt @ Rl)
        return R3 @ Rt @ Rl

    def pose_frame(self, P, rootx: float, depth: float, signs: dict | None = None):
        signs = signs or {}
        # arm depth now comes from the picture's shortening (clean.py) -> not flattened again here; turns
        # (depth < base) still reduce it
        da = min(1.0, depth * ARM_DEPTH_SCALE)
        D = lambda v: Vector((v.x, v.y * da, v.z))  # noqa: E731
        Lh, Rh, Ls, Rs = P[23], P[24], P[11], P[12]
        spine = (Ls + Rs) / 2 - (Lh + Rh) / 2
        # the spine's forward/back lean is read well from the video (unlike arm depth), so it is not
        # flattened like the arms are; official Roblox dances lean the torso ~25 deg (p90), ours were ~10
        sd = max(depth, SPINE_DEPTH)
        spine_d = Vector((spine.x, spine.y * sd, spine.z))
        # hips: the hip LINE from the video sets the side tilt (one hip up) - it used to be squared to a
        # mostly-vertical 'up', which threw the hip sway away (ours ~10 deg vs ~26 deg in UGC dances)
        pel_up = spine_d.normalized() * PELVIS_FOLLOW + UP * (1 - PELVIS_FOLLOW)
        hl = Rh - Lh
        if HIP_ROLL < 1.0:   # partial: blend the hip line's vertical part
            hl = Vector((hl.x, hl.y, hl.z * HIP_ROLL))
        Rp = frame_x(hl, pel_up) if HIP_ROLL > 0 else frame(Rh - Lh, pel_up)
        # the pelvis only takes part of the lean (PELVIS_FOLLOW), so the hip->shoulder line of the rig
        # leaned ~20 % less than the dancer's: tilt the chest a bit more so the whole line matches the video
        chest_up = spine_d
        if CHEST_COMP > 0 and spine_d.length > 1e-6:
            s_ = spine_d.normalized(); p_ = Rp.col[2].to_3d().normalized()
            c_ = s_ * (self.low_len + self.up_len) - p_ * self.low_len
            if c_.length > 1e-6 and c_.normalized().dot(s_) > 0.8:
                chest_up = s_.lerp(c_.normalized(), CHEST_COMP)
        Rc = frame(Rs - Ls, chest_up)
        # a waist can't twist half a turn: during spins (or hips hidden at the bottom of the video) the
        # pelvis turns with the chest, keeping at most 50 deg of twist between them
        cx_, px_ = Rc.col[0].to_3d(), Rp.col[0].to_3d()
        cx_.z = 0; px_.z = 0
        if cx_.length > 1e-6 and px_.length > 1e-6:
            a = math.atan2(px_.cross(cx_).z, px_.dot(cx_))
            lim = math.radians(50)
            if abs(a) > lim:
                Rp = Matrix.Rotation(a - math.copysign(lim, a), 3, "Z") @ Rp.to_3x3()
        hx = P[8] - P[7]
        hz = hx.cross(P[0] - (P[7] + P[8]) / 2).normalized()
        # the head follows the face (nods / tilts read from the video were halved by a 50% chest blend)
        Rhd = frame(hx, hz * HEAD_FOLLOW + Rc.col[2] * (1 - HEAD_FOLLOW))
        for b in ("TORSO", "UpTorso", "LowTorso", "HEAD"):
            self.pb[b].location = (0, 0, 0); self.pb[b].rotation_euler = (0, 0, 0)
            self.pb[b].rotation_quaternion = (1, 0, 0, 0)
        self.vl.update()
        # balance: when the chest leans one way the hips move the other way (centre of mass stays over the
        # feet) - this gives the forward/back hip motion official/UGC dances have (ours had almost none)
        cu = Rc.col[2].to_3d()
        dy = -BALANCE * self.torso_len * cu.y
        lim = 0.45 * self.torso_len
        dy = lim * math.tanh(dy / lim) if lim > 0 else 0.0
        base = Vector((rootx, dy, self.torso_z))
        self.set_abs("TORSO", Rp, base)
        self.set_abs("LowTorso", Rp)
        self.set_abs("UpTorso", Rc)
        self.set_abs("HEAD", Rhd)
        X = Vector((1, 0, 0))
        chest_x, pelvis_x = Rc.col[0].to_3d(), Rp.col[0].to_3d()
        legs = {}
        for side, (sh, el, wr, ix, hp, kn, an, he, to) in {
                "L": (11, 13, 15, 19, 23, 25, 27, 29, 31), "R": (12, 14, 16, 20, 24, 26, 28, 30, 32)}.items():
            self.arm_parts(side, P, D, Rc, Rp, (sh, el, wr, ix))
            # knee bend seen from the front happens in depth (knee comes forward): flattening it like the
            # arms straightened our knees 10-20 deg versus the video, so legs use the spine's depth
            DL = lambda v: Vector((v.x, v.y * sd * LEG_DEPTH_MUL, v.z))  # noqa: E731
            up_l, lo_l = DL(P[kn] - P[hp]), DL(P[an] - P[kn])
            n_leg = self.hinge_axis("leg" + side, up_l, lo_l, -pelvis_x, Rp, signs.get("leg" + side, 1.0))          # knees flex backward -> -X at rest
            lg = self.leggeo[side]
            self.aim_vec(f"FK_UpperLeg.{side}", lg["o1"], -X, up_l, n_leg)
            self.aim_vec(f"FK_LowerLeg.{side}", lg["o2"], -X, lo_l, n_leg)
            legs[side] = (n_leg, DL(P[to] - P[he]))
        for side, Rs in self.plant_feet(legs, pelvis_x, Rp).items():
            self.foot_part(side, legs[side][1], Rs)
        low = min(p.z for s_ in ("L", "R") for p in self.foot_world(s_))
        self.set_abs("TORSO", Rp, base + Vector((0, 0, self.rest_foot_z - low)))
        for b in FK:
            self.prev_basis[b] = self.pb[b].matrix_basis.copy()


SPINE_DEPTH = float(os.environ.get("ORNA_SPINE_DEPTH", "1.0"))
CHEST_COMP = float(os.environ.get("ORNA_CHEST_COMP", "0.5"))
ROOT_SCALE_XY = os.environ.get("ORNA_ROOT_SCALE_XY", "1") == "1"
FOOT_PIC = float(os.environ.get("ORNA_FOOT_PIC", "1.0"))        # pull ankles onto the video foot position (picture x)
FOOT_PIC_MAX = float(os.environ.get("ORNA_FOOT_PIC_MAX", "0.2"))  # x leg length
TURN_STEP = float(os.environ.get("ORNA_TURN_STEP", "75"))    # degrees of body turn per step (0 = off)
TURN_RATE = float(os.environ.get("ORNA_TURN_RATE", "3.0"))   # deg/frame of hip-line turn that counts as turning
TURN_LIFT = float(os.environ.get("ORNA_TURN_LIFT", "0.15"))  # x leg length, lift of a turn step
TURN_MIN = float(os.environ.get("ORNA_TURN_MIN", "150"))
TURN_SEEN_SKIP = os.environ.get("ORNA_TURN_SEEN_SKIP", "0") == "1"  # spins blur the feet: step anyway     # only real turns (deg) get steps, not small twists
STEP_LIFT = float(os.environ.get("ORNA_STEP_LIFT", "0.08"))     # x leg length, lift of a foot that travels while "standing"
STEP_SPEED = float(os.environ.get("ORNA_STEP_SPEED", "0.012"))  # x leg length per frame = travelling
PELVIS_FOLLOW = float(os.environ.get("ORNA_PELVIS_FOLLOW", "0.45"))
BALANCE = float(os.environ.get("ORNA_BALANCE", "0.3"))
LEG_DEPTH_MUL = float(os.environ.get("ORNA_LEG_DEPTH_MUL", "1.0"))
CONTACT_STILL = float(os.environ.get("ORNA_CONTACT_STILL", "0.025"))
ARM_TW_STEP = float(os.environ.get("ORNA_ARM_TW_STEP", "60"))
STEP_ARC = float(os.environ.get("ORNA_STEP_ARC", "0.5"))
CONTACT_MOVE = float(os.environ.get("ORNA_CONTACT_MOVE", "0.1"))
ANKLE_UP_PLANTED = float(os.environ.get("ORNA_ANKLE_UP_PLANTED", "45"))
CONTACT_MIN = int(os.environ.get("ORNA_CONTACT_MIN", "3"))
STEP_MIN_KEYS = int(os.environ.get("ORNA_STEP_MIN_KEYS", "4"))
TW_BEND_GATE = os.environ.get("ORNA_TW_BEND_GATE", "0") == "1"
SOFT_SPIN_LIMBS = os.environ.get("ORNA_SOFT_SPIN_LIMBS", "0") == "1"
LOCK_CAP = float(os.environ.get("ORNA_LOCK_CAP", "0.12"))
CROUCH_CAP = float(os.environ.get("ORNA_CROUCH_CAP", "0.3"))
CROUCH_SOFT = float(os.environ.get("ORNA_CROUCH_SOFT", "0.5"))
SOFT_ALL_ITERS = int(os.environ.get("ORNA_SOFT_ALL_ITERS", "0"))
_SOFT_TORSO = {"TORSO", "UpTorso", "LowTorso", "HEAD", "FK_LowerTorso", "FK_UpperTorso", "LowerTorso", "UpperTorso", "HumanoidRootPart", "Root", "root", "FK_Root", "FK_HumanoidRootPart", "FK_Head", "Head"}
SOFT_TORSO_SPLIT = os.environ.get("ORNA_SOFT_TORSO_SPLIT", "1") == "1"
SOFT_TORSO_DIFF = math.radians(float(os.environ.get("ORNA_SOFT_TORSO_DIFF", "45")))
SOFT_MAX_DIFF = math.radians(float(os.environ.get("ORNA_SOFT_MAX_DIFF", "181")))
SOFT_NEAR = float(os.environ.get("ORNA_SOFT_NEAR", "0.6"))
ARM_DEPTH_SCALE = float(os.environ.get("ORNA_ARM_DEPTH_SCALE", "1.82"))
IK_DEPTH = os.environ.get("ORNA_IK_DEPTH", "1") == "1"
IK_MESH = os.environ.get("ORNA_IK_MESH", "1") == "1"
HEAD_FOLLOW = float(os.environ.get("ORNA_HEAD_FOLLOW", "1.0"))
HIP_ROLL = float(os.environ.get("ORNA_HIP_ROLL", "1.0"))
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


_MOTION_I: dict = {}
_DBG_ON: dict = {}


def foot_contacts_2d(I, aspect: float) -> np.ndarray | None:
    """Feet on the floor from the PICTURE (more reliable than MediaPipe's 3D heights with low / tilted
    cameras): the lowest point of each foot close to the lowest foot of that frame, relative to the
    dancer's torso length in the picture, and not moving up/down fast. None if the feet aren't visible."""
    n = len(I)
    feet = ((27, 29, 31), (28, 30, 32))
    vis = np.stack([I[:, list(f), 3].max(1) for f in feet], 1)
    if np.mean(vis > 0.5) < 0.6:
        return None
    low = np.stack([I[:, list(f), 1].max(1) for f in feet], 1)               # image y grows downwards
    sh = (I[:, 11, :2] + I[:, 12, :2]) / 2; hp = (I[:, 23, :2] + I[:, 24, :2]) / 2
    tl = np.median(np.hypot((sh[:, 0] - hp[:, 0]) * aspect, sh[:, 1] - hp[:, 1]))
    ground = low.max(1, keepdims=True)
    k = 4
    pad = np.pad(low, ((k, k), (0, 0)), mode="edge")
    sm = np.stack([np.convolve(pad[:, j], np.ones(2 * k + 1) / (2 * k + 1), mode="valid") for j in (0, 1)], 1)
    vz = np.abs(np.gradient(sm, axis=0)) * 30
    c = ((ground - low) < 0.13 * tl) & (vz < 1.0 * tl)
    still = np.zeros_like(c)
    if CONTACT_STILL > 0:
        # a foot that stays still in the picture stands on the floor even when it looks higher than the
        # other foot: the camera looks down a little, so a planted foot further away sits higher
        for j, an in ((0, 27), (1, 28)):
            p2 = np.stack([I[:, an, 0] * aspect, I[:, an, 1]], 1)
            v = np.linalg.norm(np.gradient(p2, axis=0), axis=1) / max(tl, 1e-6)
            v = np.convolve(np.pad(v, 3, mode="edge"), np.ones(7) / 7, mode="valid")
            st_ = (v < CONTACT_STILL) & ((ground[:, 0] - low[:, j]) < 0.9 * tl)
            c[:, j] |= st_
            still[:, j] = st_
            if CONTACT_MOVE > 0:
                # ...and a foot that moves fast across the picture is stepping, even close to the floor
                c[:, j] &= ~(v > CONTACT_MOVE)
    c[vis < 0.3] = False
    still[vis < 0.3] = False
    _MOTION_I["still"] = still
    return c


def foot_contacts(W, I=None, aspect: float = 0.5625) -> np.ndarray:
    """Which feet stand on the floor in the video, per frame (n, 2) for (L, R): the lowest point of the
    foot (heel / toe / ankle) near the lowest foot of that moment and not moving fast vertically.
    (z is up in W; units are metres of the dancer.)"""
    n = len(W)
    low = np.stack([W[:, [27, 29, 31], 2].min(1), W[:, [28, 30, 32], 2].min(1)], 1)     # (n, 2)
    tl = np.median(np.linalg.norm((W[:, 11] + W[:, 12]) / 2 - (W[:, 23] + W[:, 24]) / 2, axis=1))
    ground = low.min(1, keepdims=True)
    k = 5
    pad = np.pad(low, ((k, k), (0, 0)), mode="edge")
    sm = np.stack([np.convolve(pad[:, j], np.ones(2 * k + 1) / (2 * k + 1), mode="valid") for j in (0, 1)], 1)
    vz = np.abs(np.gradient(sm, axis=0)) * 30
    c = ((low - ground) < 0.14 * tl) & (vz < 0.9 * tl)
    if I is not None:
        c2 = foot_contacts_2d(I, aspect)
        if c2 is not None:
            vis = np.stack([I[:, [27, 29, 31], 3].max(1), I[:, [28, 30, 32], 3].max(1)], 1)
            spin = _MOTION_I.get("spin")
            if spin is not None and len(spin) == n:
                vis = np.where(spin[:, None], 0.0, vis)   # spins: the rebuilt steps decide, not the blur
            c = np.where(vis > 0.5, c2, c)           # trust the picture where the feet are visible
    # in a turn only the pivot foot stands; the free foot paddles (taps) and must never be pinned
    sup = _MOTION_I.get("spin_sup")
    if sup is not None and len(sup) == n:
        for j, an in ((0, 27), (1, 28)):
            m_ = sup > 0
            c[m_, j] = (sup[m_] == an) | (sup[m_] == 55)    # 55 = both feet planted (step turn)
    # remove flicker: a contact/lift must last at least CONTACT_MIN frames (a 3-6 frame gap became a
    # 2-3 key 'step' arc: the knee snapped up 30-40 deg and back)
    out = c.copy()
    for j in (0, 1):
        x = c[:, j].astype(int); i = 0
        while i < n:
            e = i
            while e < n and x[e] == x[i]:
                e += 1
            if e - i < CONTACT_MIN and i > 0:
                out[i:e, j] = out[i - 1, j]
            i = e
    return out


def _solve(arm, W, rootx, depthf, keys, loop: bool):
    _reset_pose(arm)
    rt = Retargeter(arm)
    poses = []
    plans = plan_hinge_signs(W, depthf, keys)
    for side, (he, to) in (("L", (29, 31)), ("R", (30, 32))):
        d = W[keys][:, to] - W[keys][:, he]
        dep = np.asarray(depthf)[keys]
        pitch = np.arctan2(-d[:, 2], np.hypot(d[:, 0], d[:, 1] * dep) + 1e-6)
        rt.pitch0[side] = float(np.percentile(pitch, 40))
    rt.contact = foot_contacts(W, _MOTION_I.get("I"), _MOTION_I.get("aspect", 0.5625))
    _MOTION_I["contact"] = rt.contact
    for k, i in enumerate(keys):
        rt.cur_i = i
        rt.pose_frame([Vector(p) for p in W[i]], float(rootx[i]), float(depthf[i]), plans[k])
        poses.append({b: arm.pose.bones[b].matrix_basis.copy() for b in FK})
    if PALM_ROLL > 0:
        _palm_roll(poses, W, keys)
    if loop:
        _close_loop(poses, keys)
    return poses


def _palm_roll(poses, W, keys):
    """The hand only bent at the wrist; the palm never turned over (pronation/supination), which made
    hands look stiff. Read the palm's roll about the forearm from the video (wrist, index and pinky
    knuckles) and add its CHANGES around the clip's typical roll as a twist of the hand about its own
    length (bone Y). Using changes keeps the average hand pose as before (no calibration needed)."""
    n = len(keys)
    if n < 6:
        return
    for sfx, (sh, el, wr, pk, ix) in (("L", (11, 13, 15, 17, 19)), ("R", (12, 14, 16, 18, 20))):
        b = f"FK_Hand.{sfx}"
        if b not in poses[0]:
            continue
        ang = np.zeros(n); ok = np.zeros(n, bool)
        for k, i in enumerate(keys):
            P = W[i]
            ax = P[wr] - P[el]; L = np.linalg.norm(ax)
            if L < 1e-6:
                continue
            ax = ax / L
            nrm = np.cross(P[ix] - P[wr], P[pk] - P[wr])
            ref = P[sh] - P[el]
            nrm = nrm - ax * nrm.dot(ax); ref = ref - ax * ref.dot(ax)
            if np.linalg.norm(nrm) < 1e-6 or np.linalg.norm(ref) < 1e-6:
                continue
            nrm /= np.linalg.norm(nrm); ref /= np.linalg.norm(ref)
            ang[k] = math.atan2(np.dot(np.cross(ref, nrm), ax), np.dot(ref, nrm)); ok[k] = True
        if ok.sum() < 0.5 * n:
            continue
        a = np.unwrap(np.where(ok, ang, np.interp(np.arange(n), np.flatnonzero(ok), ang[ok])))
        d = a - np.median(a)
        d = np.convolve(np.pad(d, 2, mode="edge"), np.ones(5) / 5, mode="valid")    # knuckle jitter
        d = np.clip(d * PALM_ROLL, -math.radians(PALM_MAX), math.radians(PALM_MAX))
        for k in range(n):
            m = poses[k][b]
            tw = Matrix.Rotation(float(d[k]), 4, "Y")
            nm = m @ tw
            nm.translation = m.translation
            poses[k][b] = nm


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


ARM_BONES = {"Left": ["FK_UpperArm.L", "FK_LowerArm.L", "FK_Hand.L"], "Right": ["FK_UpperArm.R", "FK_LowerArm.R", "FK_Hand.R"]}


def _part_rot(pb, name):
    b = pb[name]
    return b.matrix.to_3x3() @ b.bone.matrix_local.to_3x3().inverted() @ _CORR.get(name, Matrix.Identity(3)).inverted()


def _arm_cands(sfx, prefer_front):
    out_sign = -1.0 if sfx == "L" else 1.0
    fwd, back, outw = Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, -out_sign, 0))
    first = (fwd, (fwd + outw).normalized(), outw) if prefer_front else (back, (back + outw).normalized(), outw)
    second = ((back + outw).normalized(), back) if prefer_front else ((fwd + outw).normalized(), fwd)
    res = []
    for deg in range(4, 92, 4):
        for ax in first:
            res.append(Quaternion(ax, math.radians(deg)))
        if deg >= 12:
            for ax in second:
                res.append(Quaternion(ax, math.radians(deg)))
    return res


CAM_AXIS = Vector((0, 1, 0))      # the video camera looks along world Y (picture = world X/Z plane)
DEPTH_FIRST = os.environ.get("ORNA_DEPTH_FIRST", "1") == "1"


def _ranked_cands(sfx, prefer_front, Rc, Ru, Rf):
    """Collision-fix candidates ranked by how little they change what the CAMERA sees. The video cannot
    see depth: turning the arm about the in-picture axis perpendicular to the upper arm moves the hand
    forward/back while its direction in the picture stays the same - so those come first; the old
    forward/outward/back turns follow, each scored by the change in picture direction + shortening."""
    base = _arm_cands(sfx, prefer_front)
    if not DEPTH_FIRST:
        return base
    d_u, d_f = Ru @ Vector((0, 0, -1)), Rf @ Vector((0, 0, -1))
    dw = Rc @ d_u
    cands = list(base)
    proj = Vector((dw.x, 0, dw.z))
    if proj.length > 1e-3:
        aw = proj.normalized().cross(CAM_AXIS).normalized()
        ac = Rc.transposed() @ aw
        for deg in range(4, 92, 4):
            for sg in (1, -1):
                cands.append(Quaternion(ac, sg * math.radians(deg)))

    def pic(v):
        w = Rc @ v; return Vector((w.x, w.z)), Vector((w.x, w.z)).length / max(w.length, 1e-9)

    p0u, f0u = pic(d_u); p0f, f0f = pic(d_f)

    def cost(Q):
        M = Q.to_matrix()
        c = 0.0
        for (p0, f0), d, wgt in (((p0u, f0u), d_u, 1.0), ((p0f, f0f), d_f, 0.7)):
            p1, f1 = pic(M @ d)
            if p0.length > 1e-4 and p1.length > 1e-4:
                c += wgt * math.degrees(p0.angle(p1))
            c += wgt * 40.0 * abs(f1 - f0)
        wr = M @ (d_u + d_f)
        c += 0.0 if (wr.y >= (d_u + d_f).y) == prefer_front else 3.0   # mild preference: hand to the front
        return c + 0.05 * math.degrees(Q.angle)
    return sorted(cands, key=cost)


TWIST_LIM_ARM = math.radians(100)


def _untwisted(Qm, Ru, sfx):
    """Candidate arm turn Qm, plus a turn about the upper arm's own axis that keeps its twist anatomical."""
    tw, d = _arm_twist(Qm @ Ru, sfx)
    if abs(tw) <= TWIST_LIM_ARM:
        return Qm
    return Quaternion(d, math.copysign(TWIST_LIM_ARM, tw) - tw).to_matrix() @ Qm


def _repair_universal(arm, sc, poses, keys, n, loop, passes: int = 10):
    """After speed smoothing: any frame where elbow / forearm / hand / upper arm is inside the body of
    the blocky OR the tall test body gets the arm turned at the shoulder just enough (whole arm, so the
    elbow shape stays). Smoothed over neighbour keys; stops if it would make the emote too fast."""
    from r15body import arm_hits
    pb = arm.pose.bones; karr = np.array(keys)
    cur = [dict(p) for p in poses]
    for _ in range(passes):
        _write_keys(arm, sc, cur, keys, n)
        fixes = {}
        for f in range(sc.frame_start, sc.frame_end + 1):
            sc.frame_set(f)
            Rc = _part_rot(pb, "UpTorso"); RcT = Rc.transposed(); Rlow = RcT @ _part_rot(pb, "LowTorso")
            for sfx, S in (("L", "Left"), ("R", "Right")):
                Ru = RcT @ _part_rot(pb, f"FK_UpperArm.{sfx}")
                Rf = RcT @ _part_rot(pb, f"FK_LowerArm.{sfx}")
                Rh = RcT @ _part_rot(pb, f"FK_Hand.{sfx}")
                if not arm_hits(S, Ru, Rf, Rh, Rlow):
                    continue
                wrist = Ru @ Vector((0, 0, -1)) + Rf @ Vector((0, 0, -1))
                for Q in _ranked_cands(sfx, wrist.y >= -0.05, Rc, Ru, Rf):
                    Qm = _untwisted(Q.to_matrix(), Ru, sfx)
                    if not arm_hits(S, Qm @ Ru, Qm @ Rf, Qm @ Rh, Rlow):
                        k = int(np.argmin(np.abs(karr - (f - 1))))
                        Qq = Qm.to_quaternion()
                        if (k, sfx) not in fixes or Qq.angle > fixes[(k, sfx)].angle:
                            fixes[(k, sfx)] = Qq
                        break
        if not fixes:
            break
        trial = [dict(p) for p in cur]
        done = {}
        for (k, sfx), Q in sorted(fixes.items(), key=lambda kv: kv[1].angle):
            for kk, w in ((k, 1.0), (k - 1, 0.85), (k + 1, 0.85), (k - 2, 0.6), (k + 2, 0.6), (k - 3, 0.3), (k + 3, 0.3)):
                if not 0 <= kk < len(trial) or done.get((kk, sfx), -1) > Q.angle * w:
                    continue
                done[(kk, sfx)] = Q.angle * w
                sc.frame_set(keys[kk] + 1)
                b = pb[f"FK_UpperArm.{sfx}"]
                Rc = _part_rot(pb, "UpTorso")
                Qw = Rc @ Quaternion().slerp(Q, w).to_matrix() @ Rc.transposed()
                M = b.matrix.copy()
                nm = (Qw @ M.to_3x3()).to_4x4(); nm.translation = M.translation
                b.matrix = nm; bpy.context.view_layer.update()
                trial[kk][f"FK_UpperArm.{sfx}"] = b.matrix_basis.copy()
                b.matrix = M; bpy.context.view_layer.update()
        if loop:
            _close_loop(trial, keys)
        # keep it under the speed limit: smooth the frames that became too fast, then check again
        for it in range(6):
            _write_keys(arm, sc, trial, keys, n)
            fast = _fast_frames(arm, sc)
            if not len(fast):
                break
            kf = sorted({int(np.argmin(np.abs(karr - (f + 1)))) for f in fast} | {int(np.argmin(np.abs(karr - f))) for f in fast})
            trial = _soften_poses(trial, kf, radius=2 + it // 2, width=1 + it // 3)
            if loop:
                _close_loop(trial, keys)
        _write_keys(arm, sc, trial, keys, n)
        if _part_speeds(arm, sc).max() >= 0.97:
            break
        cur = trial
    _write_keys(arm, sc, cur, keys, n)
    return cur


def _arm_twist(Ru, sfx):
    """Upper-arm twist (radians, signed) relative to an untwisted swing from the T-pose; chest-local."""
    out = Vector((-1, 0, 0)) if sfx == "L" else Vector((1, 0, 0))
    d = Ru @ Vector((0, 0, -1))
    y0 = out.rotation_difference(d) @ Vector((0, 1, 0)); y0 = y0 - d * y0.dot(d)
    y = Ru @ Vector((0, 1, 0)); y = y - d * y.dot(d)
    if y0.length < 1e-6 or y.length < 1e-6:
        return 0.0, d
    y0.normalize(); y.normalize()
    return math.atan2(y0.cross(y).dot(d), y0.dot(y)), d


def _twist_guard(arm, sc, poses, keys, n, loop, lim_deg: float = 100.0):
    """Last pass: an upper arm twisted beyond what a shoulder can do is turned back about its own axis
    (direction unchanged, the elbow stays a hinge)."""
    pb = arm.pose.bones
    _write_keys(arm, sc, poses, keys, n)
    lim = math.radians(lim_deg)
    out = [dict(p) for p in poses]
    changed = False
    for k, i in enumerate(keys):
        sc.frame_set(i + 1)
        Rc = _part_rot(pb, "UpTorso")
        for sfx in ("L", "R"):
            Ru = Rc.transposed() @ _part_rot(pb, f"FK_UpperArm.{sfx}")
            tw, d = _arm_twist(Ru, sfx)
            if abs(tw) <= lim:
                continue
            Qw = Rc @ Quaternion(d, math.copysign(lim, tw) - tw).to_matrix() @ Rc.transposed()
            b = pb[f"FK_UpperArm.{sfx}"]
            M = b.matrix.copy()
            nm = (Qw @ M.to_3x3()).to_4x4(); nm.translation = M.translation
            b.matrix = nm; bpy.context.view_layer.update()
            out[k][f"FK_UpperArm.{sfx}"] = b.matrix_basis.copy()
            b.matrix = M; bpy.context.view_layer.update()
            changed = True
    if changed and loop:
        _close_loop(out, keys)
    _write_keys(arm, sc, out, keys, n)
    return out


# ---------------------------------------------------------------------------------------------------
# Exact collisions with the rig's own meshes (the body the user looks at): arm meshes against torso,
# head and thighs; left leg meshes against right leg meshes. Triangle overlap (BVH), every frame.
ARM_TARGETS = ("UpperTorso", "LowerTorso", "Head", "LeftUpperLeg", "RightUpperLeg")


class _MeshBody:
    def __init__(self, arm):
        self.arm = arm
        self.parts = {}
        for o in arm.children:
            if o.type == "MESH" and o.parent_type == "BONE":
                co = np.array([v.co[:] for v in o.data.vertices], float)
                if len(co):    # touching is allowed (blocky parts touch by design): 6 % smaller to their centre
                    c = co.mean(0); co = c + (co - c) * 0.94
                polys = [list(p.vertices) for p in o.data.polygons]
                self.parts[o.parent_bone] = (o, co, polys)

    def world(self, name):
        o, co, polys = self.parts[name]
        M = np.array(o.matrix_world)
        return co @ M[:3, :3].T + M[:3, 3], polys

    @staticmethod
    def tree(verts, polys):
        from mathutils.bvhtree import BVHTree
        return BVHTree.FromPolygons([Vector(v) for v in verts], polys)

    def merged(self, names, R=None, pivot=None):
        V, P, off = [], [], 0
        for nm in names:
            if nm not in self.parts:
                continue
            v, polys = self.world(nm)
            if R is not None:
                v = (v - pivot) @ R.T + pivot
            V.append(v); P += [[i + off for i in p] for p in polys]; off += len(v)
        return (np.concatenate(V) if V else np.zeros((0, 3))), P


def _pic_cost_world(du0, df0, du1, df1):
    """How different the arm looks to the camera (world x/z picture): direction change in degrees plus
    the change of shortening (towards/away from the camera)."""
    c = 0.0
    for a, b, w in ((du0, du1, 1.0), (df0, df1, 0.7)):
        pa, pb_ = Vector((a.x, a.z)), Vector((b.x, b.z))
        if pa.length > 1e-4 and pb_.length > 1e-4:
            c += w * math.degrees(pa.angle(pb_))
        c += w * 40.0 * abs(pa.length / max(a.length, 1e-9) - pb_.length / max(b.length, 1e-9))
    return c


def _hinge_ik_rot(u0, f0, u1, f1):
    """Rotations (upper, then forearm) taking an arm from (u0, f0) to (u1, f1) while the elbow stays a
    hinge: the upper arm carries the bend plane to its new place, the forearm only turns about the hinge."""
    n0 = u0.cross(f0); n1 = u1.cross(f1)
    if n0.length < 1e-5 * u0.length * f0.length or n1.length < 1e-5 * u1.length * f1.length:
        Qu = u0.rotation_difference(u1)
        return Qu, (Qu @ f0).rotation_difference(f1)
    d0, d1 = u0.normalized(), u1.normalized(); n0.normalize(); n1.normalize()
    F0 = Matrix((d0, n0, d0.cross(n0))).transposed(); F1 = Matrix((d1, n1, d1.cross(n1))).transposed()
    Qu = (F1 @ F0.transposed()).to_quaternion()
    fa = Qu @ f0
    ang = math.atan2(fa.cross(f1).dot(n1), fa.dot(f1))
    return Qu, Quaternion(n1, ang)


def _mesh_repair(arm, sc, poses, keys, n, loop, passes: int = 10):
    """Remove every remaining mesh intersection: arms turned at the shoulder (twist-safe candidates,
    forwards / outwards / backwards), crossing legs opened a little at the hips."""
    from r15body import arm_hits
    MB = _MeshBody(arm)
    if "UpperTorso" not in MB.parts:
        return poses
    pb = arm.pose.bones; karr = np.array(keys)
    cur = [dict(p) for p in poses]
    for _ in range(passes):
        _write_keys(arm, sc, cur, keys, n)
        fixes, leg_fix, hand_fix, ik_fix = {}, {}, {}, {}
        for f in range(sc.frame_start, sc.frame_end + 1):
            sc.frame_set(f)
            k = int(np.argmin(np.abs(karr - (f - 1))))
            body = {nm: MB.tree(*MB.merged([nm])) for nm in ARM_TARGETS if nm in MB.parts}
            Rc = _part_rot(pb, "UpTorso"); Rc_np = np.array(Rc)
            for sfx, S in (("L", "Left"), ("R", "Right")):
                arm_names = [S + "UpperArm", S + "LowerArm", S + "Hand"]
                def hits(R=None, pivot=None):
                    v, p = MB.merged(arm_names, R, pivot)
                    t = MB.tree(v, p)
                    lo_v, lo_p = MB.merged([S + "LowerArm", S + "Hand"], R, pivot)
                    t_lo = MB.tree(lo_v, lo_p)
                    for nm, bt in body.items():
                        tt = t if nm != "UpperTorso" else t_lo      # the shoulder joint itself touches the chest
                        if nm == S + "UpperLeg" or nm.endswith("UpperLeg"):
                            tt = t_lo
                        if tt.overlap(bt):
                            return True
                    return False
                if not hits():
                    continue
                # only the hand inside (forearm clean)? straighten / turn the wrist first
                lo_v, lo_p = MB.merged([S + "LowerArm"])
                t_fore = MB.tree(lo_v, lo_p)
                fore_clean = not any(t_fore.overlap(bt) for nm, bt in body.items())
                if fore_clean:
                    wp = np.array(pb[f"FK_Hand.{sfx}"].head)
                    Rf_w = _part_rot(pb, f"FK_LowerArm.{sfx}"); Rh_w = _part_rot(pb, f"FK_Hand.{sfx}")
                    straight = (Rf_w @ Rh_w.transposed()).to_quaternion()
                    cands = [Quaternion().slerp(straight, t) for t in (0.5, 1.0)]
                    ax_f = Rf_w @ Vector((1, 0, 0)); ax_s = Rf_w @ Vector((0, 1, 0))
                    for ang in (20, 35):
                        for ax in (ax_f, -ax_f, ax_s, -ax_s):
                            cands.append(Quaternion(ax, math.radians(ang)) @ straight)
                    ok = None
                    for q in cands:
                        hv, hp = MB.merged([S + "Hand"], np.array(q.to_matrix()), wp)
                        th = MB.tree(hv, hp)
                        if not any(th.overlap(bt) for bt in body.values()):
                            ok = q; break
                    if ok is not None:
                        if (k, sfx) not in hand_fix or ok.angle > hand_fix[(k, sfx)].angle:
                            hand_fix[(k, sfx)] = ok
                        continue
                pivot = np.array(pb[f"FK_UpperArm.{sfx}"].head)
                Ru = Rc.transposed() @ _part_rot(pb, f"FK_UpperArm.{sfx}")
                wrist = Ru @ Vector((0, 0, -1)) + (Rc.transposed() @ _part_rot(pb, f"FK_LowerArm.{sfx}")) @ Vector((0, 0, -1))
                Rf_ = Rc.transposed() @ _part_rot(pb, f"FK_LowerArm.{sfx}")
                Rh_ = Rc.transposed() @ _part_rot(pb, f"FK_Hand.{sfx}")
                Rlow_ = Rc.transposed() @ _part_rot(pb, "LowTorso")
                if IK_MESH:
                    # first: the hand stays where the camera sees it and only comes forward (two-bone IK)
                    sv = pb[f"FK_UpperArm.{sfx}"].head.copy(); ev = pb[f"FK_LowerArm.{sfx}"].head.copy()
                    wv = pb[f"FK_Hand.{sfx}"].head.copy()
                    Lu, Lf = (ev - sv).length, (wv - ev).length
                    sgn = 1.0 if wrist.y >= -0.05 else -1.0
                    up_v, up_p = MB.merged([S + "UpperArm"]); lo_v, lo_p = MB.merged([S + "LowerArm", S + "Hand"])
                    found = None
                    for kd in (0.12, 0.24, 0.36, 0.5, 0.65, 0.8, 1.0, 1.2):
                        w1 = wv + Vector((0, sgn * kd * Lu, 0))
                        d = w1 - sv; dist = min(d.length, (Lu + Lf) * 0.999); dist = max(dist, abs(Lu - Lf) + 1e-3)
                        dn = d.normalized(); e0 = ev - sv
                        ca = max(-1.0, min(1.0, (Lu * Lu + dist * dist - Lf * Lf) / (2 * Lu * dist)))
                        cc = sv + dn * (Lu * ca); rr = Lu * math.sqrt(max(0.0, 1 - ca * ca))
                        p1 = dn.orthogonal().normalized(); p2 = dn.cross(p1)
                        # of all elbow places that reach the pushed wrist, take the one the camera sees
                        # closest to the real elbow (picture = x/z), so upper arm and forearm keep their look
                        e1 = min((cc + (p1 * math.cos(t) + p2 * math.sin(t)) * rr
                                  for t in np.linspace(0, 2 * math.pi, 48, endpoint=False)),
                                 key=lambda e: (e.x - ev.x) ** 2 + (e.z - ev.z) ** 2 + 0.05 * (e - ev).length_squared)
                        a1 = sv + dn * dist
                        Qu, Qf = _hinge_ik_rot(e0, wv - ev, e1 - sv, a1 - e1)
                        Mu, Mf = np.array(Qu.to_matrix()), np.array(Qf.to_matrix())
                        s_, e_, e1_ = np.array(sv), np.array(ev), np.array(e1)
                        uv = (up_v - s_) @ Mu.T + s_
                        lv = (((lo_v - s_) @ Mu.T + s_) - e1_) @ Mf.T + e1_
                        tu, tl_ = MB.tree(uv, up_p), MB.tree(lv, lo_p)
                        bad = False
                        for nm, bt in body.items():
                            if (nm != "UpperTorso" and not nm.endswith("UpperLeg") and tu.overlap(bt)) or tl_.overlap(bt):
                                bad = True; break
                        if bad:
                            continue
                        RcT = Rc.transposed(); Muq, Mfq = Qu.to_matrix(), Qf.to_matrix()
                        Ru2 = RcT @ (Muq @ _part_rot(pb, f"FK_UpperArm.{sfx}"))
                        Rf2 = RcT @ (Mfq @ Muq @ _part_rot(pb, f"FK_LowerArm.{sfx}"))
                        Rh2 = RcT @ (Mfq @ Muq @ _part_rot(pb, f"FK_Hand.{sfx}"))
                        if arm_hits(S, Ru2, Rf2, Rh2, Rlow_, bodies=("blocky",)):
                            continue
                        # the elbow must stay a hinge about the forearm's own X axis, bending the same way
                        q0 = (Ru.transposed() @ Rf_).to_quaternion(); q1 = (Ru2.transposed() @ Rf2).to_quaternion()
                        if q1.angle > math.radians(8):
                            ax = q1.axis
                            if abs(ax.x) < 0.9:
                                continue
                            if q0.angle > math.radians(8) and (ax.x > 0) != (q0.axis.x > 0):
                                continue
                        found = (Qu, Qf, kd, _pic_cost_world(ev - sv, wv - ev, e1 - sv, a1 - e1)); break
                    if found is not None:
                        # a plain turn of the arm may look closer to the video: compare both
                        rot_cost = None
                        for Q in _ranked_cands(sfx, wrist.y >= -0.05, Rc, Ru, Rf_)[:60]:
                            Qm = _untwisted(Q.to_matrix(), Ru, sfx)
                            if arm_hits(S, Qm @ Ru, Qm @ Rf_, Qm @ Rh_, Rlow_, bodies=("blocky",)):
                                continue
                            Qw = Rc_np @ np.array(Qm) @ Rc_np.T
                            if not hits(Qw, pivot):
                                Mw = Rc @ Qm @ Rc.transposed()
                                rot_cost = _pic_cost_world(ev - sv, wv - ev, Mw @ (ev - sv), Mw @ (wv - ev))
                                break
                        if rot_cost is None or found[3] <= rot_cost:
                            if (k, sfx) not in ik_fix or found[2] > ik_fix[(k, sfx)][2]:
                                ik_fix[(k, sfx)] = found[:3]
                            continue
                for Q in _ranked_cands(sfx, wrist.y >= -0.05, Rc, Ru, Rf_):
                    Qm = _untwisted(Q.to_matrix(), Ru, sfx)
                    if arm_hits(S, Qm @ Ru, Qm @ Rf_, Qm @ Rh_, Rlow_, bodies=("blocky",)):
                        continue
                    Qw = Rc_np @ np.array(Qm) @ Rc_np.T
                    if not hits(Qw, pivot):
                        Qq = Qm.to_quaternion()
                        if (k, sfx) not in fixes or Qq.angle > fixes[(k, sfx)].angle:
                            fixes[(k, sfx)] = Qq
                        break
            # legs against each other
            Ln = ["LeftUpperLeg", "LeftLowerLeg", "LeftFoot"]; Rn = ["RightUpperLeg", "RightLowerLeg", "RightFoot"]
            lv, lp = MB.merged(Ln[1:]); rv, rp = MB.merged(Rn[1:])
            luv, lup = MB.merged(Ln); ruv, rup = MB.merged(Rn)
            if len(lv) and (MB.tree(lv, lp).overlap(MB.tree(ruv, rup)) or MB.tree(luv, lup).overlap(MB.tree(rv, rp))):
                Rp_ = _part_rot(pb, "LowTorso"); fwd = np.array(Rp_ @ Vector((0, 1, 0)))
                hipL = np.array(pb["FK_UpperLeg.L"].head); hipR = np.array(pb["FK_UpperLeg.R"].head)
                for deg in range(2, 26, 2):
                    a = math.radians(deg)
                    RL = np.array(Matrix.Rotation(a, 3, Vector(fwd.tolist())))     # left leg outwards
                    RR = np.array(Matrix.Rotation(-a, 3, Vector(fwd.tolist())))
                    l2 = MB.merged(Ln, RL, hipL); r2 = MB.merged(Rn, RR, hipR)
                    if not MB.tree(*l2).overlap(MB.tree(*r2)):
                        if deg > leg_fix.get(k, 0):
                            leg_fix[k] = deg
                        break
        if not fixes and not leg_fix and not hand_fix and not ik_fix:
            break
        trial = [dict(p) for p in cur]
        done = {}
        spread = ((0, 1.0), (-1, 0.85), (1, 0.85), (-2, 0.6), (2, 0.6), (-3, 0.3), (3, 0.3))
        for (k, sfx), Q in sorted(hand_fix.items(), key=lambda kv: kv[1].angle):
            for dk, w in ((0, 1.0), (-1, 0.7), (1, 0.7), (-2, 0.35), (2, 0.35)):
                kk = k + dk
                if not 0 <= kk < len(trial) or done.get((kk, "h" + sfx), -1) > Q.angle * w:
                    continue
                done[(kk, "h" + sfx)] = Q.angle * w
                sc.frame_set(keys[kk] + 1)
                b = pb[f"FK_Hand.{sfx}"]
                Qw = Quaternion().slerp(Q, w).to_matrix()
                M = b.matrix.copy(); nm = (Qw @ M.to_3x3()).to_4x4(); nm.translation = M.translation
                b.matrix = nm; bpy.context.view_layer.update()
                trial[kk][f"FK_Hand.{sfx}"] = b.matrix_basis.copy()
                b.matrix = M; bpy.context.view_layer.update()
        for (k, sfx), (Qu, Qf, kd) in sorted(ik_fix.items(), key=lambda kv: kv[1][2]):
            for dk, w in ((0, 1.0),):          # IK turns can be large: only on its own key (neighbours solve their own)
                kk = k + dk
                if not 0 <= kk < len(trial) or done.get((kk, "ik" + sfx), -1) > kd * w:
                    continue
                done[(kk, "ik" + sfx)] = kd * w
                sc.frame_set(keys[kk] + 1)
                bu, bl = pb[f"FK_UpperArm.{sfx}"], pb[f"FK_LowerArm.{sfx}"]
                Mu0, Ml0 = bu.matrix_basis.copy(), bl.matrix_basis.copy()
                M = bu.matrix.copy(); nm = (Quaternion().slerp(Qu, w).to_matrix() @ M.to_3x3()).to_4x4()
                nm.translation = M.translation; bu.matrix = nm; bpy.context.view_layer.update()
                M = bl.matrix.copy(); nm = (Quaternion().slerp(Qf, w).to_matrix() @ M.to_3x3()).to_4x4()
                nm.translation = M.translation; bl.matrix = nm; bpy.context.view_layer.update()
                trial[kk][f"FK_UpperArm.{sfx}"] = bu.matrix_basis.copy()
                trial[kk][f"FK_LowerArm.{sfx}"] = bl.matrix_basis.copy()
                bu.matrix_basis = Mu0; bl.matrix_basis = Ml0; bpy.context.view_layer.update()
        for (k, sfx), Q in sorted(fixes.items(), key=lambda kv: kv[1].angle):
            for dk, w in spread:
                kk = k + dk
                if not 0 <= kk < len(trial) or done.get((kk, sfx), -1) > Q.angle * w:
                    continue
                done[(kk, sfx)] = Q.angle * w
                sc.frame_set(keys[kk] + 1)
                b = pb[f"FK_UpperArm.{sfx}"]; Rc = _part_rot(pb, "UpTorso")
                Qw = Rc @ Quaternion().slerp(Q, w).to_matrix() @ Rc.transposed()
                M = b.matrix.copy(); nm = (Qw @ M.to_3x3()).to_4x4(); nm.translation = M.translation
                b.matrix = nm; bpy.context.view_layer.update()
                trial[kk][f"FK_UpperArm.{sfx}"] = b.matrix_basis.copy()
                b.matrix = M; bpy.context.view_layer.update()
        for k, deg in sorted(leg_fix.items(), key=lambda kv: kv[1]):
            for dk, w in spread:
                kk = k + dk
                if not 0 <= kk < len(trial) or done.get((kk, "leg"), -1) > deg * w:
                    continue
                done[(kk, "leg")] = deg * w
                sc.frame_set(keys[kk] + 1)
                fwd = _part_rot(pb, "LowTorso") @ Vector((0, 1, 0))
                for sfx, sg in (("L", 1.0), ("R", -1.0)):
                    b = pb[f"FK_UpperLeg.{sfx}"]
                    Rw = Matrix.Rotation(math.radians(deg * w) * sg, 3, fwd)
                    M = b.matrix.copy(); nm = (Rw @ M.to_3x3()).to_4x4(); nm.translation = M.translation
                    b.matrix = nm; bpy.context.view_layer.update()
                    trial[kk][f"FK_UpperLeg.{sfx}"] = b.matrix_basis.copy()
                    b.matrix = M; bpy.context.view_layer.update()
        if loop:
            _close_loop(trial, keys)
        for it in range(6):
            _write_keys(arm, sc, trial, keys, n)
            fast = _fast_frames(arm, sc)
            if not len(fast):
                break
            kf = sorted({int(np.argmin(np.abs(karr - (f + 1)))) for f in fast} | {int(np.argmin(np.abs(karr - f))) for f in fast})
            trial = _soften_poses(trial, kf, radius=2 + it // 2, width=1 + it // 3)
            if loop:
                _close_loop(trial, keys)
        _write_keys(arm, sc, trial, keys, n)
        if _part_speeds(arm, sc).max() >= 0.97:
            break
        cur = trial
    _write_keys(arm, sc, cur, keys, n)
    return cur


def mesh_check(arm, sc) -> dict:
    """% of frames where body-part meshes of this rig go into each other (arms into torso/head/thighs,
    legs into each other), with a small touch tolerance."""
    MB = _MeshBody(arm)
    if "UpperTorso" not in MB.parts:
        return {}
    pairs = []
    for S in ("Left", "Right"):
        for a in ("LowerArm", "Hand"):
            for b in ARM_TARGETS:
                pairs.append(([S + a], [b]))
        pairs.append(([S + "UpperArm"], ["Head", "LowerTorso"]))
    pairs.append((["LeftLowerLeg", "LeftFoot"], ["RightUpperLeg", "RightLowerLeg", "RightFoot"]))
    pairs.append((["LeftUpperLeg"], ["RightLowerLeg", "RightFoot"]))
    hits, n = {}, 0
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f); n += 1
        for A, Bn in pairs:
            ta = MB.tree(*MB.merged(A))
            for b in Bn:
                if b in MB.parts and ta.overlap(MB.tree(*MB.merged([b]))):
                    k = f"{A[0]}~{b}"; hits[k] = hits.get(k, 0) + 1
                    if os.environ.get("ORNA_DEBUG_MESH"):
                        print("MESH_HIT", f, k)
    bad = round(100 * max(hits.values()) / n, 1) if hits else 0.0
    return {"persen": bad, "detail": {k: round(100 * v / n, 1) for k, v in sorted(hits.items(), key=lambda kv: -kv[1])[:6]}}


def _repair_collisions(arm, sc, poses, raw_poses, keys, n, loop, passes: int = 10):
    """Speed smoothing averages arm rotations and can pull a hand into the body. For each such frame,
    turn the upper arm a little at the shoulder so the point inside the body comes out (forearm and
    hand follow). Small turns keep the motion smooth; the speed limit is checked after every pass."""
    from quality import hand_tips, slice_test, torso_boxes
    boxes, tips = torso_boxes(arm), hand_tips(arm)
    karr = np.array(keys); mw = arm.matrix_world; pb = arm.pose.bones

    def push_world(p):
        best = None
        for bone, box in boxes.items():
            Mb = mw @ pb[bone].matrix
            q = Mb.inverted() @ p
            inside, dx, dz, sl = slice_test(box, q[:])
            if not inside:
                continue
            cx, hx, cz, hz = sl
            fwd = pb[bone].bone.matrix_local.to_3x3().transposed() @ Vector((0, 1, 0))
            rad = Vector((dx, 0, dz))
            dl = Vector((fwd.x, 0, fwd.z)).normalized() + (rad.normalized() * 0.5 if rad.length > 1e-6 else Vector())
            dl.normalize()
            ux, uz, px, pz = dl.x / hx, dl.z / hz, (q.x - cx) / hx, (q.z - cz) / hz
            A = ux * ux + uz * uz; Bq = 2 * (px * ux + pz * uz); C = px * px + pz * pz - 1.0
            t = (-Bq + max(Bq * Bq - 4 * A * C, 0.0) ** 0.5) / (2 * A) if A > 1e-9 else 0.0
            mv = Mb.to_3x3() @ (dl * (t * 1.15 + 0.04))
            if best is None or mv.length < best.length:
                best = mv
        return best

    cur = [dict(p) for p in poses]
    for _ in range(passes):
        _write_keys(arm, sc, cur, keys, n)
        fixes = {}
        wrist_fix = {}
        for f in range(sc.frame_start, sc.frame_end + 1):
            sc.frame_set(f)
            for side, sfx in (("Left", "L"), ("Right", "R")):
                la, hd = pb[f"{side}LowerArm"], pb[f"{side}Hand"]
                E, W = mw @ la.head, mw @ hd.head
                tip = mw @ (hd.matrix @ tips[side])
                pts = [E, E.lerp(W, 0.5), W, W.lerp(tip, 0.5), tip]
                moves = [(i, p, push_world(p)) for i, p in enumerate(pts)]
                moves = [(i, p, m) for i, p, m in moves if m is not None]
                if not moves:
                    continue
                k = int(np.argmin(np.abs(karr - (f - 1))))
                if all(i >= 3 for i, _, _ in moves) and cur[k][f"FK_Hand.{sfx}"].to_quaternion().angle > 0.08:
                    # only the (bent) hand is inside: straighten the wrist first
                    wrist_fix[(k, sfx)] = True
                    continue
                _, p, mv = max(moves, key=lambda pm: pm[2].length)
                S = mw @ pb[f"FK_UpperArm.{sfx}"].head
                R = (p - S).rotation_difference(p + mv - S)      # turn the whole arm at the shoulder
                if k not in fixes or R.angle > fixes[k][1].angle:
                    fixes[k] = (sfx, R, f)
        if not fixes and not wrist_fix:
            break
        def build(scale):
            trial = [dict(p) for p in cur]
            for (k, sfx) in wrist_fix:
                for kk, w in ((k, 0.7), (k - 1, 0.35), (k + 1, 0.35)):
                    if 0 <= kk < len(trial):
                        nm = f"FK_Hand.{sfx}"
                        q = trial[kk][nm].to_quaternion()
                        m = q.slerp(Quaternion(), w * scale).to_matrix().to_4x4(); m.translation = trial[kk][nm].translation
                        trial[kk][nm] = m
            _write_keys(arm, sc, cur, keys, n)
            for k, (sfx, R, f) in fixes.items():
                b = pb[f"FK_UpperArm.{sfx}"]
                for kk, w in ((k, 1.0), (k - 1, 0.5), (k + 1, 0.5)):
                    if not 0 <= kk < len(trial):
                        continue
                    sc.frame_set(keys[kk] + 1)
                    M = b.matrix.copy()
                    Rw = Quaternion().slerp(R, w * scale).to_matrix()
                    nm = (Rw @ M.to_3x3()).to_4x4(); nm.translation = M.translation
                    b.matrix = nm
                    bpy.context.view_layer.update()
                    trial[kk][f"FK_UpperArm.{sfx}"] = b.matrix_basis.copy()
                    b.matrix = M; bpy.context.view_layer.update()
            if loop:
                _close_loop(trial, keys)
            _write_keys(arm, sc, trial, keys, n)
            return trial
        trial = None
        for scale in (1.0, 0.5, 0.25):          # a smaller fix if the full one moves too fast
            t_ = build(scale)
            sp = _part_speeds(arm, sc).max()
            if sp < 0.97:
                trial = t_; break
        if trial is None:
            break
        cur = trial
    _write_keys(arm, sc, cur, keys, n)
    return cur


def _side_hit(arm, boxes, tips, side) -> bool:
    from quality import _inside
    mw = arm.matrix_world; pb = arm.pose.bones
    la, hd = pb[f"{side}LowerArm"], pb[f"{side}Hand"]
    E, W = mw @ la.head, mw @ hd.head
    tip = mw @ (hd.matrix @ tips[side])
    return any(_inside(arm, boxes, q) for q in (E, E.lerp(W, 0.5), W, W.lerp(tip, 0.5), tip))


def _soften_poses(poses, centers, radius: int, width: int, bones=None):
    """Local moving average of bone rotations (quaternions) / translations around the given keys.
    bones: optional {center: set of bone names or None(all)} to smooth only what moves too fast."""
    nk = len(poses); out = [dict(p) for p in poses]
    allb = list(poses[0].keys())
    masks = {b: np.zeros(nk) for b in allb}
    for c in centers:
        lo, hi = max(0, c - radius), min(nk, c + radius + 1)
        w = 1 - np.abs(np.arange(lo, hi) - c) / (radius + 1)
        sel = allb if bones is None or bones.get(c) is None else [b for b in allb if b in bones[c]]
        for b in sel:
            masks[b][lo:hi] = np.maximum(masks[b][lo:hi], w)
    for k in range(nk):
        js = range(max(0, k - width), min(nk, k + width + 1))
        for b in poses[k]:
            if masks[b][k] <= 0:
                continue
            mask = masks[b]
            q0 = poses[k][b].to_quaternion()
            acc = np.zeros(4); loc = Vector((0, 0, 0))
            for j in js:
                q = poses[j][b].to_quaternion()
                if q.dot(q0) < 0:
                    q = -q
                # a neighbour turned > 90 deg away makes the average meaningless (it flipped arms 180 deg)
                if j != k and q0.rotation_difference(q).angle > SOFT_MAX_DIFF:
                    q = q0
                acc += np.array(q[:]); loc += poses[j][b].translation
            qa = Quaternion(acc / (np.linalg.norm(acc) + 1e-12)); loc /= len(js)
            if b in _SOFT_TORSO and SOFT_TORSO_SPLIT:
                # the body itself in a fast spin: averaging rotations spread round the circle gives a
                # nonsense axis and the dancer fell over (108 deg tilt). Split each rotation into the turn
                # about the bone's own axis (unwrapped angle, averaged) and the small remaining tilt.
                def split(qq):
                    tw = math.atan2(qq.y, qq.w) * 2.0
                    tq = Quaternion((math.cos(tw / 2), 0.0, math.sin(tw / 2), 0.0))
                    return tw, qq @ tq.inverted()
                tw0, _sw0 = split(q0)
                tws = []; sacc = np.zeros(4)
                for j in js:
                    qj = poses[j][b].to_quaternion()
                    twj, swj = split(qj)
                    twj = tw0 + ((twj - tw0 + math.pi) % (2 * math.pi) - math.pi)
                    tws.append(twj)
                    if swj.dot(Quaternion()) < 0:
                        swj = -swj
                    sacc += np.array(swj[:])
                swa = Quaternion(sacc / (np.linalg.norm(sacc) + 1e-12)); twa = float(np.mean(tws))
                qa = swa @ Quaternion((math.cos(twa / 2), 0.0, math.sin(twa / 2), 0.0))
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
            # quaternion keys (sign kept continuous): frames between keys always take the shortest turn;
            # euler keys could swing the long way round near gimbal lock (arm "breaks" for a frame)
            pbn = arm.pose.bones[b]
            pbn.rotation_mode = "QUATERNION"
            pbn.matrix_basis = pose[b]
            q = pose[b].to_quaternion()
            if b in prev and prev[b].dot(q) < 0:
                q.negate()
            pbn.rotation_quaternion = q; prev[b] = q.copy()
            pbn.keyframe_insert("rotation_quaternion", frame=fr)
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


ANG_LIMIT = 38.0   # degrees per frame: faster turns look like a snap/twitch (human limbs don't do that)
ANG_PARTS = ["UpperTorso", "Head", "LeftUpperArm", "LeftLowerArm", "LeftHand", "RightUpperArm", "RightLowerArm",
             "RightHand", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot", "RightUpperLeg", "RightLowerLeg", "RightFoot"]


def _fast_frames(arm, sc) -> np.ndarray:
    """Frames that move too fast: > SPEED_LIMIT stud/frame, or a part turning > ANG_LIMIT deg/frame."""
    sp = _part_speeds(arm, sc)
    pb = arm.pose.bones
    names = [n for n in ANG_PARTS if n in pb]
    Q = []
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        Q.append([pb[n].matrix.to_quaternion() for n in names])
    ang = np.zeros(len(Q) - 1)
    for i in range(len(Q) - 1):
        ang[i] = max(math.degrees(a.rotation_difference(b).angle) for a, b in zip(Q[i], Q[i + 1]))
    ang = np.minimum(ang, 360 - ang)
    return np.flatnonzero((sp >= SPEED_LIMIT) | (ang >= ANG_LIMIT))


_CHAIN = {}
for _s, _S in (("L", "Left"), ("R", "Right")):
    for _n in ("UpperArm", "LowerArm", "Hand"):
        _CHAIN[_S + _n] = [f"FK_{x}.{_s}" for x in ("UpperArm", "LowerArm", "Hand")]
    for _n in ("UpperLeg", "LowerLeg", "Foot"):
        _CHAIN[_S + _n] = [f"FK_{x}.{_s}" for x in ("UpperLeg", "LowerLeg", "Foot")]


def _fast_bones(arm, sc) -> dict:
    """frame -> set of FK bones to smooth there (None = all: the body itself moves too fast). Smoothing every
    bone because one leg is fast averaged swinging arms too, which can twist them (seen: 180 deg flips)."""
    sp = _part_speeds(arm, sc)
    pb = arm.pose.bones
    names = [n for n in ANG_PARTS if n in pb]
    Q = []
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        Q.append([pb[n].matrix.to_quaternion() for n in names])
    out = {}
    for i in range(len(Q) - 1):
        hit = set(); near = set(); whole = sp[i] >= SPEED_LIMIT if i < len(sp) else False
        for nm, a, b in zip(names, Q[i], Q[i + 1]):
            d = math.degrees(a.rotation_difference(b).angle); d = min(d, 360 - d)
            if d >= ANG_LIMIT:
                if nm in _CHAIN:
                    hit.update(_CHAIN[nm])
                else:
                    whole = True
            elif d >= SOFT_NEAR * ANG_LIMIT and nm in _CHAIN:
                near.update(_CHAIN[nm])         # almost too fast: smoothed along when something else is
        if whole:
            out[i] = None
        elif hit:
            out[i] = hit | near
    return out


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
    _MOTION_I.clear()
    if "I" in d:
        _MOTION_I["I"] = d["I"]; _MOTION_I["aspect"] = float(d["aspect"]) if "aspect" in d else 0.5625
        _MOTION_I["spin"] = d["spin"].astype(bool) if "spin" in d else None
        _MOTION_I["heel_up"] = d["heel_up"] if "heel_up" in d else None
        _MOTION_I["spin_sup"] = d["spin_sup"].astype(int) if "spin_sup" in d else None
    n = len(W)
    keys = list(range(0, n, step))
    if keys[-1] != n - 1:
        keys.append(n - 1)
    arm, sc = _load_rig(rig, action_name)
    softened = 0
    # Speed limit (Roblox: < 1 stud per frame). Smooth the *solved rig motion* around the fast frames:
    # low-pass on the output always converges (smoothing the input could create new spikes in the IK).
    poses = _solve(arm, W, rootx, depthf, keys, loop)
    STOP = os.environ.get("ORNA_DEBUG_STAGE", "")
    if STOP == "solve":
        _write_keys(arm, sc, poses, keys, n); return arm, sc, 0
    if not EURO_LATE:
        poses = _euro_guarded(arm, sc, poses, keys, n)   # tracking jitter out first; every guard below sees it
        if loop:
            _close_loop(poses, keys)
    if EXAGGERATE > 0:
        poses = _exaggerate(poses, keys, EXAGGERATE)   # before the collision / speed fixes, so they see it
        if loop:
            _close_loop(poses, keys)
    if STOP == "euro":
        _write_keys(arm, sc, poses, keys, n); return arm, sc, 0
    raw_poses = [dict(p) for p in poses]          # collision-checked solve, before speed smoothing
    karr = np.array(keys)
    MAX_IT = 24
    for it in range(MAX_IT + 1):
        _write_keys(arm, sc, poses, keys, n)
        fb = _fast_bones(arm, sc)
        if not fb or it == MAX_IT:
            break
        softened += 1
        kb = {}
        for f, bs in fb.items():
            for kk in {int(np.argmin(np.abs(karr - (f + 1)))), int(np.argmin(np.abs(karr - f)))}:
                if kk in kb and kb[kk] is None:
                    continue
                kb[kk] = None if bs is None else (kb.get(kk) or set()) | bs
        # small windows first on the whole body (as before); once the windows grow, only the chains that
        # are too fast (big windows over swinging arms twisted them)
        bones_arg = None if it < SOFT_ALL_ITERS else kb
        spn_s = _MOTION_I.get("spin")
        if spn_s is not None and SOFT_SPIN_LIMBS:
            # inside a turn never smooth the body's own rotation (it made fast spins lag the video and
            # the whole dancer faced the wrong way): only the limbs that move too fast
            limbs = set().union(*_CHAIN.values())
            bones_arg = {}
            for kk, v in kb.items():
                in_sp = bool(spn_s[min(keys[kk], len(spn_s) - 1)])
                if in_sp:
                    bones_arg[kk] = (v if v is not None else limbs) & limbs if v is not None else limbs
                else:
                    bones_arg[kk] = None if it < SOFT_ALL_ITERS else v
        poses = _soften_poses(poses, sorted(kb), radius=2 + it // 3, width=1 + it // 4, bones=bones_arg)
        if loop:
            _close_loop(poses, keys)
    if EURO_LATE:
        poses = _euro_smooth(poses, keys)
        if loop:
            _close_loop(poses, keys)
    if STOP == "soften":
        _write_keys(arm, sc, poses, keys, n); return arm, sc, softened
    poses = _repair_universal(arm, sc, poses, keys, n, loop)
    poses = _twist_guard(arm, sc, poses, keys, n, loop)
    poses = _repair_universal(arm, sc, poses, keys, n, loop, passes=4)
    if os.environ.get("ORNA_DEBUG_NOMESH"):
        return arm, sc, softened
    poses = _mesh_repair(arm, sc, poses, keys, n, loop)
    # the mesh fix may turn an arm past what a shoulder can do (seen: 180 deg flips when bent knees bring
    # the thighs forward) -> guard the twist again, then one short mesh pass, then a final guard
    poses = _twist_guard(arm, sc, poses, keys, n, loop)
    poses = _mesh_repair(arm, sc, poses, keys, n, loop, passes=3)
    poses = _twist_guard(arm, sc, poses, keys, n, loop)
    poses = _foot_lock(arm, sc, poses, keys, n, loop)
    poses = _speed_final(arm, sc, poses, keys, n, loop)
    poses = _liven(arm, sc, poses, keys, n, loop)
    return arm, sc, softened


FOOT_LOCK = os.environ.get("ORNA_FOOT_LOCK", "1") == "1"


def _picture_ankles(world, keys, ank):
    """Move each ankle sideways (picture x) onto where the video shows that foot, relative to the hips and
    scaled by leg length. Only where both feet are clearly visible and not at the frame edge. Depth and
    height stay as solved (the floor contacts handle height)."""
    I = _MOTION_I.get("I")
    if I is None:
        return False
    asp = _MOTION_I.get("aspect", 0.5625)
    nk = len(keys)
    idx = [min(i, len(I) - 1) for i in keys]
    J = I[idx].copy(); J[:, :, 1] = J[:, :, 1] / asp
    vis = (J[:, 27, 3] > 0.6) & (J[:, 28, 3] > 0.6) & (I[idx, 27, 1] < 0.95) & (I[idx, 28, 1] < 0.95)
    spin = _MOTION_I.get("spin")
    if spin is not None and len(spin) == len(I):
        # during a turn the feet are re-animated (pivot + step): the blurred picture feet don't apply
        sp = np.array([bool(spin[i]) for i in idx])
        if nk >= 3:
            sp = np.convolve(np.pad(sp.astype(float), 3, mode="edge"), np.ones(7), mode="valid") > 0
        vis &= ~sp
    if vis.sum() < max(6, 0.2 * nk):
        return False
    hipv = (J[:, 23, :2] + J[:, 24, :2]) / 2
    legv = np.concatenate([np.linalg.norm(J[vis, 23, :2] - J[vis, 27, :2], axis=1),
                           np.linalg.norm(J[vis, 24, :2] - J[vis, 28, :2], axis=1)])
    Lv = float(np.percentile(legv, 90))
    if Lv < 1e-4:
        return False
    rx = {}; vx = {}
    for s, j in (("L", 27), ("R", 28)):
        Hc = [(world["L"][q][0] + world["R"][q][0]) / 2 for q in range(nk)]
        rx[s] = np.array([ank[s][q].x - Hc[q].x for q in range(nk)])
        vx[s] = (J[:, j, 0] - hipv[:, 0])
    Lr = float(np.median([(world[s][q][1] - world[s][q][0]).length + (world[s][q][2] - world[s][q][1]).length
                          for s in ("L", "R") for q in range(nk)]))
    allr = np.concatenate([rx["L"][vis], rx["R"][vis]]); allv = np.concatenate([vx["L"][vis], vx["R"][vis]])
    c = np.corrcoef(allr, allv)[0, 1] if allr.std() > 1e-6 and allv.std() > 1e-6 else 0.0
    if not np.isfinite(c) or abs(c) < 0.3:
        return False                       # the picture and the solve disagree too much to trust either
    sx = 1.0 if c > 0 else -1.0
    sc = Lr / Lv
    for s in ("L", "R"):
        want = sx * vx[s] * sc
        d = np.where(vis, want - rx[s], 0.0)
        # smooth the correction a little (tracking jitter) and keep it bounded
        if nk >= 5:
            d = np.convolve(np.pad(d, 2, mode="edge"), np.ones(5) / 5, mode="valid")
        d = np.clip(d * FOOT_PIC, -FOOT_PIC_MAX * Lr, FOOT_PIC_MAX * Lr)
        for q in range(nk):
            if vis[q] or abs(d[q]) > 1e-4:
                ank[s][q] = Vector((ank[s][q].x + d[q], ank[s][q].y, ank[s][q].z))
    return True


def _turn_steps(world, keys, contact, ank):
    """Where the body turns (hip line yaw keeps changing) while the video has a foot on the floor, split
    the turn into ~TURN_STEP degree chunks; in each chunk one foot is the planted pivot and the other
    takes a lifted step, alternating. Returns per-foot arrays: 1 = stance, 0 = step, -1 = untouched."""
    nk = len(keys)
    if nk < 8:
        return {"L": None, "R": None}
    hv = np.array([(world["R"][q][0] - world["L"][q][0]).to_2d()[:] for q in range(nk)])
    yaw = np.degrees(np.unwrap(np.arctan2(hv[:, 1], hv[:, 0])))
    dk = np.diff(np.array(keys, float)); dk[dk == 0] = 1
    rate = np.zeros(nk); rate[1:] = np.diff(yaw) / dk
    rate = np.convolve(np.pad(rate, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    turning = np.abs(rate) > TURN_RATE
    out = {"L": -np.ones(nk, int), "R": -np.ones(nk, int)}
    q = 0
    any_ = False
    while q < nk:
        if not turning[q]:
            q += 1; continue
        e = q
        while e + 1 < nk and turning[e + 1] and np.sign(rate[e + 1]) == np.sign(rate[q]):
            e += 1
        total = abs(yaw[e] - yaw[q])
        if e - q + 1 >= 4 and total >= TURN_MIN:
            nch = max(1, int(round(total / TURN_STEP)))
            bounds = [q + int(round(c * (e - q + 1) / nch)) for c in range(nch + 1)]
            # first stepping foot: the one that travels more over the first chunk
            c0, c1 = bounds[0], max(bounds[1] - 1, bounds[0])
            tl = (ank["L"][c1] - ank["L"][c0]).length; tr = (ank["R"][c1] - ank["R"][c0]).length
            first = "L" if tl >= tr else "R"
            for c in range(nch):
                a_, b_ = bounds[c], bounds[c + 1]
                if b_ <= a_:
                    continue
                fr_ = [keys[r] for r in range(a_, b_)]
                down = np.array([contact[min(i, len(contact) - 1)] for i in fr_])
                if not down.any():
                    continue                       # airborne: leave it to the video
                spm = _MOTION_I.get("spin")
                if spm is not None and np.mean([spm[min(i, len(spm) - 1)] for i in fr_]) > 0.5:
                    continue                       # spin rebuilt in clean.py with its own steps
                Iv = _MOTION_I.get("I")
                if Iv is not None:
                    ii = [min(i, len(Iv) - 1) for i in fr_]
                    seen = (Iv[ii, 27, 3] > 0.6) & (Iv[ii, 28, 3] > 0.6) & (Iv[ii, 27, 1] < 0.95) & (Iv[ii, 28, 1] < 0.95)
                    if TURN_SEEN_SKIP and seen.mean() > 0.6:
                        continue                   # the video shows the feet: follow its footwork instead
                stepper = first if c % 2 == 0 else ("R" if first == "L" else "L")
                pivot = "R" if stepper == "L" else "L"
                out[stepper][a_:b_] = 0; out[pivot][a_:b_] = 1
                # the stepper lands at the end of its chunk: last key planted
                out[stepper][b_ - 1] = 1
                any_ = True
        q = e + 1
    if os.environ.get("ORNA_DEBUG_TURN"):
        print("TURN yaw", [round(float(x)) for x in yaw[::2]], file=sys.stderr)
        print("TURN rate", [round(float(x), 1) for x in rate[::2]], file=sys.stderr)
        print("TURN L", "".join("x" if v < 0 else str(v) for v in out["L"]), file=sys.stderr)
        print("TURN R", "".join("x" if v < 0 else str(v) for v in out["R"]), file=sys.stderr)
    return out if any_ else {"L": None, "R": None}


def _foot_lock(arm, sc, poses, keys, n, loop):
    """Final footplant cleanup (Kovar et al., 'Footskate Cleanup for Motion Capture Editing'): every
    stretch where the video shows a foot on the floor keeps that ankle at ONE spot (the mean of the
    stretch), the leg re-solved by two-bone IK with the same knee direction; ends ease in/out. Runs after
    all smoothing/repairs, which used to move planted feet again."""
    contact = _MOTION_I.get("contact")
    if contact is None or not FOOT_LOCK:
        return poses
    pb = arm.pose.bones
    _write_keys(arm, sc, poses, keys, n)
    nk = len(keys)
    world = {s: [] for s in ("L", "R")}
    for k, i in enumerate(keys):
        sc.frame_set(i + 1)
        for s in ("L", "R"):
            world[s].append((pb[f"FK_UpperLeg.{s}"].head.copy(), pb[f"FK_LowerLeg.{s}"].head.copy(),
                             pb[f"FK_Foot.{s}"].head.copy()))
    out = [dict(p) for p in poses]
    targets = {s: [None] * nk for s in ("L", "R")}
    # where the ankles should be: the solved pose, moved sideways onto the video's foot position in the
    # picture (the leg angles alone left each foot 8-12 % of a leg off -> steps not where the dancer stepped)
    ank = {s: [world[s][q][2].copy() for q in range(nk)] for s in ("L", "R")}
    picfix = _picture_ankles(world, keys, ank) if FOOT_PIC > 0 else False
    moving = {s: np.zeros(nk, bool) for s in ("L", "R")}
    steplen = {s: 0.0 for s in ("L", "R")}
    sched = _turn_steps(world, keys, contact, ank) if TURN_STEP > 0 else {"L": None, "R": None}
    for s, j in (("L", 0), ("R", 1)):
        on = [bool(contact[min(i, len(contact) - 1), j]) for i in keys]
        # a 1-2 key gap inside a stance is a detection blink, not a step
        for q in range(1, nk - 1):
            if not on[q]:
                a = q
                while a < nk and not on[a]:
                    a += 1
                if q > 0 and on[q - 1] and a < nk and a - q <= 2:
                    for r in range(q, a):
                        on[r] = True
        # a 'standing' foot that travels along the floor (turns/spins: the video still sees it on the
        # floor) is really a quick step: gliding it looked like ice skating. Mark those keys as steps;
        # they get a small lift below and the stance is split around them.
        if STEP_LIFT > 0:
            xy = np.array([(ank[s][q].x, ank[s][q].y) for q in range(nk)])
            legl = (world[s][0][1] - world[s][0][0]).length + (world[s][0][2] - world[s][0][1]).length
            sp = np.zeros(nk)
            if nk > 2:
                sp[1:-1] = np.linalg.norm(xy[2:] - xy[:-2], axis=1) / 2
                sp[0], sp[-1] = sp[1], sp[-2]
            sp = np.convolve(np.pad(sp, 1, mode="edge"), np.ones(3) / 3, mode="valid")
            mov = sp > STEP_SPEED * legl * (keys[1] - keys[0] if nk > 1 else 1)
            # keep only runs of >= 2 keys (single-key blips are tracking noise)
            q = 0
            while q < nk:
                if mov[q]:
                    e = q
                    while e + 1 < nk and mov[e + 1]:
                        e += 1
                    if e - q + 1 < 2:
                        mov[q:e + 1] = False
                    q = e + 1
                else:
                    q += 1
            stl = _MOTION_I.get("still")
            if stl is not None:
                # the picture shows this foot standing still: it is planted, never a gliding 'step'
                mov &= ~np.array([bool(stl[min(i, len(stl) - 1), j]) for i in keys])
            spn = _MOTION_I.get("spin")
            if spn is not None:
                # in a turn the foot on the floor is the pivot: pinned while the body turns over it
                # (the rig's hip width differs a little from the dancer's, so the solved ankle orbits)
                mov &= ~np.array([bool(spn[min(i, len(spn) - 1)]) and bool(contact[min(i, len(contact) - 1), j])
                                  for i in keys])
            moving[s] = mov & np.array(on)
            on = [o and not m for o, m in zip(on, moving[s])]
            steplen[s] = legl
        if sched[s] is not None:
            # body turning: alternate pivot foot (planted) and stepping foot (lifted), like a dancer turns
            for q in range(nk):
                if sched[s][q] == 1:
                    on[q] = True; moving[s][q] = False
                elif sched[s][q] == 0:
                    on[q] = False; moving[s][q] = True
            if not steplen[s]:
                steplen[s] = (world[s][0][1] - world[s][0][0]).length + (world[s][0][2] - world[s][0][1]).length
        _DBG_ON[s] = list(on)
        _DBG_ON["sched" + s] = None if sched[s] is None else list(sched[s])
        segs = []
        k = 0
        while k < nk:
            if not on[k]:
                k += 1; continue
            e = k
            while e + 1 < nk and on[e + 1]:
                e += 1
            if e - k + 1 >= 3:
                segs.append((k, e))
            k = e + 1
        EASE = 2
        for k, e in segs:
            xs = [ank[s][q] for q in range(k, e + 1)]
            mx = sum(v.x for v in xs) / len(xs); my = sum(v.y for v in xs) / len(xs)
            # the whole stance stands still; the blend in/out happens while the foot is in the air
            for q in range(max(0, k - EASE), min(nk, e + EASE + 1)):
                if k <= q <= e:
                    u = 1.0
                else:
                    if targets[s][q] is not None:
                        continue
                    dq = (k - q) if q < k else (q - e)
                    u = 1.0 - dq / (EASE + 1); u = u * u * (3 - 2 * u)
                a = ank[s][q]
                targets[s][q] = Vector((a.x + (mx - a.x) * u, a.y + (my - a.y) * u, a.z))
    # lift the stepping feet: a small arc over each run of 'moving' keys (lower when both feet step
    # at the same moment, so a spin reads as quick little steps, not a jump)
    for s in ("L", "R"):
        mv = moving[s]; q = 0
        while q < nk:
            if not mv[q]:
                q += 1; continue
            e = q
            while e + 1 < nk and mv[e + 1]:
                e += 1
            both = float(np.mean(moving["L" if s == "R" else "R"][q:e + 1]))
            h = STEP_LIFT * steplen[s] * (1.0 - 0.4 * both)
            if sched[s] is not None and (sched[s][q:e + 1] == 0).any():
                h = max(h, TURN_LIFT * steplen[s])          # turn steps: a clear, visible step
            m_ = e - q + 1
            for r in range(q, e + 1):
                u = (r - q + 1) / (m_ + 1)
                a = ank[s][r]
                base_t = targets[s][r] if targets[s][r] is not None else a
                targets[s][r] = Vector((base_t.x, base_t.y, a.z + h * math.sin(math.pi * u)))
            q = e + 1
    if picfix:
        for s in ("L", "R"):
            for q in range(nk):
                if targets[s][q] is None and (ank[s][q] - world[s][q][2]).length > 1e-3:
                    targets[s][q] = ank[s][q]
    # a foot that travels while it is off the floor must clear it (an arc), not skim along it: a low
    # swinging foot reads as gliding. Height grows with the distance travelled.
    if STEP_ARC > 0:
        for s, j in (("L", 0), ("R", 1)):
            onv = np.array([bool(contact[min(i, len(contact) - 1), j]) for i in keys])
            if onv.sum() < 3:
                continue
            zf = float(np.median([ank[s][q].z for q in range(nk) if onv[q]]))
            legl = (world[s][0][1] - world[s][0][0]).length + (world[s][0][2] - world[s][0][1]).length
            q = 0
            while q < nk:
                if onv[q]:
                    q += 1; continue
                e = q
                while e + 1 < nk and not onv[e + 1]:
                    e += 1
                q0, e0 = q, e
                # a quick step still needs a few keys to read as a step (a 1-2 key arc snapped the knee):
                # borrow the neighbouring standing keys
                while e - q + 1 < STEP_MIN_KEYS and (q > 0 or e < nk - 1):
                    if q > 0: q -= 1
                    if e - q + 1 < STEP_MIN_KEYS and e < nk - 1: e += 1
                a0 = targets[s][max(q - 1, 0)] or ank[s][max(q - 1, 0)]
                a1 = targets[s][min(e + 1, nk - 1)] or ank[s][min(e + 1, nk - 1)]
                trav = Vector((a1.x - a0.x, a1.y - a0.y, 0)).length
                spn_a = _MOTION_I.get("spin")
                if spn_a is not None:
                    insp = np.mean([bool(spn_a[min(keys[r], len(spn_a) - 1)]) for r in range(q0, e0 + 1)])
                    if insp > 0.3:
                        # the free foot of a turn: the turn already paddles it (small taps) - no big arc
                        q = max(e, e0) + 1
                        continue
                h = min(STEP_ARC * trav, 0.22 * legl)
                if trav > 0.04 * legl and h > 0.02 * legl:
                    m_ = e - q + 1
                    for r in range(q, e + 1):
                        u = (r - q + 1) / (m_ + 1)
                        base_t = targets[s][r] if targets[s][r] is not None else ank[s][r]
                        if e0 - q0 + 1 < STEP_MIN_KEYS:
                            # short step: the foot travels evenly from where it stood to where it lands,
                            # lifted in an arc above the line between the two footholds
                            us = u * u * (3 - 2 * u)
                            bx = a0.x + (a1.x - a0.x) * us; by = a0.y + (a1.y - a0.y) * us
                            bz = a0.z + (a1.z - a0.z) * us
                            z = max(bz + h * math.sin(math.pi * u), base_t.z if q0 <= r <= e0 else bz)
                        else:
                            want = zf + h * math.sin(math.pi * u)
                            if base_t.z >= want:
                                continue              # already clears the floor: leave the leg alone
                            bx, by, z = base_t.x, base_t.y, want
                        targets[s][r] = Vector((bx, by, z))
                q = max(e, e0) + 1
    hipw = (world["R"][0][0] - world["L"][0][0]).length
    if os.environ.get("ORNA_DEBUG_LOCK"):
        np.savez(os.environ["ORNA_DEBUG_LOCK"], keys=np.array(keys), contact=np.array(contact),
                 ankL=np.array([tuple(world["L"][q][2]) for q in range(nk)]), ankR=np.array([tuple(world["R"][q][2]) for q in range(nk)]),
                 tL=np.array([tuple(t) if t is not None else (np.nan,) * 3 for t in targets["L"]]),
                 tR=np.array([tuple(t) if t is not None else (np.nan,) * 3 for t in targets["R"]]),
                 movL=moving["L"], movR=moving["R"], hipw=hipw, onL=np.array(_DBG_ON.get("L")), onR=np.array(_DBG_ON.get("R")),
                 schedR=np.array(_DBG_ON.get("schedR") if _DBG_ON.get("schedR") is not None else []))
    MB = _MeshBody(arm)
    LL = [x for x in ("LeftUpperLeg", "LeftLowerLeg", "LeftFoot") if x in MB.parts]
    RL = [x for x in ("RightUpperLeg", "RightLowerLeg", "RightFoot") if x in MB.parts]

    def legs_cross():
        if not LL or not RL:
            return False
        vl, pl = MB.merged(LL); vr, pr = MB.merged(RL)
        return bool(MB.tree(vl, pl).overlap(MB.tree(vr, pr)))

    for k, i in enumerate(keys):
        todo = [s for s in ("L", "R") if targets[s][k] is not None]
        if not todo:
            continue
        # never pull the two ankles closer than the planner allows (legs would pass through each other)
        TL = targets["L"][k] or world["L"][k][2]; TR = targets["R"][k] or world["R"][k][2]
        pulls = any(((targets[s][k] - world[s][k][2]).to_2d()).length > 1e-4 for s in todo)
        # (only when both feet are down: a raised foot passes over the standing one)
        both_down = abs(TL.z - TR.z) < 0.25 * hipw
        if pulls and both_down and Vector((TR.x - TL.x, TR.y - TL.y, 0)).length < 0.55 * hipw:
            # feet close together: still hold the firm foothold (pivot in a turn / still in the picture)
            # where it stands, and leave the other foot alone
            spn_ = _MOTION_I.get("spin"); stl_ = _MOTION_I.get("still")
            def firm_(ss):
                j = 0 if ss == "L" else 1
                ii = min(i, len(contact) - 1)
                f_ = bool(contact[ii, j]) and ((spn_ is not None and bool(spn_[min(i, len(spn_) - 1)]))
                                              or (stl_ is not None and bool(stl_[min(i, len(stl_) - 1), j])))
                return f_
            firm_s = [ss for ss in todo if firm_(ss)]
            if len(firm_s) != 1:
                continue
            todo = firm_s
        sc.frame_set(i + 1)
        crossed_before = legs_cross()
        for s in todo:
            H, K0, A0 = world[s][k]
            T = targets[s][k]
            l1, l2 = (K0 - H).length, (A0 - K0).length
            corr = T - A0
            if corr.length < 1e-3:
                continue
            cap = (LOCK_CAP + (FOOT_PIC_MAX if picfix else 0.0)) * (l1 + l2)   # skating + picture fix
            if corr.length > cap:
                T = A0 + corr * (cap / corr.length)
            d = T - H; dist = min(d.length, (l1 + l2) * 0.999); dist = max(dist, abs(l1 - l2) + 1e-3)
            dn = d.normalized()
            pole = (K0 - H) - dn * (K0 - H).dot(dn)
            if pole.length < 0.12 * l1:
                # almost straight leg: knee direction is unreliable -> turn the whole leg rigidly
                fb = pb[f"FK_Foot.{s}"]; Mf = fb.matrix.copy()
                ub = pb[f"FK_UpperLeg.{s}"]; Mu = ub.matrix.copy()
                Rr = (A0 - H).rotation_difference(T - H).to_matrix()
                nm = (Rr @ Mu.to_3x3()).to_4x4(); nm.translation = Mu.translation
                ub.matrix = nm; bpy.context.view_layer.update()
                nf = Mf.to_3x3().to_4x4(); nf.translation = fb.matrix.translation
                fb.matrix = nf; bpy.context.view_layer.update()
                for b in (f"FK_UpperLeg.{s}", f"FK_LowerLeg.{s}", f"FK_Foot.{s}"):
                    out[k][b] = pb[b].matrix_basis.copy()
                continue
            pole.normalize()
            ca = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist)
            sa = max(0.0, 1 - ca * ca) ** 0.5
            K = H + dn * (l1 * ca) + pole * (l1 * sa)
            A = H + dn * dist
            fb = pb[f"FK_Foot.{s}"]; Mf = fb.matrix.copy()
            ub = pb[f"FK_UpperLeg.{s}"]; Mu = ub.matrix.copy()
            Ru = (K0 - H).rotation_difference(K - H).to_matrix()
            nm = (Ru @ Mu.to_3x3()).to_4x4(); nm.translation = Mu.translation
            ub.matrix = nm; bpy.context.view_layer.update()
            lb = pb[f"FK_LowerLeg.{s}"]; Ml = lb.matrix.copy()
            cur = fb.head - lb.head
            Rl = cur.rotation_difference(A - K).to_matrix()
            nm = (Rl @ Ml.to_3x3()).to_4x4(); nm.translation = Ml.translation
            lb.matrix = nm; bpy.context.view_layer.update()
            nf = Mf.to_3x3().to_4x4(); nf.translation = fb.matrix.translation   # foot keeps its world turn
            fb.matrix = nf; bpy.context.view_layer.update()
            for b in (f"FK_UpperLeg.{s}", f"FK_LowerLeg.{s}", f"FK_Foot.{s}"):
                out[k][b] = pb[b].matrix_basis.copy()
        # the lock must not make the legs pass through each other: keep the unlocked pose then
        if not crossed_before and legs_cross():
            _DBG_ON.setdefault("revert", []).append(int(i))
            def restore(ss):
                for b in (f"FK_UpperLeg.{ss}", f"FK_LowerLeg.{ss}", f"FK_Foot.{ss}"):
                    out[k][b] = poses[k][b]
                    arm.pose.bones[b].matrix_basis = poses[k][b]
                bpy.context.view_layer.update()
            # try giving up only one lock first: keep the firmer foothold (still in the picture / pivot)
            stl = _MOTION_I.get("still")
            def firm(ss):
                j = 0 if ss == "L" else 1
                v = 2.0 * bool(contact[min(i, len(contact) - 1), j])
                if stl is not None:
                    v += bool(stl[min(i, len(stl) - 1), j])
                return v
            order = sorted([ss for ss in todo], key=firm)
            fixed_one = False
            if len(order) == 2:
                saved = {b: out[k][b].copy() for ss in ("L", "R") for b in (f"FK_UpperLeg.{ss}", f"FK_LowerLeg.{ss}", f"FK_Foot.{ss}")}
                restore(order[0])
                if not legs_cross():
                    fixed_one = True
                else:
                    for b, q in saved.items():
                        out[k][b] = q; arm.pose.bones[b].matrix_basis = q
                    bpy.context.view_layer.update()
            if not fixed_one:
                spn2 = _MOTION_I.get("spin")
                in_turn = spn2 is not None and bool(spn2[min(i, len(spn2) - 1)])
                firm_keep = [ss for ss in order if firm(ss) >= 2] if in_turn else []
                if firm_keep:
                    # the firm foothold (planted / pivot) keeps its lock: any other locked leg goes back, and
                    # the free leg swings out a little (hip) until the legs no longer pass through each other
                    for ss in order:
                        if ss not in firm_keep:
                            restore(ss)
                    if legs_cross() and len(firm_keep) == 1:
                        fs = "R" if firm_keep[0] == "L" else "L"
                        ub = pb[f"FK_UpperLeg.{fs}"]
                        Hh = ub.head.copy()
                        sgn = 1.0 if fs == "L" else -1.0
                        # outward = away from the firm hip, in the horizontal plane
                        other = pb[f"FK_UpperLeg.{firm_keep[0]}"].head
                        outv = (Hh - other); outv.z = 0
                        if outv.length > 1e-6:
                            outv.normalize()
                            down = Vector((0, 0, -1))
                            axis = down.cross(outv).normalized()
                            for _ in range(6):
                                M = ub.matrix.copy()
                                R6 = Matrix.Rotation(math.radians(-5), 4, axis)
                                nm = Matrix.Translation(Hh) @ R6 @ Matrix.Translation(-Hh) @ M
                                ub.matrix = nm; bpy.context.view_layer.update()
                                if not legs_cross():
                                    break
                            for b in (f"FK_UpperLeg.{fs}",):
                                out[k][b] = pb[b].matrix_basis.copy()
                else:
                    for s in ("L", "R"):
                        for b in (f"FK_UpperLeg.{s}", f"FK_LowerLeg.{s}", f"FK_Foot.{s}"):
                            out[k][b] = poses[k][b]
    if os.environ.get("ORNA_DEBUG_LOCK"):
        print("LOCK_REVERT", _DBG_ON.get("revert", []), flush=True)
    if loop:
        _close_loop(out, keys)
    _write_keys(arm, sc, out, keys, n)
    return out


EURO_MIN = float(os.environ.get("ORNA_EURO_MIN", "1.5"))     # Hz: cutoff when the joint is still
EURO_LATE = os.environ.get("ORNA_EURO_LATE", "0") == "1"
EURO_BETA = float(os.environ.get("ORNA_EURO_BETA", "1.2"))   # how fast the cutoff opens with speed
PALM_ROLL = float(os.environ.get("ORNA_PALM_ROLL", "0.8"))   # share of the dancer's palm turning (0 = off)
PALM_MAX = float(os.environ.get("ORNA_PALM_MAX", "70"))
WRIST_SPRING = float(os.environ.get("ORNA_WRIST_SPRING", "1.8"))   # Hz; 0 = old euro smoothing on hands
WRIST_DAMP = float(os.environ.get("ORNA_WRIST_DAMP", "0.7"))      # <1: a small overshoot (follow-through)
WRIST_MAX = float(os.environ.get("ORNA_WRIST_MAX", "25"))          # deg the spring may lag the video hand
WRIST_GAIN = float(os.environ.get("ORNA_WRIST_GAIN", "0.9"))       # share of the dancer's wrist bend
WRIST_BEND_MAX = float(os.environ.get("ORNA_WRIST_BEND_MAX", "55"))
PALM_TWIST = float(os.environ.get("ORNA_PALM_TWIST", "0"))    # max palm roll from the video, deg (0 = off)
PALM_GAIN = float(os.environ.get("ORNA_PALM_GAIN", "0.8"))
EURO_TORSO_MIN = float(os.environ.get("ORNA_EURO_TORSO_MIN", "0"))
EURO_TORSO_BETA = float(os.environ.get("ORNA_EURO_TORSO_BETA", "1.2"))
ARM_FILTER = os.environ.get("ORNA_ARM_FILTER", "euro")      # euro | sg
SG_WIN = int(os.environ.get("ORNA_SG_WIN", "9"))
EURO_BONES = ["UpTorso", "HEAD"] + [f"FK_{x}.{s}" for s in ("L", "R") for x in ("UpperArm", "LowerArm", "Hand")]


def _euro_pass(q, dt, mincut, beta):
    """One Euro filter (Casiez et al.) over unit quaternions (rows), sign-continuous; returns filtered."""
    def alpha(fc):
        tau = 1.0 / (2 * math.pi * fc); return 1.0 / (1.0 + tau / dt)
    out = q.copy(); dx_prev = np.zeros(4)
    for i in range(1, len(q)):
        dx = (q[i] - out[i - 1]) / dt
        a_d = alpha(1.0)
        dx_s = dx_prev + a_d * (dx - dx_prev); dx_prev = dx_s
        fc = mincut + beta * np.linalg.norm(dx_s)
        a = alpha(fc)
        out[i] = out[i - 1] + a * (q[i] - out[i - 1])
        out[i] /= np.linalg.norm(out[i]) + 1e-12
    return out


def _euro_smooth(poses, keys):
    """Speed-adaptive smoothing of arm / head / chest rotations, run forward and backward (no lag):
    removes the jitter of video tracking while fast moves keep their snap. UGC dances: arm jerk ~1.2,
    ours was 1.6-2.3."""
    if (EURO_MIN <= 0 and WRIST_SPRING <= 0) or len(poses) < 5:
        return poses
    dt = (keys[1] - keys[0]) / FPS
    out = [dict(p) for p in poses]
    for b in EURO_BONES:
        if b not in poses[0]:
            continue
        if EURO_MIN <= 0 and not (WRIST_SPRING > 0 and b.startswith("FK_Hand")):
            continue
        mc, bt = EURO_MIN, EURO_BETA
        if WRIST_SPRING > 0 and b.startswith("FK_Hand"):
            _wrist_spring(out, b, keys)
            continue
        if b in ("UpTorso", "HEAD"):
            # chest and head jitter far less than hands; the arm filter halved their isolations (stiff)
            mc, bt = EURO_TORSO_MIN, EURO_TORSO_BETA
            if mc <= 0:
                continue
        Q = []
        for p in poses:
            qq = p[b].to_quaternion(); v = np.array(qq[:])
            if Q and np.dot(v, Q[-1]) < 0:
                v = -v
            Q.append(v)
        Q = np.array(Q)
        if ARM_FILTER == "sg" and len(Q) > SG_WIN:
            # Savitzky-Golay (local quadratic fit): removes jitter but keeps the peaks of fast accents,
            # which the averaged forward/backward One Euro flattened (~25 % slower arms than the video)
            from scipy.signal import savgol_filter
            mode = "wrap" if (len(Q) > 2 * SG_WIN and np.dot(Q[0], Q[-1]) > 0.98) else "interp"
            fb = savgol_filter(Q, SG_WIN, 2, axis=0, mode=mode)
        else:
            f = _euro_pass(Q, dt, mc, bt)
            fb = f + _euro_pass(Q[::-1].copy(), dt, mc, bt)[::-1]
        for k in range(len(poses)):
            v = fb[k].copy(); v /= np.linalg.norm(v) + 1e-12
            loc = poses[k][b].translation
            out[k][b] = Matrix.Translation(loc) @ Quaternion(v).to_matrix().to_4x4()
    return out



def _arm_hit_keys(arm, sc, poses, keys, n):
    from r15body import arm_hits
    pb = arm.pose.bones
    _write_keys(arm, sc, poses, keys, n)
    hits = set()
    for k, i in enumerate(keys):
        sc.frame_set(i + 1)
        Rc = _part_rot(pb, "UpTorso"); RcT = Rc.transposed(); Rlow = RcT @ _part_rot(pb, "LowTorso")
        for sfx, S in (("L", "Left"), ("R", "Right")):
            if arm_hits(S, RcT @ _part_rot(pb, f"FK_UpperArm.{sfx}"), RcT @ _part_rot(pb, f"FK_LowerArm.{sfx}"),
                        RcT @ _part_rot(pb, f"FK_Hand.{sfx}"), Rlow):
                hits.add((k, sfx))
    return hits


def _wrist_spring(out, b, keys):
    """Hands follow their target (wrist bend from the video) through a damped spring instead of a
    low-pass filter: noise is smoothed, but the hand keeps moving, lags a fast forearm swing a little
    and settles with a tiny overshoot (the follow-through animators give wrists). Looped: a pre-roll
    over the last keys makes the end flow into the start."""
    n = len(out)
    if n < 4:
        return
    dt = max(1, (keys[1] - keys[0]) if len(keys) > 1 else 1) / FPS
    tq = [out[k][b].to_quaternion() for k in range(n)]
    for k in range(1, n):
        if tq[k].dot(tq[k - 1]) < 0:
            tq[k].negate()
    w0 = 2 * math.pi * WRIST_SPRING; z = WRIST_DAMP
    SUB = max(1, int(math.ceil(dt * w0 / 0.2))); h = dt / SUB
    q = tq[0].copy(); v = Vector((0.0, 0.0, 0.0))
    pre = list(range(max(0, n - 30), n))
    order = pre + list(range(n))
    res = [None] * n
    for idx, k in enumerate(order):
        t = tq[k]
        if t.dot(q) < 0:
            t = -t
        for _ in range(SUB):                   # small sub-steps: stable for any key spacing
            e = t @ q.inverted()               # rotation taking q to t (applied on the left)
            if e.w < 0:
                e = -e
            ang = 2 * math.acos(max(-1.0, min(1.0, e.w)))
            ev = (Vector((e.x, e.y, e.z)).normalized() * ang) if ang > 1e-9 else Vector((0.0, 0.0, 0.0))
            a = ev * (w0 * w0) - v * (2 * z * w0)
            v = v + a * h
            step = v * h
            if step.length > 1e-9:
                q = Quaternion(step.normalized(), step.length) @ q
            q.normalize()
        if idx >= len(pre):
            # never further than WRIST_MAX from where the video puts the hand (keeps it out of the body)
            d = t.rotation_difference(q)
            if d.angle > math.radians(WRIST_MAX):
                q = t @ Quaternion(d.axis, math.radians(WRIST_MAX))
                v = v * 0.5
            res[k] = q.copy()
    for k in range(n):
        m = res[k].to_matrix().to_4x4()
        m.translation = out[k][b].translation
        out[k][b] = m


def _euro_guarded(arm, sc, poses, keys, n):
    """Smoothing must not pull an arm into the body: where the smoothed arm hits the body and the
    tracked one did not, that arm keeps the tracked pose (blended into its neighbours)."""
    sm = _euro_smooth(poses, keys)
    if sm is poses:
        return poses
    raw_hits = _arm_hit_keys(arm, sc, poses, keys, n)
    sm_hits = _arm_hit_keys(arm, sc, sm, keys, n)
    bad = sm_hits - raw_hits
    if not bad:
        return sm
    w = {}
    for k, sfx in bad:
        for kk, ww in ((k, 1.0), (k - 1, 0.6), (k + 1, 0.6), (k - 2, 0.25), (k + 2, 0.25)):
            if 0 <= kk < len(sm):
                w[(kk, sfx)] = max(w.get((kk, sfx), 0.0), ww)
    out = [dict(p) for p in sm]
    for (kk, sfx), ww in w.items():
        for b in (f"FK_UpperArm.{sfx}", f"FK_LowerArm.{sfx}", f"FK_Hand.{sfx}"):
            qa, qb = sm[kk][b].to_quaternion(), poses[kk][b].to_quaternion()
            q = qa.slerp(qb, ww)
            out[kk][b] = Matrix.Translation(sm[kk][b].translation) @ q.to_matrix().to_4x4()
    return out



ACCENT = float(os.environ.get("ORNA_ACCENT", "0.7"))            # pose-hit-hold timing strength (0 = off)
ACCENT_MIN_GAP = int(os.environ.get("ORNA_ACCENT_GAP", "6"))      # frames between key poses at least
FOLLOW = float(os.environ.get("ORNA_FOLLOW", "0.45"))
ACCENT_SPEED = float(os.environ.get("ORNA_ACCENT_SPEED", "0.8"))
ACCENT_MAX_SHIFT = float(os.environ.get("ORNA_ACCENT_SHIFT", "1.5"))   # frames a pose may move in time
ACCENT_MAX_DEG = float(os.environ.get("ORNA_ACCENT_DEG", "12"))       # ...and never more than this off the dancer   # stud/frame the accented moves stay under            # hands/head follow-through lag (0 = off)


EXAGGERATE = float(os.environ.get("ORNA_EXAGGERATE", "0.25"))
EXAG_MAX_DEG = float(os.environ.get("ORNA_EXAG_MAX", "15"))   # never more than this much extra swing   # extra swing of arms/chest/head around their 0.5 s average
EXAG_BONES = ("UpTorso", "HEAD", "FK_UpperArm.L", "FK_LowerArm.L", "FK_Hand.L", "FK_UpperArm.R", "FK_LowerArm.R", "FK_Hand.R")


def _exaggerate(poses, keys, amount):
    """Animators push captured motion: every swing of the arms, chest and head away from its slow
    (half-second) average is made a little bigger. On a small avatar, motion copied 1:1 from a person
    reads flat; official and creator emotes are visibly bigger than the dancers they were made from.
    Legs are left alone (the feet must stay planted)."""
    n = len(poses)
    if amount <= 0 or n < 8:
        return poses
    step = max(1, keys[1] - keys[0])
    sg = 7.5 / step                                  # ~0.25 s sigma -> ~0.5 s average
    r = int(math.ceil(3 * sg))
    kern = np.exp(-0.5 * (np.arange(-r, r + 1) / sg) ** 2)
    out = [dict(p) for p in poses]
    spn = _MOTION_I.get("spin")
    gain = np.ones(n)
    if spn is not None and len(spn):
        sk = np.array([bool(spn[min(k, len(spn) - 1)]) for k in keys], float)
        sk = np.convolve(np.pad(sk, 4, mode="edge"), np.ones(9) / 9, mode="valid")
        gain = 1 - np.clip(sk * 2, 0, 1)               # turns keep their own motion (speed limit)
    for bn in EXAG_BONES:
        if bn not in poses[0]:
            continue
        Q = []
        for p in poses:
            q = np.array(p[bn].to_quaternion()[:])
            if Q and np.dot(q, Q[-1]) < 0:
                q = -q
            Q.append(q)
        Q = np.array(Q)
        for i in range(n):
            lo, hi = max(0, i - r), min(n, i + r + 1)
            w = kern[lo - i + r:hi - i + r]
            base = (Q[lo:hi] * w[:, None]).sum(0); base /= np.linalg.norm(base)
            qb = Quaternion(base); qi = Quaternion(Q[i])
            dev = qb.inverted() @ qi
            ang = dev.angle
            if ang < 1e-5:
                continue
            ang2 = min(ang * (1 + amount * gain[i]), ang + math.radians(EXAG_MAX_DEG))
            q2 = qb @ Quaternion(dev.axis, ang2)
            out[i][bn] = Matrix.Translation(poses[i][bn].translation) @ q2.to_matrix().to_4x4()
    return out


def _pose_lerp(a, b, u):
    out = {}
    for bn in FK:
        q = a[bn].to_quaternion()
        q2 = b[bn].to_quaternion()
        if q.dot(q2) < 0:
            q2.negate()
        loc = a[bn].translation.lerp(b[bn].translation, u)
        out[bn] = Matrix.Translation(loc) @ q.slerp(q2, u).to_matrix().to_4x4()
    return out


def _body_speed(poses):
    sp = np.zeros(len(poses))
    for k in range(1, len(poses)):
        t = 0.0
        for bn in FK:
            q = poses[k - 1][bn].to_quaternion(); q2 = poses[k][bn].to_quaternion()
            t += 2 * math.acos(min(1.0, abs(q.dot(q2))))
        t += 3.0 * (poses[k]["TORSO"].translation - poses[k - 1]["TORSO"].translation).length
        sp[k] = t
    sp[0] = sp[1] if len(sp) > 1 else 0
    return np.convolve(np.pad(sp, 2, mode="edge"), np.ones(5) / 5, mode="valid")


def _accent(poses, keys, strength, seg_speed=None):
    """Dance timing: hit a pose, hold it a moment, move on with intent. Our motion drifted at an even
    middling speed (peak/median speed 2.6-3.6, official & creator emotes 3.7-5.6) - it read as floaty and
    robotic. Key poses = the moments the body is slowest; between two of them time is re-mapped with an
    ease-in-out so the body lingers at each pose and travels faster between. The poses themselves and
    the time each key pose is reached do not change (beats stay where the dancer put them)."""
    n = len(poses)
    if n < 3 * ACCENT_MIN_GAP or strength <= 0:
        return poses
    sp = _body_speed(poses)
    med = float(np.median(sp))
    gap = max(2, int(round(ACCENT_MIN_GAP / max(1, keys[1] - keys[0]))))
    cand = [k for k in range(1, n - 1) if sp[k] <= sp[k - 1] and sp[k] <= sp[k + 1] and sp[k] < 0.9 * med]
    kp = [0]
    for k in sorted(cand, key=lambda k: sp[k]):
        if all(abs(k - x) >= gap for x in kp + [n - 1]):
            kp.append(k)
    kp = sorted(set(kp + [n - 1]))
    out = list(poses)
    # fastest limb turn at each key (deg per key): a time shift there must stay under ACCENT_MAX_DEG
    limb = [bn for bn in FK if bn.startswith("FK_")]
    angk = np.zeros(n)
    for k in range(1, n):
        angk[k] = max(math.degrees(2 * math.acos(min(1.0, abs(poses[k - 1][bn].to_quaternion().dot(poses[k][bn].to_quaternion())))))
                      for bn in limb)
    angk[0] = angk[1]
    angk = np.maximum(angk, np.r_[angk[1:], angk[-1]])
    for a, b in zip(kp[:-1], kp[1:]):
        L = b - a
        if L < 3:
            continue
        st = strength
        if seg_speed is not None:
            # the middle of a move gets up to (1 + 0.875 st) x faster: keep it under ACCENT_SPEED
            mx = float(np.max(seg_speed[a:b + 1])) if b + 1 <= len(seg_speed) else float(np.max(seg_speed[a:]))
            st = min(st, max(0.0, (ACCENT_SPEED / max(mx, 1e-6) - 1) / 0.875))
        if st <= 0.02:
            continue
        for k in range(a + 1, b):
            u = (k - a) / L
            g = u * u * u * (u * (u * 6 - 15) + 10)            # smootherstep: dwell at both poses
            x = a + L * ((1 - st) * u + st * g)
            sh_ = (x - k) * max(1, keys[1] - keys[0])          # frames the pose moves in time
            cap = min(ACCENT_MAX_SHIFT, ACCENT_MAX_DEG / max(angk[k], 1e-3) * max(1, keys[1] - keys[0]))
            if abs(sh_) > cap:                                 # never far from the dancer's pose
                x = k + math.copysign(cap, sh_) / max(1, keys[1] - keys[0])
            i0 = int(math.floor(x)); f = x - i0
            i1 = min(i0 + 1, n - 1)
            out[k] = _pose_lerp(poses[i0], poses[i1], f)
    return out


def _follow_through(poses, keys, amount):
    """Overlapping action: hands trail the forearm and the head trails the chest a little, then settle -
    the drag that makes arms look loose instead of stiff. Also removes the small wrist tremble the
    tracker leaves (our hands turned 2.5x more per frame than in reference emotes, without direction)."""
    if amount <= 0 or len(poses) < 4:
        return poses
    step = max(1, keys[1] - keys[0])
    a = min(0.95, (1 - amount) ** (1.0 / step))          # per-key keep-up factor
    out = [dict(p) for p in poses]
    for bn, k_ in (("FK_Hand.L", 1.0), ("FK_Hand.R", 1.0), ("HEAD", 0.6)):
        if bn not in poses[0]:
            continue
        alpha = 1 - (1 - a) * k_
        cur = poses[0][bn].to_quaternion()
        for i in range(1, len(poses)):
            tgt = poses[i][bn].to_quaternion()
            if cur.dot(tgt) < 0:
                tgt.negate()
            cur = cur.slerp(tgt, alpha)
            out[i][bn] = Matrix.Translation(poses[i][bn].translation) @ cur.to_matrix().to_4x4()
    return out


def _liven(arm, sc, poses, keys, n, loop):
    """Final pass: pose-hit-hold timing and follow-through, only as strong as the speed limit allows."""
    if ACCENT <= 0 and FOLLOW <= 0 and EXAGGERATE <= 0:
        return poses
    _write_keys(arm, sc, poses, keys, n)
    fsp = _part_speeds(arm, sc)                      # stud/frame between frames
    ksp = np.zeros(len(keys))
    for k in range(1, len(keys)):
        lo, hi = keys[k - 1], max(keys[k - 1] + 1, keys[k])
        ksp[k] = float(fsp[lo:hi].max()) * max(1, keys[k] - keys[k - 1]) if hi <= len(fsp) else ksp[k - 1]
    ksp[0] = ksp[1] if len(ksp) > 1 else 0
    for s_ in (1.0, 0.7, 0.45, 0.25, 0.0):
        cand = _accent(poses, keys, ACCENT * s_, ksp / max(1, keys[1] - keys[0]))
        cand = _follow_through(cand, keys, FOLLOW)
        if loop:
            _close_loop(cand, keys)
        _write_keys(arm, sc, cand, keys, n)
        if not _fast_bones(arm, sc):
            if s_ < 1.0:
                print(f"  liven: accent {ACCENT * s_:.2f} (dikurangi agar < 1 stud/frame)")
            return cand
    _write_keys(arm, sc, poses, keys, n)
    return poses


def _speed_final(arm, sc, poses, keys, n, loop, iters: int = 12):
    """Last safety net: the repairs after the speed smoothing (collisions, twist, foot lock) can create a
    spike again; Roblox needs < 1 stud/frame, so smooth whatever is too fast once more."""
    karr = np.array(keys)
    for it in range(iters):
        _write_keys(arm, sc, poses, keys, n)
        fb = _fast_bones(arm, sc)
        if not fb:
            break
        kb = {}
        for f, bs in fb.items():
            for kk in {int(np.argmin(np.abs(karr - (f + 1)))), int(np.argmin(np.abs(karr - f)))}:
                if kk in kb and kb[kk] is None:
                    continue
                kb[kk] = None if bs is None else (kb.get(kk) or set()) | bs
        poses = _soften_poses(poses, sorted(kb), radius=1 + it // 3, width=1 + it // 4, bones=kb)
        if loop:
            _close_loop(poses, keys)
    _write_keys(arm, sc, poses, keys, n)
    return poses


PART2FK = {"LowerTorso": "LowTorso", "UpperTorso": "UpTorso", "Head": "HEAD"}
for _s, _S in (("L", "Left"), ("R", "Right")):
    for _n in ("UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot"):
        PART2FK[_S + _n] = f"FK_{_n}.{_s}"


def transfer_to_rig(arm, sc, rig: Path, action_name: str):
    """Copy the animation (part rotations + body motion) onto another rig and return it."""
    pb = arm.pose.bones
    n0, n1 = sc.frame_start, sc.frame_end
    rest = arm.data.bones["TORSO"].head_local.copy()
    leg_src = arm.data.bones["FK_UpperLeg.L"].head_local.z - arm.data.bones["FK_Foot.L"].head_local.z
    frames = []
    for f in range(n0, n1 + 1):
        sc.frame_set(f)
        frames.append(({p: _part_rot(pb, fk).copy() for p, fk in PART2FK.items()}, pb["TORSO"].head.copy() - rest))
    arm2, sc2 = _load_rig(rig, action_name)
    rt = Retargeter(arm2)                       # sets the rest corrections of the new rig
    B = arm2.data.bones
    leg_dst = B["FK_UpperLeg.L"].head_local.z - B["FK_Foot.L"].head_local.z
    k = leg_dst / max(leg_src, 1e-6)
    base = B["TORSO"].head_local.copy()
    poses = []
    for rots, d in frames:
        _reset_pose(arm2); bpy.context.view_layer.update()
        # body travel scales with leg length on the new rig (sideways/forward too, not only up-down):
        # unscaled, the shorter-legged rig's hips moved further than its legs reach -> planted feet slid
        kx = k if ROOT_SCALE_XY else 1.0
        rt.set_abs("TORSO", rots["LowerTorso"], base + Vector((d.x * kx, d.y * kx, d.z * k)))
        for p, fk in PART2FK.items():
            rt.set_abs(fk, rots[p])
        poses.append({b: arm2.pose.bones[b].matrix_basis.copy() for b in FK})
    keys = list(range(len(frames)))
    _write_keys(arm2, sc2, poses, keys, len(frames))
    sc2.frame_start, sc2.frame_end = 1, len(frames)
    return arm2, sc2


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
    if os.environ.get("ORNA_DEBUG_SPEED") and len(heads) > 1:
        vv = np.maximum(np.linalg.norm(np.diff(heads, axis=0), axis=2), np.linalg.norm(np.diff(tails, axis=0), axis=2))
        for fi, pi in zip(*np.unravel_index(np.argsort(vv, axis=None)[::-1][:6], vv.shape)):
            print("SPEED_TOP", int(fi), names[pi], round(float(vv[fi, pi]), 3))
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
    from quality import clip_checks
    q = clip_checks(arm, sc)            # % of frames with each problem
    checks["siku_terbalik_persen"] = {"value": q["terbalik"], "limit": "0 (siku menekuk ke belakang)",
                                      "ok": True, "warn": bool(q["terbalik"] > 3)}
    checks["siku_miring_persen"] = {"value": q["miring"], "limit": "kecil (siku menekuk ke samping)",
                                    "ok": True, "warn": bool(q["miring"] > 10)}
    checks["tembus_badan_persen"] = {"value": q["tembus"], "limit": "kecil (lengan masuk ke badan)",
                                     "ok": True, "warn": bool(q["tembus"] > 5)}
    # feet skating on the floor (stud/s while the foot is down)
    if os.environ.get("ORNA_DEBUG_FEET"):
        np.savez(os.environ["ORNA_DEBUG_FEET"], heads=heads, names=np.array(names))
    slides = []
    for nm in ("LeftFoot", "RightFoot"):
        if nm in names:
            a = heads[:, names.index(nm)]
            low = a[:, 2] < heads[:, [names.index(x) for x in ("LeftFoot", "RightFoot") if x in names], 2].min() + 0.1
            v = np.linalg.norm(np.diff(a[:, :2], axis=0), axis=1) * FPS
            m = low[1:] & low[:-1]
            slides.append(float(v[m].mean()) if m.any() else 0.0)
    if slides:
        sl = max(slides)
        checks["kaki_meluncur_stud_per_detik"] = {"value": round(sl, 2), "limit": "kecil (telapak menapak diam)",
                                                  "ok": True, "warn": bool(sl > 1.5)}
    return checks, pos, names


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rig", type=Path, required=True)
    ap.add_argument("--motion", type=Path, required=True)
    ap.add_argument("--addon", type=Path, required=True)
    ap.add_argument("--outdir", type=Path, required=True)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--export-rig", type=Path, default=None, help="standard R15 rig to bake the .rbxanim on")
    a = ap.parse_args(argv)
    a.outdir.mkdir(parents=True, exist_ok=True)
    global IK_DEPTH
    if "R15" in Path(a.rig).name and os.environ.get("ORNA_IK_DEPTH") is None:
        # the blocky rig's real head/chest meshes are bigger than the simple test body the solve uses:
        # pushing hands in there left them inside; on Rthro the solve-time push is a clear win
        IK_DEPTH = False
    arm, sc, softened = retarget(a.rig, a.motion, f"ORNA_{a.name}")
    checks, pos, names = validate(arm, sc)
    checks["gerak_tercepat_stud_per_frame"]["dihaluskan_otomatis"] = softened
    try:
        mc = mesh_check(arm, sc)
        if mc:
            checks["tembus_mesh_persen"] = {"value": mc["persen"], "limit": "0 (mesh asli patung: lengan/kaki masuk badan)",
                                            "ok": True, "warn": bool(mc["persen"] > 1), "detail": mc["detail"]}
    except Exception as e:  # noqa: BLE001
        print(f"Cek mesh gagal: {e}", flush=True)
    sc.frame_set(1)
    blend = a.outdir / f"ORNA_{a.name}.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    bak = blend.with_suffix(".blend1")
    if bak.exists():
        bak.unlink()
    if a.export_rig and Path(a.export_rig).resolve() != Path(a.rig).resolve():
        # Bake the .rbxanim on the standard R15 rig: same part rotations, but joint positions that match
        # what the exporter/Roblox expect -> the file holds pure joint rotations (no stray part offsets,
        # which would shift hands/feet away from their joints in Roblox).
        arm, sc = transfer_to_rig(arm, sc, Path(a.export_rig), f"ORNA_{a.name}")
    bake = bake_rbxanim(arm, sc, a.addon, a.outdir / f"ORNA_{a.name}.rbxanim")
    # final check on the exported file itself, played on a blocky AND a tall human body (like Roblox)
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
        import rbxcheck
        rc = rbxcheck.check(a.outdir / f"ORNA_{a.name}.rbxanim")
        sm = rbxcheck.summary(rc)
        for k in ("siku_terbalik_persen", "siku_miring_persen", "tembus_badan_persen"):
            checks.pop(k, None)
        checks["tembus_badan_persen"] = {"value": sm["tembus"], "limit": "0 (siku/lengan/tangan masuk badan)",
                                         "ok": True, "warn": bool(sm["tembus"] > 2), "detail": rc["tembus"]}
        checks["terpelintir_persen"] = {"value": sm["putar"], "limit": "0 (lengan/kaki berputar di porosnya)",
                                        "ok": True, "warn": bool(sm["putar"] > 2), "detail": rc["putar"]}
        checks["siku_lutut_salah_persen"] = {"value": sm["siku_lutut_salah"], "limit": "0 (menekuk ke arah salah)",
                                             "ok": True, "warn": bool(sm["siku_lutut_salah"] > 2), "detail": rc["siku_lutut_salah"]}
        checks["gerak_patah_persen"] = {"value": sm["lompatan"], "limit": "0 (berputar > 35° per frame)",
                                        "ok": True, "warn": bool(sm["lompatan"] > 2), "detail": rc["lompatan"]}
        checks["frame_bermasalah_persen"] = {"value": rc["frame_bermasalah_persen"],
                                             "limit": "kecil (dicek di badan blocky + manusia tinggi)",
                                             "ok": True, "warn": bool(rc["frame_bermasalah_persen"] > 5)}
    except Exception as e:  # noqa: BLE001
        print(f"Cek rbxanim gagal: {e}", flush=True)
    np.savez_compressed(a.workdir / "joints.npz", pos=pos, names=np.array(names))
    result = {"checks": checks, "bake": bake, "blender": bpy.app.version_string}
    (a.workdir / "validation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
