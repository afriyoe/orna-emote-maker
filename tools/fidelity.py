"""How closely does an emote follow the dance video? (the other checks only say whether a pose is
physically possible, not whether it is the RIGHT pose)

For every limb bone and frame, the emote (played on the tall human body) is projected to the camera
plane and compared with the 2D landmarks of the video:
  - arah: angle between the bone in the video picture and the projected emote bone (left/right/up/down)
  - depan_belakang: how much the bone is shortened by pointing towards / away from the camera
    (2D length / real length) in the video vs in the emote - an arm reaching to the camera looks
    short in the video; if the emote keeps it long, the arm went sideways instead of forward.
Usage: fidelity.py emote.rbxanim motion.npz [--json]"""
from __future__ import annotations

import json
import os
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import rbxcheck as RC  # noqa: E402
from r15body import BODIES  # noqa: E402

# bone: (rig part chain start joint, end joint) and MediaPipe landmark pair
BONES = {
    "lengan_atas_kiri": ("LeftUpperArm", "LeftLowerArm", 11, 13),
    "lengan_bawah_kiri": ("LeftLowerArm", "LeftHand", 13, 15),
    "lengan_atas_kanan": ("RightUpperArm", "RightLowerArm", 12, 14),
    "lengan_bawah_kanan": ("RightLowerArm", "RightHand", 14, 16),
    "paha_kiri": ("LeftUpperLeg", "LeftLowerLeg", 23, 25),
    "betis_kiri": ("LeftLowerLeg", "LeftFoot", 25, 27),
    "paha_kanan": ("RightUpperLeg", "RightLowerLeg", 24, 26),
    "betis_kanan": ("RightLowerLeg", "RightFoot", 26, 28),
    "garis_bahu": ("RightUpperArm", "LeftUpperArm", 12, 11),
    "garis_pinggul": ("RightUpperLeg", "LeftUpperLeg", 24, 23),
}

MIRROR = {(11, 13): (12, 14), (13, 15): (14, 16), (23, 25): (24, 26), (25, 27): (26, 28)}
MIRROR.update({v: k for k, v in list(MIRROR.items())})


def rig_joints(path):
    """World joint positions (Blender axes: x right-of-character's-left?, y depth, z up) per frame."""
    fr = RC.load_rotations(path)
    d = json.loads(zlib.decompress(Path(path).read_bytes()))
    J = BODIES[os.environ.get("FID_BODY", "tall")]["J"]
    out = []
    for i, f in enumerate(fr):
        W = {"LowerTorso": f["LowerTorso"]}
        for p in RC.PARTS[1:]:
            W[p] = W[RC.PARENT[p]] @ f[p]
        lt = d["kfs"][i]["kf"].get("LowerTorso")
        root = RC.C @ np.array(lt[0][:3]) if lt else np.zeros(3)
        P = {"LowerTorso": root}
        for p in RC.PARTS[1:]:
            par = RC.PARENT[p]
            P[p] = P[par] + W[par] @ (J[p] - J[par])
        # end points (hand tip / foot not needed): use child joint
        out.append(P)
    return out


def measure(anim, motion):
    m = np.load(motion)
    I = m["I"]; asp = float(m["aspect"]) if "aspect" in m.files else 0.5625
    W3 = m["W"]
    loop_tail = 14 if ("loop" in m.files and bool(m["loop"])) else 0
    P = rig_joints(anim)
    n = min(len(P), len(I))
    px = np.stack([I[:n, :, 0] * asp, I[:n, :, 1]], -1)       # width-normalised picture coords (y down)
    vis = I[:n, :, 3] if I.shape[-1] > 3 else np.ones(I.shape[:2])
    res = {}
    allbad = np.zeros(n, bool)
    per_t = np.zeros(n)
    # metres-per-picture-unit from the torso (least foreshortened), so video bone 'shortening' is known
    def L2(a, b): return np.linalg.norm(px[:, a] - px[:, b], axis=-1)
    def L3(a, b): return np.linalg.norm(W3[:n, a] - W3[:n, b], axis=-1)
    r = (L3(11, 23) + L3(12, 24) + L3(11, 12)) / np.maximum(L2(11, 23) + L2(12, 24) + L2(11, 12), 1e-6)
    r = np.array([np.median(r[max(0, i - 15):i + 16]) for i in range(n)])
    for nm, (pa, pb, a, b) in BONES.items():
        if a is None:
            continue
        rv = np.array([P[i][pb] - P[i][pa] for i in range(n)])              # rig bone 3D
        rlen = np.linalg.norm(rv, axis=1) + 1e-9
        rproj = np.stack([-rv[:, 0], -rv[:, 2]], -1)                          # picture: x mirrored, y down
        v2 = px[:, b] - px[:, a]
        inside = lambda j: (I[:n, j, 0] > 0.01) & (I[:n, j, 0] < 0.99) & (I[:n, j, 1] > 0.01) & (I[:n, j, 1] < 0.95)  # noqa: E731
        ok = (vis[:, a] > 0.5) & (vis[:, b] > 0.5) & inside(a) & inside(b) & (np.linalg.norm(v2, axis=1) > 1e-4)
        if loop_tail:
            ok[n - loop_tail:] = False         # the end is blended back to the start on purpose (seamless loop)
        ang = np.degrees(np.arccos(np.clip((rproj * v2).sum(1) / (np.linalg.norm(rproj, axis=1) * np.linalg.norm(v2, axis=1) + 1e-9), -1, 1)))
        # bone length: left = right (MediaPipe's 3D lengths are lopsided), never shorter than the picture shows
        a2, b2 = MIRROR.get((a, b), (a, b))
        okb = (vis[:, a] > 0.5) & (vis[:, b] > 0.5)
        okb2 = (vis[:, a2] > 0.5) & (vis[:, b2] > 0.5)
        seen = np.concatenate([(L2(a, b) * r)[okb], (L2(a2, b2) * r)[okb2]])
        Lbone = max(0.5 * (np.median(L3(a, b)) + np.median(L3(a2, b2))), float(np.percentile(seen, 95)) if len(seen) else 0.0)
        fv = np.clip(np.linalg.norm(v2, axis=1) * r / max(Lbone, 1e-6), 0, 1)   # video: 2D/3D
        fr_ = np.linalg.norm(rproj, axis=1) / rlen                                # emote: 2D/3D
        dfs = np.abs(fv - fr_)
        # a bone pointing at the camera is a short stub in the picture: its picture angle means little,
        # judge it by the shortening only
        seen_long = (fv > 0.35) & (fr_ > 0.2)
        ang = np.where(seen_long, ang, 0.0)
        bad = ok & ((ang > 35) | (dfs > 0.45))
        allbad |= bad
        per_t += np.where(ok, ang, 0)
        res[nm] = {"arah_median": round(float(np.median(ang[ok])), 1) if ok.any() else None,
                   "arah_p90": round(float(np.percentile(ang[ok], 90)), 1) if ok.any() else None,
                   "depan_belakang_selisih": round(float(np.median(dfs[ok])), 2) if ok.any() else None,
                   "salah_persen": round(100.0 * bad.sum() / max(ok.sum(), 1), 1)}
    secs = {}
    for s in range(int(np.ceil(n / 30))):
        sl = slice(s * 30, min(n, s * 30 + 30))
        secs[f"{s}-{s + 1}"] = round(100.0 * allbad[sl].mean(), 0)
    arms = [k for k in res if "lengan" in k]
    armbad = np.zeros(n, bool)
    return {"gerak_salah_persen": round(100.0 * allbad[:n - loop_tail].mean(), 1),
            "arah_lengan_median": round(float(np.median([res[k]["arah_median"] for k in arms if res[k]["arah_median"] is not None])), 1),
            "depan_belakang_lengan": round(float(np.median([res[k]["depan_belakang_selisih"] for k in arms if res[k]["depan_belakang_selisih"] is not None])), 2),
            "per_tulang": res, "per_detik_salah_persen": secs}


if __name__ == "__main__":
    r = measure(sys.argv[1], sys.argv[2])
    if "--json" in sys.argv:
        print(json.dumps(r))
    else:
        print(json.dumps({k: v for k, v in r.items() if k != "per_tulang"}, indent=None))
        for k, v in r["per_tulang"].items():
            print(f"  {k:20s} {v}")
