"""Re-pose the arms of an ORNA Rthro rig so that it rests like a Roblox avatar: arms hanging straight
down at the sides (just outside the torso), every arm mesh lined up with its bone, hands attached to the
forearms. Run with Blender's Python:  python tools/fix_rthro_arms.py rig/ORNA_Rthro_Normal.blend"""
from __future__ import annotations

import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

ARM_WORDS = ("Arm", "Hand", "ARM", "HAND")


def side_of(name):
    if name.startswith("Left") or name.endswith(".L"):
        return "L"
    if name.startswith("Right") or name.endswith(".R"):
        return "R"
    return None


def world_verts(o):
    return np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices])


def axis_of(P, start):
    """Principal axis of a mesh, pointing away from `start`."""
    c = P.mean(0)
    _, _, vt = np.linalg.svd(P - c, full_matrices=False)
    ax = vt[0]
    if np.dot(ax, c - np.array(start)) < 0:
        ax = -ax
    return Vector(ax.tolist()).normalized(), Vector(c.tolist())


def main(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    B = arm.data.bones
    meshes = {o.parent_bone: o for o in arm.children if o.type == "MESH" and o.parent_type == "BONE"}
    up = world_verts(meshes["UpperTorso"])
    plan = {}
    for s, S in (("L", "Left"), ("R", "Right")):
        sg = -1.0 if s == "L" else 1.0
        J = [B[f"FK_UpperArm.{s}"].head_local.copy(), B[f"FK_LowerArm.{s}"].head_local.copy(),
             B[f"FK_Hand.{s}"].head_local.copy()]
        l1, l2 = (J[1] - J[0]).length, (J[2] - J[1]).length
        band = up[(up[:, 2] > J[0].z - 0.9) & (up[:, 2] < J[0].z + 0.1)]
        torso_hw = float(np.abs(band[:, 0]).max()) if len(band) else abs(J[0].x)
        ua = world_verts(meshes[S + "UpperArm"])
        ax, c = axis_of(ua, J[0])
        rad = float(np.percentile(np.linalg.norm(np.cross(ua - np.array(c[:]), np.array(ax[:])), axis=1), 90))
        x = sg * (torso_hw + rad * 0.95)
        Sn = Vector((x, J[0].y, J[0].z))
        En = Sn + Vector((0, 0, -l1)); Wn = En + Vector((0, 0, -l2))
        plan[s] = (J, [Sn, En, Wn])
        # meshes: line each part's principal axis up with "straight down", hanging from its new joint
        for part, k in (("UpperArm", 0), ("LowerArm", 1), ("Hand", 2)):
            o = meshes[S + part]
            P = world_verts(o)
            a, c = axis_of(P, J[k])
            q = a.rotation_difference(Vector((0, 0, -1)))
            R = q.to_matrix()
            # the mesh's own top end (on its axis) goes onto the new joint, overlapping the parent a little
            proj = (P - np.array(c[:])) @ np.array(a[:])
            top = c + a * float(np.percentile(proj, 1))
            overlap = Vector((0, 0, 0.04 if k else 0.0))
            anchor = plan[s][1][k] + overlap if k else plan[s][1][k] + (R @ (top - J[k]))
            newP = [(anchor + R @ (Vector(p.tolist()) - top)) for p in P]
            o["_new"] = [list(v) for v in newP]

    def disp(s, z):
        (J, N) = plan[s]
        dS, dE, dW = N[0] - J[0], N[1] - J[1], N[2] - J[2]
        if z >= J[0].z - 0.02:
            return dS
        if z >= J[1].z:
            t = (J[0].z - z) / max(J[0].z - J[1].z, 1e-6); return dS.lerp(dE, t)
        if z >= J[2].z:
            t = (J[1].z - z) / max(J[1].z - J[2].z, 1e-6); return dE.lerp(dW, t)
        return dW

    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for eb in arm.data.edit_bones:
        s = side_of(eb.name)
        if s is None or not any(w in eb.name for w in ARM_WORDS):
            continue
        d = disp(s, eb.head.z)
        eb.head += d; eb.tail += d
    bpy.ops.object.mode_set(mode="OBJECT")
    # rebuild the arm meshes in rig space under their (moved) bones
    for o in arm.children:
        if o.type != "MESH" or "_new" not in o:
            continue
        me = o.data
        for v, p in zip(me.vertices, o["_new"]):
            v.co = Vector(p)
        me.update()
        del o["_new"]
        b = arm.data.bones[o.parent_bone]
        o.matrix_parent_inverse = (arm.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
        o.matrix_basis.identity()
    # constraints that remember old rest positions
    for pb in arm.pose.bones:
        for c in pb.constraints:
            if c.type == "CHILD_OF" and c.target == arm and c.subtarget:
                c.inverse_matrix = (arm.matrix_world @ arm.data.bones[c.subtarget].matrix_local).inverted()
            if c.type == "STRETCH_TO":
                c.rest_length = 0.0
    bpy.ops.wm.save_mainfile(filepath=path)
    for s in plan:
        print("ARM", s, [tuple(round(x, 3) for x in v) for v in plan[s][1]])


if __name__ == "__main__":
    main(sys.argv[-1])
