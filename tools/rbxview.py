"""Play any .rbxanim on one of the ORNA rigs (e.g. the tall Rthro mannequin) and save it as a .blend,
so an exported emote can be looked at on a different body than the one it was made on.
Run with Blender's Python (bpy):  python tools/rbxview.py anim.rbxanim rig/ORNA_Rthro_Normal.blend out.blend
Then render with pipeline/render_frames.py."""
from __future__ import annotations

import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pipeline"))
import rbxcheck  # noqa: E402
import retarget as RT  # noqa: E402

PART2FK = {"LowerTorso": "LowTorso", "UpperTorso": "UpTorso", "Head": "HEAD"}
for s, S in (("L", "Left"), ("R", "Right")):
    for n in ("UpperArm", "LowerArm", "Hand", "UpperLeg", "LowerLeg", "Foot"):
        PART2FK[S + n] = f"FK_{n}.{s}"


def main(anim, rig, out):
    import json, zlib
    d = json.loads(zlib.decompress(Path(anim).read_bytes()))
    frames = rbxcheck.load_rotations(anim)
    arm, sc = RT._load_rig(Path(rig), "ORNA_view")
    rt = RT.Retargeter(arm)
    C = rbxcheck.C
    base = Vector((0, 0, rt.torso_z))
    poses = []
    for i, fr in enumerate(frames):
        RT._reset_pose(arm); bpy.context.view_layer.update()
        world = {"LowerTorso": fr["LowerTorso"]}
        for p in rbxcheck.PARTS[1:]:
            world[p] = world[rbxcheck.PARENT[p]] @ fr[p]
        tr = d["kfs"][i]["kf"].get("LowerTorso")
        t = C @ np.array(tr[0][:3]) if tr else np.zeros(3)
        Rp = Matrix(world["LowerTorso"].tolist())
        rt.set_abs("TORSO", Rp, base + Vector(t.tolist()))
        for p in rbxcheck.PARTS:
            rt.set_abs(PART2FK[p], Matrix(world[p].tolist()))
        poses.append({b: arm.pose.bones[b].matrix_basis.copy() for b in RT.FK})
    keys = list(range(len(frames)))
    RT._write_keys(arm, sc, poses, keys, len(frames))
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    print("saved", out, len(frames), "frames")


if __name__ == "__main__":
    main(*sys.argv[1:4])
