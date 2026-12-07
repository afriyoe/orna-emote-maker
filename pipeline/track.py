"""Step 1: normalise the video and track one person's 3D pose with MediaPipe.

Output (npz): world (N,33,3) metres hip-centred, img (N,33,4) normalised x,y,z,visibility,
valid (N,) bool, fps, width, height.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

FPS = 30


def normalise_video(src: Path, dst: Path) -> None:
    """Constant 30 fps, rotation applied, max 1280 px tall, no audio."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src),
           "-vf", f"fps={FPS},scale='if(gt(ih,1280),-2,iw)':'if(gt(ih,1280),1280,ih)'",
           "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not dst.exists():
        raise RuntimeError(f"Video tidak bisa dibaca/diubah oleh ffmpeg: {r.stderr.strip()[-400:]}")


def _landmarker(model: Path, mode, num_poses: int):
    opts = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model)),
        running_mode=mode, num_poses=num_poses,
        min_pose_detection_confidence=0.4, min_pose_presence_confidence=0.4,
        min_tracking_confidence=0.4)
    return vision.PoseLandmarker.create_from_options(opts)


def _bbox(lms) -> tuple[float, float, float, float]:
    xs = [p.x for p in lms]; ys = [p.y for p in lms]
    return min(xs), min(ys), max(xs), max(ys)


def pick_initial(video: Path, model: Path, rule: str, scan_frames: int = 45):
    """Scan the first frames with multi-person detection and choose the target person.

    Returns (hip_x, hip_y, height_norm) of the chosen person, normalised to the frame.
    """
    cap = cv2.VideoCapture(str(video))
    det = _landmarker(model, vision.RunningMode.IMAGE, 4)
    best = None
    try:
        for i in range(scan_frames):
            ok, img = cap.read()
            if not ok:
                break
            if i % 3:
                continue
            res = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                      data=np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))))
            cands = []
            for lms in res.pose_landmarks:
                x0, y0, x1, y1 = _bbox(lms)
                hip = ((lms[23].x + lms[24].x) / 2, (lms[23].y + lms[24].y) / 2)
                cands.append((hip[0], hip[1], y1 - y0, (x1 - x0) * (y1 - y0)))
            if not cands:
                continue
            if len(cands) > 1 or best is None:
                if rule == "kanan":
                    c = max(cands, key=lambda c: c[0])
                elif rule == "kiri":
                    c = min(cands, key=lambda c: c[0])
                elif rule == "tengah":
                    c = min(cands, key=lambda c: abs(c[0] - 0.5))
                else:
                    c = max(cands, key=lambda c: c[3])
                best = (c[0], c[1], max(0.2, min(1.0, c[2])))
                if len(cands) > 1:
                    break  # a frame with several people gives the most reliable choice
    finally:
        det.close()
        cap.release()
    if best is None:
        raise RuntimeError("Tidak ada orang yang terdeteksi di awal video. Pastikan seluruh badan terlihat.")
    return best


def count_people(video: Path, model: Path, samples: int = 16) -> int:
    """How many people dance in the video: the most persons seen together in evenly spaced frames
    (a person must be seen in at least 2 sampled frames to count, so one false detection is ignored)."""
    cap = cv2.VideoCapture(str(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    det = _landmarker(model, vision.RunningMode.IMAGE, 6)
    counts = []
    try:
        for k in range(samples):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int((k + 0.5) * n / samples))
            ok, img = cap.read()
            if not ok:
                continue
            res = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                      data=np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))))
            big = [l for l in res.pose_landmarks if (_bbox(l)[3] - _bbox(l)[1]) > 0.25]  # ignore tiny background people
            counts.append(len(big))
    finally:
        det.close()
        cap.release()
    if not counts:
        return 1
    counts.sort(reverse=True)
    return max(1, counts[1] if len(counts) > 1 else counts[0])


SEGS = {"torso": None, "thigh": [(23, 25), (24, 26)], "shin": [(25, 27), (26, 28)], "arm": [(11, 13), (12, 14)]}


def _appearance(hsv, pts, vis, W, H):
    """Colour signature of one person: HSV histograms of torso, thighs, shins and upper arms."""
    feats = []
    r = max(3, int(0.012 * H))
    def patches(points):
        hs = []
        for x, y in points:
            xi, yi = int(x * W), int(y * H)
            if r <= xi < W - r and r <= yi < H - r:
                hs.append(hsv[yi - r:yi + r, xi - r:xi + r].reshape(-1, 3))
        return np.concatenate(hs) if hs else None
    for name, segs in SEGS.items():
        if name == "torso":
            ls, rs, lh, rh = pts[11], pts[12], pts[23], pts[24]
            P = [ls * (1 - u) * (1 - v) + rs * u * (1 - v) + lh * (1 - u) * v + rh * u * v
                 for u in (0.25, 0.5, 0.75) for v in (0.2, 0.45, 0.7)]
            ok = min(vis[11], vis[12], vis[23], vis[24]) > 0.3
        else:
            P = [pts[i] * (1 - t) + pts[j] * t for i, j in segs for t in (0.3, 0.5, 0.7)]
            ok = min(vis[i] for s_ in segs for i in s_) > 0.3
        px = patches(P) if ok else None
        if px is None or len(px) < 20:
            feats.append(None); continue
        h = cv2.calcHist([px.reshape(-1, 1, 3)], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256]).ravel()
        feats.append(h / (h.sum() + 1e-9))
    return feats


def _app_dist(f, tmpl):
    ds, ws = 0.0, 0.0
    for a, b, w in zip(f, tmpl, (1.0, 1.0, 0.8, 0.6)):
        if a is None or b is None:
            continue
        ds += w * np.sqrt(max(0.0, 1 - np.sum(np.sqrt(a * b)))); ws += w
    return ds / ws if ws else 0.5


def _detect_all(video: Path, model: Path):
    """Every person in every frame (full frame, independent detections)."""
    cap = cv2.VideoCapture(str(video))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    det = _landmarker(model, vision.RunningMode.IMAGE, 5)
    frames = []
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                break
            rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            res = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
            cands = []
            for pl, wl in zip(res.pose_landmarks, res.pose_world_landmarks):
                I = np.array([[q.x, q.y, q.z, q.visibility] for q in pl])
                if I[[11, 12, 23, 24], 3].min() < 0.2:
                    continue
                Wd = np.array([[q.x, q.y, q.z] for q in wl])
                sh = (I[11, :2] + I[12, :2]) / 2; hp = (I[23, :2] + I[24, :2]) / 2
                torso = max(np.linalg.norm((sh - hp) * [W / H, 1]), 0.03)
                cands.append({"img": I, "world": Wd, "hip": hp, "sh": sh, "torso": torso,
                              "app": _appearance(hsv, I[:, :2], I[:, 3], W, H)})
            frames.append(cands)
    finally:
        det.close(); cap.release()
    return frames, W, H


def _select_track(frames, W, H, start_hip, n_iter: int = 3, max_gap: int = 24):
    """Best path through the detections (shortest path over frames, gaps allowed but they remember the
    last position): smooth motion + same clothes colours as the chosen person."""
    n = len(frames); aspect = np.array([W / H, 1.0])
    def mean_app(lst):
        out = []
        for part in range(len(SEGS)):
            hs = [f[part] for f in lst if f[part] is not None]
            out.append(np.mean(hs, axis=0) if hs else None)
        return out
    seed = []
    for c in frames[:45]:
        if c:
            k = min(c, key=lambda q: np.linalg.norm((q["hip"] - start_hip) * aspect))
            if np.linalg.norm((k["hip"] - start_hip) * aspect) < 0.1:
                seed.append(k["app"])
    tmpl = mean_app(seed) if seed else None
    GAP = 0.8                      # cost per frame without the person
    def trans(p, c, k):
        d = (np.linalg.norm((c["hip"] - p["hip"]) * aspect) + np.linalg.norm((c["sh"] - p["sh"]) * aspect)) / 2
        d /= max(p["torso"], c["torso"]) * (1 + 0.08 * (k - 1))
        if d > 1.0:
            return None
        return 6.0 * d * d + 2.0 * abs(np.log(c["torso"] / p["torso"]))
    choice = [None] * n
    for _ in range(n_iter):
        # good colour match is a reward (negative), clearly different clothes a penalty
        un = [[(float(np.clip(6.0 * (_app_dist(c["app"], tmpl) - 0.45), -2, 3)) if tmpl else -1.0) for c in C] for C in frames]
        cost = [[np.inf] * len(C) for C in frames]; back = [[None] * len(C) for C in frames]
        for t in range(n):
            for j, c in enumerate(frames[t]):
                best, arg = np.inf, None
                if t < 45:                     # start: must be the chosen person
                    d0 = np.linalg.norm((c["hip"] - start_hip) * aspect)
                    if d0 < 0.12:
                        best = t * GAP + d0 * 20
                for k in range(1, min(max_gap, t) + 1):
                    for i, p in enumerate(frames[t - k]):
                        if cost[t - k][i] == np.inf:
                            continue
                        tc = trans(p, c, k)
                        if tc is None:
                            continue
                        v = cost[t - k][i] + (k - 1) * GAP + tc
                        if v < best:
                            best, arg = v, (t - k, i)
                cost[t][j] = best + un[t][j]; back[t][j] = arg
        end = min(((cost[t][j] + (n - 1 - t) * GAP, t, j) for t in range(n) for j in range(len(frames[t]))),
                  default=(np.inf, None, None))
        choice = [None] * n
        if end[1] is None or end[0] == np.inf:
            break
        node = (end[1], end[2])
        while node is not None:
            choice[node[0]] = node[1]; node = back[node[0]][node[1]]
        sel = [frames[t][choice[t]]["app"] for t in range(n) if choice[t] is not None]
        tmpl = mean_app(sel) if sel else tmpl
    return choice


def track(video: Path, model: Path, rule: str, out: Path) -> dict:
    cap = cv2.VideoCapture(str(video)); n_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cap.release()
    hx, hy, _ = pick_initial(video, model, rule)
    frames, W, H = _detect_all(video, model)
    choice = _select_track(frames, W, H, np.array([hx, hy]))
    world, imgl, valid = [], [], []
    for t, c in enumerate(choice):
        if c is None:
            world.append(np.zeros((33, 3))); imgl.append(np.zeros((33, 4))); valid.append(False)
        else:
            q = frames[t][c]; world.append(q["world"]); imgl.append(q["img"]); valid.append(True)
    valid = np.array(valid, bool)
    if len(valid) == 0:
        raise RuntimeError("Video kosong atau tidak bisa dibaca.")
    if valid.mean() < 0.5:
        raise RuntimeError(f"Orang hanya terlacak di {valid.mean():.0%} frame. Coba video yang badannya terlihat jelas.")
    people = count_people(video, model)
    np.savez_compressed(out, world=np.array(world), img=np.array(imgl), valid=valid,
                        fps=FPS, width=W, height=H, people=people)
    return {"frames": int(len(valid)), "tracked_ratio": float(valid.mean()), "width": W, "height": H,
            "frames_est": n_est, "people": people}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--person", default="terbesar")
    ap.add_argument("--workdir", type=Path, required=True)
    a = ap.parse_args(argv)
    a.workdir.mkdir(parents=True, exist_ok=True)
    norm = a.workdir / "normalized.mp4"
    normalise_video(a.video, norm)
    info = track(norm, a.model, a.person, a.workdir / "pose.npz")
    print(info)


if __name__ == "__main__":
    sys.exit(main())
