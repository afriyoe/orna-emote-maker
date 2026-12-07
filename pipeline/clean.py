"""Step 2: clean tracked pose and choose the emote segment.

- fills tracking gaps, fixes MediaPipe left/right swaps
- repairs fast turns/spins that the tracker cannot follow
- picks the segment (manual start or the most active window), max 9.9 s
- loop-blends the end back to the start, smooths, computes side-to-side root motion

Output (npz) holds only the chosen segment, already in Blender space
(character faces +Y, its left is -X, up is +Z).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import savgol_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import FPS, MAX_DURATION, load_settings, write_json  # noqa: E402

PAIRS = [(1, 4), (2, 5), (3, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 16), (17, 18), (19, 20),
         (21, 22), (23, 24), (25, 26), (27, 28), (29, 30), (31, 32)]
SWAP = np.arange(33)
for a, b in PAIRS:
    SWAP[a], SWAP[b] = b, a

LIMBS = [13, 14, 15, 16, 25, 26, 27, 28]  # elbows, wrists, knees, ankles
TORSO_LEN_RIG = 1.76                        # hip joint -> shoulder height on the R15 rig (studs)


def wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def fill_gaps(arr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    out = arr.copy()
    t = np.arange(len(valid))
    if valid.all():
        return out
    flat = out.reshape(len(valid), -1)
    for j in range(flat.shape[1]):
        flat[~valid, j] = np.interp(t[~valid], t[valid], flat[valid, j])
    return flat.reshape(arr.shape)


def to_blender(world: np.ndarray) -> np.ndarray:
    # MediaPipe world: x right (image), y down, z away from camera
    return np.stack([-world[..., 0], -world[..., 2], -world[..., 1]], axis=-1)


def fix_flips(W: np.ndarray, I: np.ndarray) -> int:
    flips = 0
    for i in range(1, len(W)):
        e0 = np.linalg.norm(W[i] - W[i - 1], axis=1).sum()
        e1 = np.linalg.norm(W[i][SWAP] - W[i - 1], axis=1).sum()
        if e1 < 0.6 * e0:
            W[i] = W[i][SWAP]; I[i] = I[i][SWAP]; flips += 1
    return flips


def yaw_of(P):
    v = P[..., 24, :] - P[..., 23, :]
    return np.arctan2(v[..., 1], v[..., 0])


def rotz(P, a):
    c, s = np.cos(a), np.sin(a)
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    return P @ R.T


def unwrap_yaw(W: np.ndarray, step_tol_deg: float = 35.0):
    """Continuous body yaw that never invents extra turns.

    Small frame-to-frame steps are trusted. Each run of untrusted frames (fast spin, mirrored
    reading) is bridged with the smallest rotation that agrees with the turning direction seen
    in the trusted frames around it, so a gap can add at most one turn.
    Returns (U, good) where good marks frames read reliably.
    """
    n = len(W)
    raw = yaw_of(W)
    hipw = np.linalg.norm((W[:, 24] - W[:, 23])[:, :2], axis=1)
    ok_frame = hipw > 0.05
    steps = np.zeros(n)
    steps[1:] = wrap(np.diff(raw))
    trusted = np.zeros(n, bool)
    trusted[1:] = (np.abs(steps[1:]) < np.radians(step_tol_deg)) & ok_frame[1:] & ok_frame[:-1]
    good = ok_frame.copy()
    i = 1
    while i < n:
        if trusted[i]:
            i += 1
            continue
        j = i
        while j < n and not trusted[j]:
            j += 1
        a, b = i - 1, min(j, n - 1)          # trusted anchor frames around the gap
        while b < n - 1 and not ok_frame[b]:
            b += 1
        base = wrap(raw[b] - raw[a])
        span = b - a
        # expected rotation over the gap = average trusted turning speed around it
        lo, hi = max(1, a - 8), min(n, b + 9)
        tr = trusted[lo:hi]
        rate = steps[lo:hi][tr].mean() if tr.any() else 0.0
        expected = rate * span
        cands = [base + k * 2 * np.pi for k in (-1, 0, 1)]
        cands = [c for c in cands if abs(c) / max(span, 1) <= np.radians(40)] or [base]
        total = min(cands, key=lambda c: abs(c - expected))
        steps[a + 1:b + 1] = total / span if span else 0.0
        good[a + 1:b] = False
        i = b + 1
    U = raw[0] + np.cumsum(np.concatenate([[0.0], steps[1:]]))
    return U, good


def repair_turns(W: np.ndarray, depthf: np.ndarray, base_depth: float) -> list[dict]:
    """Rebuild unreadable frames inside fast turns with a clean body rotation."""
    U, good = unwrap_yaw(W)
    bad = np.flatnonzero(~good)
    info = []
    if len(bad):
        runs, a = [], bad[0]
        for i, j in zip(bad, bad[1:].tolist() + [None]):
            if j is None or j != i + 1:
                runs.append((a, i)); a = j
        for r0, r1 in runs:
            a = r0 - 1; b = r1 + 1
            if a < 0 or b >= len(W):
                continue
            ya, yb = U[a], U[b]
            L0, L1 = rotz(W[a], -yaw_of(W[a])), rotz(W[b], -yaw_of(W[b]))
            for i in range(a + 1, b):
                u = (i - a) / (b - a)
                W[i] = rotz(L0 * (1 - u) + L1 * u, ya + (yb - ya) * u)
                depthf[i] = 1.0
    # find turns: runs where the (smoothed) body yaw changes faster than 5 deg/frame
    Uf = np.interp(np.arange(len(U)), np.flatnonzero(good), U[good])
    dU = np.gradient(savgol_filter(Uf, 7, 2) if len(Uf) > 7 else Uf)
    active = np.abs(dU) > np.radians(5)
    runs, i = [], 0
    while i < len(active):
        if active[i]:
            j = i
            while j + 1 < len(active) and (active[j + 1] or (j + 4 < len(active) and active[j + 2:j + 5].any())):
                j += 1
            runs.append((i, j)); i = j + 1
        else:
            i += 1
    for r0, r1 in runs:
        r0 = max(0, r0 - 2); r1 = min(len(Uf) - 1, r1 + 2)
        deg = float(np.degrees(Uf[r1] - Uf[r0]))
        if abs(deg) > 150:
            info.append({"start_s": round(r0 / FPS, 2), "end_s": round(r1 / FPS, 2),
                         "turn_deg": int(round(deg)), "spin": bool(abs(deg) > 300)})
            depthf[r0:r1 + 1] = 1.0
    merged: list[dict] = []
    for t in info:
        if merged and t["start_s"] - merged[-1]["end_s"] < 0.3 and np.sign(t["turn_deg"]) == np.sign(merged[-1]["turn_deg"]):
            m = merged[-1]
            m["end_s"] = t["end_s"]; m["turn_deg"] += t["turn_deg"]; m["spin"] = abs(m["turn_deg"]) > 300
        else:
            merged.append(dict(t))
    for t in merged:
        if not t["spin"]:
            continue
        a = int(round(t["start_s"] * FPS)); b = min(len(W) - 1, int(round(t["end_s"] * FPS)))
        L0, L1 = rotz(W[a], -Uf[a]), rotz(W[b], -Uf[b])
        for i in range(a + 1, b):
            u = (i - a) / (b - a); u = u * u * (3 - 2 * u)
            W[i] = rotz(L0 * (1 - u) + L1 * u, Uf[i])
    return merged


def choose_segment(W: np.ndarray, start, dur: float) -> tuple[int, int, str]:
    n = len(W)
    seg_len = int(round(min(dur, MAX_DURATION) * FPS))
    if n < FPS:
        raise RuntimeError("Video terlalu pendek (kurang dari 1 detik).")
    if seg_len >= n:
        return 0, n - 1, "seluruh video (lebih pendek dari durasi)"
    if start == "auto":
        speed = np.zeros(n)
        speed[1:] = np.linalg.norm(np.diff(W[:, LIMBS], axis=0), axis=2).sum(axis=1)
        speed = np.minimum(speed, np.percentile(speed, 98))  # ignore tracking spikes
        csum = np.concatenate([[0], np.cumsum(speed)])
        best, best_s = 0, -1.0
        for s in range(0, n - seg_len + 1, 3):
            e = csum[s + seg_len] - csum[s]
            if e > best_s:
                best, best_s = s, e
        return best, best + seg_len - 1, "otomatis (bagian paling aktif)"
    s = int(round(float(start) * FPS))
    if s >= n - FPS:
        raise RuntimeError(f"Detik mulai {start} terlalu dekat dengan akhir video ({n / FPS:.1f} detik).")
    e = min(n - 1, s + seg_len - 1)
    return s, e, "manual"


def loop_blend(arr: np.ndarray, c0: int, c1: int, target) -> None:
    n = min(int(round(0.45 * FPS)), (c1 - c0) // 4)
    for k in range(n):
        i = c1 - n + 1 + k
        u = (k + 1) / n; u = u * u * (3 - 2 * u)
        arr[i] = arr[i] * (1 - u) + target * u


def run(pose_npz: Path, video: Path, out_npz: Path, overrides: dict | None = None) -> dict:
    st = load_settings(video, overrides)
    d = np.load(pose_npz)
    valid = d["valid"]; Wd, Hd = int(d["width"]), int(d["height"])
    W = to_blender(fill_gaps(d["world"], valid))
    I = fill_gaps(d["img"], valid)
    flips = fix_flips(W, I)
    depthf = np.full(len(W), st.kedalaman)
    turns = repair_turns(W, depthf, st.kedalaman)

    c0, c1, mode = choose_segment(W, st.mulai, st.durasi)
    if st.loop:
        loop_blend(W, c0, c1, W[c0].copy())

    win = 9 if len(W) > 9 else (len(W) // 2) * 2 - 1
    if win >= 5:
        W = savgol_filter(W, win, 2, axis=0)
        I = savgol_filter(I, win, 2, axis=0)
    depthf = np.convolve(np.pad(depthf, 4, mode="edge"), np.ones(9) / 9, mode="valid")

    hip = (I[:, 23, :2] + I[:, 24, :2]) / 2
    sh = (I[:, 11, :2] + I[:, 12, :2]) / 2
    torso_px = np.median(np.hypot((sh[:, 0] - hip[:, 0]) * Wd, (sh[:, 1] - hip[:, 1]) * Hd))
    scale = TORSO_LEN_RIG / max(torso_px, 1.0)
    rootx = -(hip[:, 0] - hip[c0, 0]) * Wd * scale  # image right = character's -X side
    if len(rootx) > 15:
        rootx = savgol_filter(rootx, 15, 2)
    rootx = rootx - rootx[c0]
    if st.loop:
        loop_blend(rootx, c0, c1, 0.0)
    rootx = np.clip(rootx * st.geser_badan, -2.0, 2.0)

    U2, g2 = unwrap_yaw(W)
    yaw = np.interp(np.arange(len(W)), np.flatnonzero(g2), U2[g2])
    seg = slice(c0, c1 + 1)
    np.savez_compressed(out_npz, W=W[seg], rootx=rootx[seg], depthf=depthf[seg], yaw=yaw[seg], loop=np.array(st.loop))
    meta = {
        "settings": {k: v for k, v in st.__dict__.items()},
        "segment": {"start_s": round(c0 / FPS, 2), "end_s": round((c1 + 1) / FPS, 2),
                    "frames": c1 - c0 + 1, "mode": mode},
        "video_seconds": round(len(W) / FPS, 2),
        "tracked_ratio": round(float(valid.mean()), 3),
        "orang_di_video": int(d["people"]) if "people" in d else None,
        "lr_swaps_fixed": flips,
        "turns_repaired": [t for t in turns if t["start_s"] < (c1 + 1) / FPS and t["end_s"] > c0 / FPS],
    }
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pose", type=Path)
    ap.add_argument("video", type=Path, help="original video path (for its .yml settings)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--meta", type=Path, required=True)
    ap.add_argument("--overrides", default="{}")
    a = ap.parse_args(argv)
    meta = run(a.pose, a.video, a.out, json.loads(a.overrides))
    write_json(a.meta, meta)
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
