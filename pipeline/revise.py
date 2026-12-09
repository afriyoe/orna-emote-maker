"""Partial revision: re-make only seconds A..B of an existing emote and leave every other frame exactly as
it was. Uses the saved motion data (output/<name>/_data/motion.npz) so the video is not tracked again;
the window (+0.5 s context each side) is solved with several retarget variants, each candidate is
spliced into the old .rbxanim with a smooth hand-over, checked, and the best one is kept."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
import rbxcheck  # noqa: E402

FPS = 30
CONTEXT = 15          # frames solved around the window (motion context for the solver)
FADE = 8              # frames of hand-over at each edge (inside the context)
VARIANTS = {
    "halus": {"ORNA_EURO_MIN": "1.5"},
    "asli": {"ORNA_EURO_MIN": "0"},
    "halus_kuat": {"ORNA_EURO_MIN": "0.8"},
    "badan_lembut": {"ORNA_EURO_MIN": "1.2", "ORNA_SPINE_DEPTH": "0.75", "ORNA_BALANCE": "0.2"},
}


class RevisiError(RuntimeError):
    pass


def parse_window(text: str) -> tuple[float, float]:
    t = str(text).replace(",", ".").replace("–", "-").replace(" ", "").lower().replace("detik", "")
    if "-" not in t:
        raise RevisiError("Format revisi harus 'mulai-akhir' dalam detik, contoh 2-4")
    a, b = t.split("-", 1)
    try:
        a, b = float(a), float(b)
    except ValueError:
        raise RevisiError("Format revisi harus angka detik, contoh 2-4 atau 1.5-3")
    if b <= a:
        raise RevisiError("Detik akhir revisi harus lebih besar dari detik mulai")
    return a, b


def _read_anim(p: Path) -> dict:
    return json.loads(zlib.decompress(p.read_bytes()))


def _quat(R):
    R = np.asarray(R, float)
    t = np.trace(R)
    if t > 0:
        s = math.sqrt(t + 1.0) * 2; q = [0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s]
    else:
        i = int(np.argmax(np.diag(R)))
        if i == 0:
            s = math.sqrt(1 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
            q = [(R[2, 1] - R[1, 2]) / s, 0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s]
        elif i == 1:
            s = math.sqrt(1 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
            q = [(R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s]
        else:
            s = math.sqrt(1 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
            q = [(R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s]
    q = np.array(q); return q / np.linalg.norm(q)


def _mat(q):
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _slerp(a, b, t):
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        q = a + (b - a) * t; return q / np.linalg.norm(q)
    th = math.acos(d); return (math.sin((1 - t) * th) * a + math.sin(t * th) * b) / math.sin(th)


def _blend_cf(c_old, c_new, w):
    po, pn = np.array(c_old[:3]), np.array(c_new[:3])
    qo, qn = _quat(np.array(c_old[3:12]).reshape(3, 3)), _quat(np.array(c_new[3:12]).reshape(3, 3))
    R = _mat(_slerp(qo, qn, w))
    return list(map(float, po + (pn - po) * w)) + list(map(float, R.reshape(9)))


def splice(old: dict, new: dict, a: int, f0: int, f1: int, b: int) -> dict:
    """new covers frames a..b-1 of old. Weight 1 inside [f0, f1), smooth ramps a..f0 and f1..b."""
    out = json.loads(json.dumps(old))
    for f in range(a, b):
        if f >= len(out["kfs"]) or f - a >= len(new["kfs"]):
            break
        if f < f0:
            u = (f - a + 1) / (f0 - a + 1)
        elif f >= f1:
            u = (b - f) / (b - f1 + 1)
        else:
            u = 1.0
        u = u * u * (3 - 2 * u)
        ko, kn = out["kfs"][f]["kf"], new["kfs"][f - a]["kf"]
        for part, val in kn.items():
            if part in ko:
                ko[part] = [_blend_cf(ko[part][0], val[0], u)]
    return out


def _window_problems(res: dict, f0: int, f1: int) -> float:
    return float(res.get("frame_bermasalah_persen", 0.0))


def revise(name: str, window: str, output_dir: Path, work_root: Path, rig_file: Path, export_rig: Path,
           addon: Path, log=print) -> dict:
    t0, t1 = parse_window(window)
    out = output_dir / name
    anims = sorted(out.glob("ORNA_*.rbxanim"))
    data = out / "_data"
    if not anims:
        raise RevisiError(f"Emote '{name}' belum punya hasil untuk direvisi")
    if not (data / "motion.npz").exists():
        raise RevisiError("NO_DATA")
    old = _read_anim(anims[0])
    n = len(old["kfs"])
    f0, f1 = max(0, int(round(t0 * FPS))), min(n, int(round(t1 * FPS)) + 1)
    if f0 >= n - 1:
        raise RevisiError(f"Emote ini hanya {n / FPS:.1f} detik, detik {t0} di luar emote")
    a, b = max(0, f0 - CONTEXT), min(n, f1 + CONTEXT)
    fa, fb = max(a, f0 - FADE), min(b, f1 + FADE)          # hand-over ramps
    m = np.load(data / "motion.npz")
    work = work_root / name / "revisi"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    sub = {}
    for k in m.files:
        v = m[k]
        sub[k] = v[a:b] if (isinstance(v, np.ndarray) and v.ndim >= 1 and len(v) == len(m["W"])) else v
    sub["loop"] = np.array(False)
    np.savez_compressed(work / "motion.npz", **sub)
    log(f"Revisi {name}: detik {t0}-{t1} (frame {f0}-{f1 - 1} dari {n}), konteks {a}-{b - 1}")
    # run the variants two at a time
    names = list(VARIANTS)
    done = {}
    for i in range(0, len(names), 2):
        procs = {}
        for vn in names[i:i + 2]:
            vw = work / vn; vw.mkdir()
            args = [sys.executable, str(HERE / "retarget.py"), "--rig", str(rig_file), "--motion", str(work / "motion.npz"),
                    "--addon", str(addon), "--outdir", str(vw / "out"), "--workdir", str(vw), "--name", name,
                    "--export-rig", str(export_rig)]
            procs[vn] = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                         env={**os.environ, **VARIANTS[vn]})
        for vn, pr in procs.items():
            lg = pr.communicate()[0] or ""
            f = next(iter((work / vn / "out").glob("*.rbxanim")), None) if (work / vn / "out").exists() else None
            if pr.returncode != 0 or f is None:
                log(f"[{vn}] gagal\n{lg[-1500:]}"); continue
            sp = splice(old, _read_anim(f), a, fa if fa > a else f0, fb if fb < b else f1, b)
            cand = work / vn / "spliced.rbxanim"
            cand.write_bytes(zlib.compress(json.dumps(sp).encode()))
            res = rbxcheck.check(str(cand))
            done[vn] = (res, cand)
            log(f"[{vn}] frame bermasalah {res.get('frame_bermasalah_persen')}%")
    if not done:
        raise RevisiError("Semua varian revisi gagal, lihat log Actions")
    before = rbxcheck.check(str(anims[0]))
    best = min(done, key=lambda vn: (_window_problems(done[vn][0], f0, f1), names.index(vn)))
    res, cand = done[best]
    shutil.copy(cand, anims[0])
    log(f"dipilih: {best} | frame bermasalah {before.get('frame_bermasalah_persen')}% -> {res.get('frame_bermasalah_persen')}%")
    return {"detik": [t0, t1], "frame": [f0, f1 - 1], "dipilih": best,
            "frame_bermasalah_sebelum": before.get("frame_bermasalah_persen"),
            "frame_bermasalah_sesudah": res.get("frame_bermasalah_persen"),
            "varian": {k: v[0].get("frame_bermasalah_persen") for k, v in done.items()}}
