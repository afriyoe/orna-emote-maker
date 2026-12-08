"""Movement 'style' numbers of an emote (.rbxanim JSON): how bent the elbows/knees are, how far the hands
stay from the body, how much the torso leans/turns and the hips move, how fast and how smooth the parts
turn. Used to compare our emotes with official Roblox ones. Usage: style_stats.py a.rbxanim [...]"""
from __future__ import annotations

import json
import math
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import rbxcheck as C  # noqa: E402
from r15body import BODIES  # noqa: E402

ARMS = ("Left", "Right")


def ang(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))))))


def stats(path):
    d = json.loads(zlib.decompress(Path(path).read_bytes()))
    fr = C.load_rotations(path)
    n = len(fr)
    B = BODIES["tall"]; J = B["J"]
    elbow, knee, abd, hand_h, hand_out, hand_fwd, clear = [], [], [], [], [], [], []
    torso_lean, torso_twist, waist = [], [], []
    world_prev = None; angv = {p: [] for p in C.PARTS[1:]}
    root = []
    for i, f in enumerate(fr):
        world = {"LowerTorso": f["LowerTorso"]}
        for p in C.PARTS[1:]:
            world[p] = world[C.PARENT[p]] @ f[p]
        up = np.array([0, 0, 1.0])
        torso_lean.append(ang(world["UpperTorso"] @ up, up))
        fw = world["LowerTorso"] @ np.array([0, 1.0, 0]); torso_twist.append(math.degrees(math.atan2(fw[0], fw[1])))
        waist.append(ang(f["UpperTorso"] @ np.array([0, 1.0, 0]), np.array([0, 1.0, 0])))
        for S in ARMS:
            Ru = f[S + "UpperArm"]; Rf = Ru @ f[S + "LowerArm"]
            du, df = Ru @ np.array([0, 0, -1.0]), Rf @ np.array([0, 0, -1.0])
            elbow.append(180 - ang(du, df))
            out = np.array([-1.0, 0, 0]) if S == "Left" else np.array([1.0, 0, 0])
            abd.append(90 - ang(du, out))          # 90 = straight out to the side, 0 = in the body plane down... (signed-ish)
            sh = J[S + "UpperArm"] - J["UpperTorso"]
            el = sh + Ru @ (J[S + "LowerArm"] - J[S + "UpperArm"])
            wr = el + Rf @ (J[S + "Hand"] - J[S + "LowerArm"])
            hand_h.append(wr[2]); hand_out.append(abs(wr[0])); hand_fwd.append(wr[1])
            # distance of the wrist from the torso box (chest frame), negative = inside
            hw = 0.62; hd = 0.33
            dx = abs(wr[0]) - hw; dy = abs(wr[1]) - hd
            clear.append(max(dx, dy) if (-1.5 < wr[2] < 1.8) else 1.0)
        for S in ARMS:
            Rt = f[S + "UpperLeg"]; Rs = Rt @ f[S + "LowerLeg"]
            knee.append(ang(Rt @ np.array([0, 0, -1.0]), Rs @ np.array([0, 0, -1.0])))
        if world_prev is not None:
            for p in angv:
                rel = world_prev[p].T @ world[p]
                angv[p].append(math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(rel) - 1) / 2)))))
        world_prev = world
        lt = d["kfs"][i]["kf"].get("LowerTorso")
        root.append(lt[0][:3] if lt else [0, 0, 0])
    root = np.array(root)
    av = np.array([np.array(v) for v in angv.values()])            # parts x frames
    arm_parts = [i for i, p in enumerate(angv) if "Arm" in p or "Hand" in p]
    acc = np.abs(np.diff(av, axis=1))
    return {
        "durasi_s": round(n / 30, 2),
        "siku_median": round(float(np.median(elbow)), 0), "siku_p90": round(float(np.percentile(elbow, 90)), 0),
        "lutut_median": round(float(np.median(knee)), 0), "lutut_p90": round(float(np.percentile(knee, 90)), 0),
        "lengan_buka_median": round(float(np.median(abd)), 0),
        "tangan_tinggi_median": round(float(np.median(hand_h)), 2),
        "tangan_jauh_samping": round(float(np.median(hand_out)), 2), "tangan_depan": round(float(np.median(hand_fwd)), 2),
        "jarak_tangan_badan_p10": round(float(np.percentile(clear, 10)), 2),
        "badan_condong_p90": round(float(np.percentile(torso_lean, 90)), 0),
        "badan_putar_rentang": round(float(np.ptp(np.unwrap(np.radians(torso_twist))) * 57.3), 0),
        "pinggang_p90": round(float(np.percentile(waist, 90)), 0),
        "pinggul_gerak_stud": [round(float(x), 2) for x in np.ptp(root, axis=0)],
        "putar_lengan_med_deg_per_f": round(float(np.median(av[arm_parts])), 2),
        "putar_lengan_p95": round(float(np.percentile(av[arm_parts], 95)), 1),
        "putar_kaki_med": round(float(np.median(av[[i for i, p in enumerate(angv) if "Leg" in p or "Foot" in p]])), 2),
        "kasar_jerk_lengan": round(float(np.median(acc[arm_parts])), 2),
    }


if __name__ == "__main__":
    rows = {Path(p).stem: stats(p) for p in sys.argv[1:]}
    print(json.dumps(rows))
