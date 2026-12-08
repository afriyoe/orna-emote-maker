"""Build ORNA rig variants with Roblox Rthro proportions (run with Blender's Python / bpy).

The ORNA R15 rig (blocky) is re-proportioned bone by bone to the joint layout of Roblox's official
R15 Rthro rigs (github.com/Roblox/avatar, Legacy/rigs, Roblox Limited Use License), and the block meshes
are replaced by a plain mannequin built at the Rthro joints. Bone *directions and rolls are kept* (only positions/lengths
change) so the RBXMonkey exporter keeps working and exported joint rotations stay rest-relative.

Usage:
  python tools/make_rthro_rig.py Mannequin-HigherFidelity/Mannequin/Mannequin.fbx rig/ORNA_Rthro_Normal.blend
  python tools/make_rthro_rig.py RthroSlenderMannequin.fbx rig/ORNA_Rthro_Slender.blend
  (files from create.roblox.com/docs/avatar/resources: body + joints, or body only -> joints estimated)
"""
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "rig" / "ORNA_R15_Rig.blend"
FBX, OUT = Path(sys.argv[-2]), Path(sys.argv[-1])

# ---------------------------------------------------------------- read the Rthro body from the FBX
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=str(FBX))
geo = {}
for o in list(bpy.data.objects):
    if o.type == "MESH" and o.name.endswith("_Geo"):
        geo[o.name[:-4]] = [(o.matrix_world @ v.co) for v in o.data.vertices], o
arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
MANNEQUIN = not arms                 # parts only (no bones): estimate the joints from the parts
USE_GEO = "Head_Geo" in [o.name for o in bpy.data.objects] and (MANNEQUIN or "Mannequin" in FBX.name)


def bb(part):
    vs = geo[part][0]
    return (Vector([min(v[i] for v in vs) for i in range(3)]), Vector([max(v[i] for v in vs) for i in range(3)]))


if not MANNEQUIN:      # legacy rig FBX: joints from its armature
    fa = arms[0]
    FJ = {b.name: (fa.matrix_world @ b.head_local) for b in fa.data.bones}
else:
    # Official mannequin (create.roblox.com/docs/avatar/resources): parts only, no bones.
    # Joints = middle of where neighbouring parts overlap (elbow between upper/lower arm, ...).
    def overlap_z(a, b):
        return (bb(a)[0].z + bb(b)[1].z) / 2           # a above b: a's bottom, b's top
    def cx(part, z=None):
        lo, hi = bb(part); return Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, z if z is not None else 0))
    ua_lo, ua_hi = bb("LeftUpperArm"); ul_lo, ul_hi = bb("LeftUpperLeg")
    FJ = {}
    FJ["LeftLowerArm"] = cx("LeftLowerArm", overlap_z("LeftUpperArm", "LeftLowerArm"))
    FJ["LeftHand"] = cx("LeftHand", overlap_z("LeftLowerArm", "LeftHand"))
    FJ["LeftUpperArm"] = Vector((ua_lo.x + (ua_hi.x - ua_lo.x) * 0.3, (ua_lo.y + ua_hi.y) / 2, ua_hi.z - 0.035 * (ua_hi.z - ua_lo.z)))
    FJ["LeftLowerLeg"] = cx("LeftLowerLeg", overlap_z("LeftUpperLeg", "LeftLowerLeg"))
    FJ["LeftFoot"] = cx("LeftLowerLeg", overlap_z("LeftLowerLeg", "LeftFoot"))
    FJ["LeftUpperLeg"] = Vector(((ul_lo.x + ul_hi.x) / 2, (ul_lo.y + ul_hi.y) / 2, ul_hi.z - 0.05 * (ul_hi.z - ul_lo.z)))
    FJ["LowerTorso"] = Vector((0, 0, FJ["LeftUpperLeg"].z))
    FJ["UpperTorso"] = Vector((0, 0, overlap_z("UpperTorso", "LowerTorso")))
    FJ["Head"] = Vector((0, 0, overlap_z("Head", "UpperTorso")))
    for k in list(FJ):
        FJ[k] = FJ[k] / 100.0                           # same scale as the legacy armature numbers below
    geo = {k: ([v / 100.0 for v in vs], o) for k, (vs, o) in geo.items()}
foot_bottom = min(v.z for v in geo["LeftFoot"][0])
S = 100.0                                                    # FBX centimetre-ish units -> studs


def to_rig(p):                                               # Roblox FBX (front -Y) -> rig (front +Y), feet on z=0
    return Vector((-p.x * S, -p.y * S, (p.z - foot_bottom) * S))


NEW = {k: to_rig(v) for k, v in FJ.items()}
hand_end_new = to_rig(Vector((0, 0, min(v.z for v in geo["LeftHand"][0]))))[2]
geo_rig = {k: ([to_rig(v) for v in vs], [list(p.vertices) for p in o.data.polygons]) for k, (vs, o) in geo.items()}
print("joints (rig space):", {k: tuple(round(c, 2) for c in v) for k, v in NEW.items()})

# ---------------------------------------------------------------- open the ORNA rig, old joints
bpy.ops.wm.open_mainfile(filepath=str(SRC))
arm = bpy.data.objects["ORNA_R15"]
B = arm.data.bones
OLD = {n: B[n].head_local.copy() for n in ("LowerTorso", "UpperTorso", "Head", "LeftUpperArm", "LeftLowerArm",
                                           "LeftHand", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot")}
hand_end_old = B["LeftHand"].tail_local.z


def seg(name_old, name_next_old, name_new, name_next_new, kx, ky, z_old=None, z_new=None):
    jo, jn = OLD[name_old], NEW[name_new]
    dz_old = (OLD[name_next_old].z if name_next_old else z_old) - jo.z
    dz_new = (NEW[name_next_new].z if name_next_new else z_new) - jn.z
    return {"jo": jo, "jn": jn, "k": Vector((kx, ky, dz_new / dz_old))}


body_h_old, body_h_new = 5.1, max(v.z for v in geo_rig["Head"][0])
SEG = {
    "torso_low": seg("LowerTorso", "UpperTorso", "LowerTorso", "UpperTorso", 0.68, 1.0),
    "torso_up": seg("UpperTorso", "Head", "UpperTorso", "Head", 0.68, 1.0),
    "head": {"jo": OLD["Head"], "jn": NEW["Head"], "k": Vector((0.86, 0.86, 0.86))},
    "upperarm": seg("LeftUpperArm", "LeftLowerArm", "LeftUpperArm", "LeftLowerArm", 0.6, 0.6),
    "lowerarm": seg("LeftLowerArm", "LeftHand", "LeftLowerArm", "LeftHand", 0.6, 0.6),
    "hand": seg("LeftHand", None, "LeftHand", None, 0.6, 0.6, z_old=hand_end_old, z_new=hand_end_new),
    "upperleg": seg("LeftUpperLeg", "LeftLowerLeg", "LeftUpperLeg", "LeftLowerLeg", 0.6, 0.6),
    "lowerleg": seg("LeftLowerLeg", "LeftFoot", "LeftLowerLeg", "LeftFoot", 0.6, 0.6),
    "foot": {"jo": OLD["LeftFoot"], "jn": NEW["LeftFoot"], "k": Vector((0.65, 1.4, NEW["LeftFoot"].z / OLD["LeftFoot"].z))},
}
SIDED = {"upperarm", "lowerarm", "hand", "upperleg", "lowerleg", "foot"}


def classify(n):
    low = n.lower()
    side = "L" if (n.endswith(".L") or n.startswith("Left")) else "R" if (n.endswith(".R") or n.startswith("Right")) else None
    if side:
        if "superarm" in low or "upperarm" in low:
            return "upperarm", side
        if "hand" in low:
            return "hand", side
        if "lowerarm" in low or "pole_arm" in low:
            return "lowerarm", side
        if "superleg" in low or "upperleg" in low:
            return "upperleg", side
        if "lowerleg" in low or "pole_leg" in low:
            return "lowerleg", side
        if "foot" in low or "ik_leg" in low or "leg_parent" in low:
            return "foot", side
    if n == "PROPERTIES":
        return "props", None
    if n == "ROOT":
        return "fixed", None
    if "head" in low:
        return "head", None
    return "torso", None          # chosen per point by height


def map_point(p, key, side):
    if key == "fixed":
        return p.copy()
    if key == "props":
        return Vector((p.x, p.y, p.z * body_h_new / body_h_old))
    if key == "torso":
        key = "torso_low" if p.z < OLD["UpperTorso"].z else ("torso_up" if p.z < OLD["Head"].z else "head")
        if p.z < OLD["LowerTorso"].z - 0.05:     # below the hips (e.g. root helpers): keep height ratio
            return Vector((p.x * 0.68, p.y, p.z * NEW["LowerTorso"].z / OLD["LowerTorso"].z))
    s = SEG[key]
    jo, jn = s["jo"].copy(), s["jn"].copy()
    if key in SIDED and side == "R":
        jo.x, jn.x = -jo.x, -jn.x
    d = p - jo
    return jn + Vector((d.x * s["k"].x, d.y * s["k"].y, d.z * s["k"].z))


bpy.context.view_layer.objects.active = arm
for o in bpy.context.view_layer.objects:
    o.select_set(o == arm)
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
plan = {}
for b in eb:
    key, side = classify(b.name)
    plan[b.name] = (map_point(b.head, key, side), map_point(b.tail, key, side), b.roll)
for b in eb:
    b.use_connect = False
for b in eb:
    h, t, r = plan[b.name]
    if (t - h).length < 1e-4:
        t = h + (b.tail - b.head).normalized() * 0.01
    b.head, b.tail, b.roll = h, t, r
bpy.ops.object.mode_set(mode="OBJECT")

# "Child Of" constraints store the target's old rest matrix (their "Set Inverse"): recompute them for
# the new rest pose, otherwise e.g. the pelvis floats away by the old offsets.
fixed = 0
for pb in arm.pose.bones:
    for c in pb.constraints:
        if c.type == "CHILD_OF" and c.target == arm and c.subtarget:
            c.inverse_matrix = (arm.matrix_world @ arm.data.bones[c.subtarget].matrix_local).inverted()
            fixed += 1
for pb in arm.pose.bones:                       # Stretch To keeps the old length: 0 = measure again
    for c in pb.constraints:
        if c.type == "STRETCH_TO":
            c.rest_length = 0.0
print("Child Of inverses recomputed:", fixed)

# ---------------------------------------------------------------- body meshes: plain mannequin, side colours
import bmesh  # noqa: E402

PARTS = ["Head", "UpperTorso", "LowerTorso", "LeftUpperArm", "LeftLowerArm", "LeftHand", "RightUpperArm",
         "RightLowerArm", "RightHand", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot", "RightUpperLeg",
         "RightLowerLeg", "RightFoot"]
SLIM = 0.8 if "Slender" in FBX.name else 1.0


def mat(name, rgb):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1.0)
    return m


PAL = {  # front, side, back  (left limbs green, right limbs orange, body red, head grey)
    "body": [(0.86, 0.22, 0.22), (0.62, 0.15, 0.15), (0.33, 0.08, 0.08)],
    "L": [(0.25, 0.72, 0.38), (0.17, 0.5, 0.26), (0.08, 0.27, 0.13)],
    "R": [(0.96, 0.62, 0.17), (0.7, 0.43, 0.1), (0.38, 0.22, 0.05)],
    "head": [(0.72, 0.72, 0.74), (0.55, 0.55, 0.57), (0.33, 0.33, 0.35)],
}


def capsule(bm, a, b, r1, r2, seg=16):
    """Tapered cylinder a->b with spherical ends."""
    from mathutils import Matrix as M
    d = b - a; L = d.length
    q = Vector((0, 0, 1)).rotation_difference(d.normalized())
    res = bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r1, radius2=r2, depth=L,
                                matrix=M.Translation((a + b) / 2) @ q.to_matrix().to_4x4())
    for c, r in ((a, r1), (b, r2)):
        bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=10, radius=r, matrix=M.Translation(c))
    return res


def box(bm, center, size):
    from mathutils import Matrix as M
    bmesh.ops.create_cube(bm, size=1.0, matrix=M.Translation(center) @ M.Diagonal((*size, 1.0)))


def ellipsoid(bm, center, radii):
    from mathutils import Matrix as M
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=14, radius=1.0,
                              matrix=M.Translation(center) @ M.Diagonal((*radii, 1.0)))


J = {k: NEW[k] for k in NEW}
def side_pt(name, side):
    v = J[name].copy()
    return v if side == "L" else Vector((-v.x, v.y, v.z))


def build(part, bm):
    sh_w = abs(J["LeftUpperArm"].x)
    if part == "Head":
        h = J["Head"]; ellipsoid(bm, h + Vector((0, 0.02, 0.5)), (0.36 * SLIM ** 0.3, 0.4, 0.5))
    elif part == "UpperTorso":
        z0, z1 = J["UpperTorso"].z, J["Head"].z
        ellipsoid(bm, Vector((0, 0, z0 + (z1 - z0) * 0.62)), (sh_w * 0.95, 0.34 * SLIM, (z1 - z0) * 0.42))
        ellipsoid(bm, Vector((0, 0, z0 + (z1 - z0) * 0.25)), (sh_w * 0.72, 0.3 * SLIM, (z1 - z0) * 0.33))
    elif part == "LowerTorso":
        z0, z1 = J["LowerTorso"].z, J["UpperTorso"].z
        hip_w = abs(J["LeftUpperLeg"].x)
        ellipsoid(bm, Vector((0, 0, (z0 + z1) / 2 - 0.08)), (hip_w + 0.36 * SLIM, 0.4 * SLIM, (z1 - z0) * 0.8 + 0.2))
    else:
        side = "L" if part.startswith("Left") else "R"
        p = part[4:] if side == "L" else part[5:]
        if p == "UpperArm":
            capsule(bm, side_pt("LeftUpperArm", side), side_pt("LeftLowerArm", side), 0.23 * SLIM, 0.19 * SLIM)
        elif p == "LowerArm":
            capsule(bm, side_pt("LeftLowerArm", side), side_pt("LeftHand", side), 0.18 * SLIM, 0.14 * SLIM)
        elif p == "Hand":
            w = side_pt("LeftHand", side); L = w.z - hand_end_new
            ellipsoid(bm, w + Vector((0, 0.02, -L * 0.5)), (0.11, 0.2 * SLIM, L * 0.55))
        elif p == "UpperLeg":
            hip = side_pt("LeftUpperLeg", side); knee = side_pt("LeftLowerLeg", side)
            capsule(bm, hip + (knee - hip) * 0.12, knee, 0.28 * SLIM, 0.22 * SLIM)
        elif p == "LowerLeg":
            capsule(bm, side_pt("LeftLowerLeg", side), side_pt("LeftFoot", side), 0.21 * SLIM, 0.15 * SLIM)
        elif p == "Foot":
            a = side_pt("LeftFoot", side)
            box(bm, Vector((a.x, a.y + 0.22, 0.13)), (0.34 * SLIM, 0.95, 0.26))


for part in PARTS:
    old = bpy.data.objects.get(part)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    me = bpy.data.meshes.new(part)
    if USE_GEO:        # official Roblox mannequin part, already in rig space
        verts, faces = geo_rig[part]
        if part.startswith(("Left", "Right")):    # the source meshes have a few stray vertices on the wrong side
            sgn = -1 if part.startswith("Left") else 1
            faces = [f for f in faces if all(verts[i][0] * sgn > -0.02 for i in f)]
            used = sorted({i for f in faces for i in f}); remap = {o: n for n, o in enumerate(used)}
            verts = [verts[i] for i in used]; faces = [[remap[i] for i in f] for f in faces]
        me.from_pydata([tuple(v) for v in verts], [], faces); me.update()
    else:
        bm = bmesh.new(); build(part, bm); bm.to_mesh(me); bm.free()
    grp = "head" if part == "Head" else "L" if part.startswith("Left") else "R" if part.startswith("Right") else "body"
    for i, rgb in enumerate(PAL[grp]):
        me.materials.append(mat(f"ORNA_{grp}_{i}", rgb))
    for p in me.polygons:
        ny = p.normal.y
        p.material_index = 0 if ny > 0.35 else (2 if ny < -0.35 else 1)
        p.use_smooth = True
    ob = bpy.data.objects.new(part, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = arm; ob.parent_type = "BONE"; ob.parent_bone = part
    # vertices are already in rig space: cancel the bone's rest transform (bone parent = bone tail)
    ob.matrix_parent_inverse = (arm.matrix_world @ arm.data.bones[part].matrix_local @
                                Matrix.Translation((0, arm.data.bones[part].length, 0))).inverted()
    ob.matrix_basis.identity()

for img in list(bpy.data.images):
    if img.users == 0:
        bpy.data.images.remove(img)
arm["credit"] = (str(arm.get("credit", "")) + (" | Body" + ("" if MANNEQUIN else " + joints") +
                 ": official Roblox mannequin (create.roblox.com/docs/avatar/resources)" if USE_GEO else " | Rthro joint proportions: Roblox R15 rigs (github.com/Roblox/avatar, Roblox Limited Use License)"))
arm["orna_rig"] = OUT.stem
bpy.ops.wm.save_as_mainfile(filepath=str(OUT), compress=True)
print("saved", OUT)
