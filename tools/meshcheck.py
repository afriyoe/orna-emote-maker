"""Exact check on a posed .blend (e.g. made by tools/rbxview.py): which body-part meshes intersect,
per frame (triangle overlap, BVH). Usage (Blender python): meshcheck.py file.blend [step]"""
import sys, json
import bpy
from mathutils.bvhtree import BVHTree

PAIRS = []
for S in ("Left", "Right"):
    for a in ("UpperArm", "LowerArm", "Hand"):
        for b in ("UpperTorso", "LowerTorso", "Head"):
            if not (a == "UpperArm" and b == "UpperTorso"):          # shoulder joint touches the chest
                PAIRS.append((S + a, b))
        for b in ("LeftUpperLeg", "RightUpperLeg"):
            PAIRS.append((S + a, b))
O = "Right" if True else ""
for a in ("UpperLeg", "LowerLeg", "Foot"):
    for b in ("UpperLeg", "LowerLeg", "Foot"):
        if not (a == "UpperLeg" and b == "UpperLeg"):
            PAIRS.append(("Left" + a, "Right" + b))
PAIRS.append(("LeftLowerArm", "RightLowerArm")); PAIRS.append(("LeftHand", "RightLowerArm")); PAIRS.append(("RightHand", "LeftLowerArm"))


def trees(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for name, o in objs.items():
        oe = o.evaluated_get(dg); me = oe.to_mesh()
        mw = oe.matrix_world
        verts = [mw @ v.co for v in me.vertices]
        if verts:          # touching is fine (blocky parts touch by design): shrink each part 6 % to its centre
            c = sum(verts, verts[0] * 0) / len(verts)
            verts = [c + (v - c) * 0.94 for v in verts]
        polys = [list(p.vertices) for p in me.polygons]
        out[name] = BVHTree.FromPolygons(verts, polys)
        oe.to_mesh_clear()
    return out


def main(path, step=1):
    bpy.ops.wm.open_mainfile(filepath=path)
    sc = bpy.context.scene
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    objs = {o.parent_bone: o for o in arm.children if o.type == "MESH" and o.parent_type == "BONE"}
    hits = {}; frames_bad = set(); n = 0
    for f in range(sc.frame_start, sc.frame_end + 1, step):
        sc.frame_set(f); n += 1
        T = trees(objs)
        for a, b in PAIRS:
            if a in T and b in T and T[a].overlap(T[b]):
                k = f"{a}~{b}"; hits.setdefault(k, []).append(f); frames_bad.add(f)
    res = {k: round(100 * len(v) / n, 1) for k, v in sorted(hits.items(), key=lambda kv: -len(kv[1]))}
    print("MESH", json.dumps({"frame_bermasalah_persen": round(100 * len(frames_bad) / n, 1), "pasangan": res}))
    print("FRAMES", json.dumps({k: v[:12] for k, v in hits.items()}))


if __name__ == "__main__":
    a = [x for x in sys.argv if x.endswith(".blend")][0]
    st = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 1
    main(a, st)
