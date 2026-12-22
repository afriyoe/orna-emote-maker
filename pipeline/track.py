"""Step 1: normalise the video and track one person's 3D pose with MediaPipe.

Output (npz): world (N,33,3) metres hip-centred, img (N,33,4) normalised x,y,z,visibility,
valid (N,) bool, fps, width, height.
"""
from __future__ import annotations

import argparse
import os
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


def _landmarker(model: Path, mode, num_poses: int, masks: bool = False):
    opts = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model)),
        running_mode=mode, num_poses=num_poses, output_segmentation_masks=masks,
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
                if min(lms[k].visibility for k in (11, 12, 23, 24)) < 0.2:
                    continue
                if (lms[23].y + lms[24].y) / 2 < (lms[11].y + lms[12].y) / 2 + 0.02:
                    continue                      # upside-down skeleton = detection error
                x0, y0, x1, y1 = _bbox(lms)
                hip = ((lms[23].x + lms[24].x) / 2, (lms[23].y + lms[24].y) / 2)
                if any(abs(hip[0] - c[0]) < 0.06 and abs(hip[1] - c[1]) < 0.06 for c in cands):
                    continue                      # the same person detected twice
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
            hips = []
            for l in res.pose_landmarks:
                if (_bbox(l)[3] - _bbox(l)[1]) <= 0.25:          # ignore tiny background people
                    continue
                hx, hy = (l[23].x + l[24].x) / 2, (l[23].y + l[24].y) / 2
                if hy < (l[11].y + l[12].y) / 2 + 0.02:            # upside-down skeleton = error
                    continue
                if any(abs(hx - a) < 0.08 and abs(hy - b) < 0.08 for a, b in hips):
                    continue                                       # same person twice
                hips.append((hx, hy))
            counts.append(len(hips))
    finally:
        det.close()
        cap.release()
    if not counts:
        return 1
    counts.sort(reverse=True)
    return max(1, counts[1] if len(counts) > 1 else counts[0])


def _focus_x(rule: str):
    """'0.55' = follow the person standing at 55% of the picture width (crowded videos)."""
    try:
        x = float(rule)
    except ValueError:
        return None
    return x if 0.0 < x < 1.0 else None


FOCUS_HALF = 0.22      # half width of the strip searched around the chosen person (share of the width)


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


MIRROR = list(range(33))
for _a, _b in [(1, 4), (2, 5), (3, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 16), (17, 18), (19, 20),
               (21, 22), (23, 24), (25, 26), (27, 28), (29, 30), (31, 32)]:
    MIRROR[_a], MIRROR[_b] = _b, _a


def _parse(res, hsv, W, H, box=None, flip=False):
    """MediaPipe result (full frame or a crop, optionally mirrored) -> candidate people in full-frame coords."""
    out = []
    X0, Y0, cw, ch = box if box else (0, 0, W, H)
    segs = list(getattr(res, "segmentation_masks", None) or [])
    for k, (pl, wl) in enumerate(zip(res.pose_landmarks, res.pose_world_landmarks)):
        I = np.array([[q.x, q.y, q.z, q.visibility] for q in pl])
        Wd = np.array([[q.x, q.y, q.z] for q in wl])
        if flip:
            I[:, 0] = 1.0 - I[:, 0]; Wd[:, 0] = -Wd[:, 0]
            I = I[MIRROR]; Wd = Wd[MIRROR]
        I[:, 0] = (X0 + I[:, 0] * cw) / W; I[:, 1] = (Y0 + I[:, 1] * ch) / H; I[:, 2] *= cw / W
        if I[[11, 12, 23, 24], 3].min() < 0.2:
            continue
        sh = (I[11, :2] + I[12, :2]) / 2; hp = (I[23, :2] + I[24, :2]) / 2
        if hp[1] < sh[1] + 0.02:            # upside-down skeleton = detection error
            continue
        torso = max(np.linalg.norm((sh - hp) * [W / H, 1]), 0.03)
        mask = None
        if box is None and not flip and k < len(segs):
            try:      # this person's silhouette, 1/8 size (to tell their limbs from a neighbour's)
                mask = np.asarray(segs[k].numpy_view())[::MASK_STEP, ::MASK_STEP] > 0.5
            except Exception:  # noqa: BLE001
                mask = None
        out.append({"img": I, "world": Wd, "hip": hp, "sh": sh, "torso": torso,
                    "app": _appearance(hsv, I[:, :2], I[:, 3], W, H), "mask": mask})
    return out


def _level(q) -> bool:
    """Hips roughly level and shoulders apart: a skeleton not mixed up with the neighbour's body."""
    I = q["img"]
    return abs(I[23, 1] - I[24, 1]) < 0.3 * q["torso"] and abs(I[11, 0] - I[12, 0]) > 0.02


def _detect_all(video: Path, model: Path, focus=None):
    """Every person in every frame (full frame, independent detections). Skeletons with the hips above the
    shoulders are MediaPipe mistakes (blurred face, hair over the body) and are dropped. Frames left empty
    are tried again on a close crop around the last person seen, and mirrored: that often finds them."""
    cap = cv2.VideoCapture(str(video))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    det = _landmarker(model, vision.RunningMode.IMAGE, 5, masks=SEG_MASKS)
    frames = []
    last_box = None
    fx = focus

    try:
        while True:
            ok, img = cap.read()
            if not ok:
                break
            rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            cands = _parse(det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)), hsv, W, H)
            if focus is not None:
                # dancers shoulder to shoulder: the full picture often misses the chosen one, a strip
                # around them does not. Strip results replace the full-frame duplicates.
                X0 = int(max(0, fx - FOCUS_HALF) * W); X1 = int(min(1, fx + FOCUS_HALF) * W)
                near = []
                for flip in (False, True):
                    c = rgb[:, X0:X1]; c = np.ascontiguousarray(c[:, ::-1] if flip else c)
                    near = [q for q in _parse(det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=c)), hsv,
                                              W, H, (X0, 0, X1 - X0, H), flip) if abs(q["sh"][0] - fx) < 0.12] + near
                    if any(_level(q) for q in near):
                        break
                near = [q for q in near if _level(q)] or near
                cands = near + [q for q in cands if all(np.linalg.norm(q["hip"] - r["hip"]) > 0.05 for r in near)]
                if near:
                    q = min(near, key=lambda q: abs(q["sh"][0] - fx))
                    fx = 0.97 * fx + 0.03 * float(q["sh"][0])
            if not cands and last_box is not None:
                X0, Y0, X1, Y1 = last_box
                crop = rgb[Y0:Y1, X0:X1]
                for flip in (False, True):
                    c = np.ascontiguousarray(crop[:, ::-1] if flip else crop)
                    cands = _parse(det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=c)), hsv, W, H,
                                  (X0, Y0, X1 - X0, Y1 - Y0), flip)
                    if cands:
                        break
            if not cands:
                c = np.ascontiguousarray(rgb[:, ::-1])
                cands = _parse(det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=c)), hsv, W, H, None, True)
            if cands:
                I = max(cands, key=lambda q: q["torso"])["img"]
                x0, y0 = I[:, 0].min(), I[:, 1].min(); x1, y1 = I[:, 0].max(), I[:, 1].max()
                cx, cy = (x0 + x1) / 2 * W, (y0 + y1) / 2 * H
                s = max((x1 - x0) * W, (y1 - y0) * H) * 0.7
                last_box = (int(max(0, cx - s)), int(max(0, cy - s)), int(min(W, cx + s)), int(min(H, cy + s)))
            frames.append(cands)
    finally:
        det.close(); cap.release()
    return frames, W, H


def _box_of(c, W, H):
    I = c["img"]; m = I[:, 3] > 0.3
    if m.sum() < 6:
        m = np.ones(len(I), bool)
    x0, y0 = I[m, 0].min() * W, I[m, 1].min() * H; x1, y1 = I[m, 0].max() * W, I[m, 1].max() * H
    return np.array([x0, y0, x1, y1])


def _rescue_gaps(video: Path, model: Path, frames, choice, W, H) -> int:
    """The tracked person is sometimes simply not detected (a big dancer close to a low camera, people
    overlapping) while someone else is. For every frame where she is missing, look again around where she
    must be (box interpolated from the frames before/after), on a zoomed crop and mirrored."""
    n = len(frames)
    have = [t for t in range(n) if choice[t] is not None]
    if not have or len(have) == n:
        return 0
    boxes = {t: _box_of(frames[t][choice[t]], W, H) for t in have}
    gaps = [t for t in range(n) if choice[t] is None]
    det = _landmarker(model, vision.RunningMode.IMAGE, 2)
    cap = cv2.VideoCapture(str(video))
    found = 0
    hv = np.array(have)
    try:
        gi = 0
        for t in range(n):
            ok, img = cap.read()
            if not ok:
                break
            if gi >= len(gaps) or gaps[gi] != t:
                continue
            gi += 1
            i = np.searchsorted(hv, t)
            p = hv[i - 1] if i > 0 else None; q = hv[i] if i < len(hv) else None
            if p is None and q is None:
                continue
            if p is None or (q is not None and t - p > 60 and q - t < t - p):
                bx = boxes[q]
            elif q is None or q - t > 60:
                bx = boxes[p]
            else:
                w = (t - p) / max(q - p, 1); bx = boxes[p] * (1 - w) + boxes[q] * w
            cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
            size = max(bx[2] - bx[0], bx[3] - bx[1])
            rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            got = []
            for pad in (0.65, 0.9):
                s_ = size * pad
                X0, Y0 = int(max(0, cx - s_)), int(max(0, cy - s_)); X1, Y1 = int(min(W, cx + s_)), int(min(H, cy + s_))
                if X1 - X0 < 32 or Y1 - Y0 < 32:
                    continue
                crop = rgb[Y0:Y1, X0:X1]
                for flip in (False, True):
                    c = np.ascontiguousarray(crop[:, ::-1] if flip else crop)
                    cand = _parse(det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=c)), hsv, W, H,
                                  (X0, Y0, X1 - X0, Y1 - Y0), flip)
                    # must be where she is expected (hip near the predicted box centre)
                    for cd in cand:
                        hx, hy = cd["hip"][0] * W, cd["hip"][1] * H
                        if abs(hx - cx) < 0.35 * size and abs(hy - cy) < 0.35 * size:
                            got.append(cd)
                    if got:
                        break
                if got:
                    break
            if got:
                g = max(got, key=lambda c: c["torso"])
                g["rescued"] = True
                frames[t].append(g); found += 1
    finally:
        det.close(); cap.release()
    return found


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
        # Absolute colour penalty stays below the cost of skipping a frame (a dancer turning her back, hair
        # over the shirt, still beats "nobody"); the big penalty only applies when someone else in the same
        # frame matches the clothes better (that's when people get swapped).
        un = []
        for C in frames:
            if not tmpl:
                un.append([-1.0] * len(C)); continue
            ds = [_app_dist(c["app"], tmpl) for c in C]
            dmin = min(ds) if ds else 0.0
            un.append([float(np.clip(6.0 * (d - 0.45), -2, 0.6) + np.clip(5.0 * (d - dmin - 0.05), 0, 3)) for d in ds])
        cost = [[np.inf] * len(C) for C in frames]; back = [[None] * len(C) for C in frames]
        for t in range(n):
            for j, c in enumerate(frames[t]):
                best, arg = np.inf, None
                if t < 45:                     # start: must be the chosen person
                    d0 = np.linalg.norm((c["hip"] - start_hip) * aspect)
                    if d0 < 0.12 + 0.5 * c["torso"]:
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


RTM_URL = ("https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/"
           "rtmpose-x_simcc-body7_pt-body7_700e-384x288-71d7b7e9_20230629.zip")
SEG_MASKS = os.environ.get("ORNA_SEG_MASKS", "0") == "1"
MASK_STEP = 8
RTM_BODY_BOX = os.environ.get("ORNA_RTM_BODY_BOX", "0") == "1"
COCO2MP = {0: 0, 1: 2, 2: 5, 3: 7, 4: 8, 5: 11, 6: 12, 7: 13, 8: 14, 9: 15, 10: 16,
           11: 23, 12: 24, 13: 25, 14: 26, 15: 27, 16: 28}
FOLLOW = {15: (17, 19, 21), 16: (18, 20, 22), 27: (29, 31), 28: (30, 32)}


def _dilate(m, r=2):
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(m, dy, 0), dx, 1)
    return out


def refine_rtmpose(video: Path, imgl: list, valid: np.ndarray, W: int, H: int, rtm: Path | None,
                   own_m=None, oth_m=None) -> dict:
    """Second, more accurate 2D read of the tracked person (RTMPose-x, run on a box around her).
    MediaPipe often loses folded arms (a fist in front of the chest, wrist put on the elbow) and baggy
    sleeves; RTMPose reads those correctly. Joints it is sure about replace MediaPipe's 2D points
    (fingers/feet follow their wrist/ankle). The 3D limbs are rebuilt from these 2D points later."""
    try:
        from rtmlib import RTMPose
        src = str(rtm) if rtm and Path(rtm).is_file() else RTM_URL
        pose = RTMPose(src, model_input_size=(288, 384), backend="onnxruntime", device="cpu")
    except Exception as e:                      # noqa: BLE001 - optional accuracy step
        print(f"RTMPose tidak tersedia ({e}); pakai MediaPipe saja", flush=True)
        return {"rtmpose": False}
    cap = cv2.VideoCapture(str(video))
    fixed = used = masked = 0
    try:
        for t in range(len(imgl)):
            ok, img = cap.read()
            if not ok:
                break
            if not valid[t]:
                continue
            I = imgl[t]
            pts = I[:, :2] * [W, H]
            vis = I[:, 3] > 0.2
            if vis.sum() < 6:
                continue
            x0, y0 = pts[vis].min(0); x1, y1 = pts[vis].max(0)
            px, py = (x1 - x0) * 0.2 + 10, (y1 - y0) * 0.1 + 10
            box = [max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)]
            om = own_m[t] if own_m is not None and t < len(own_m) else None
            xm = oth_m[t] if oth_m is not None and t < len(oth_m) else None
            if RTM_BODY_BOX:
                # the box also covers where stretched arms can be (from the body size), not only MediaPipe's
                # arm points: when MediaPipe folds a stretched arm in, its own box cut the real arm off
                sh = (pts[11] + pts[12]) / 2; hp = (pts[23] + pts[24]) / 2
                tl = max(float(np.linalg.norm(sh - hp)), 10.0); cx = (sh[0] + hp[0]) / 2
                box = [max(0, min(box[0], cx - 1.5 * tl)), max(0, min(box[1], sh[1] - 1.3 * tl)),
                       min(W, max(box[2], cx + 1.5 * tl)), box[3]]
            k, sc = pose(img, bboxes=[box])
            if len(k) == 0:
                continue
            k, sc = np.asarray(k[0], float), np.asarray(sc[0], float)
            # same person? shoulders/hips must agree with MediaPipe
            torso = max(np.linalg.norm((pts[11] + pts[12]) / 2 - (pts[23] + pts[24]) / 2), 10.0)
            agree = np.mean([np.linalg.norm(k[c] - pts[m]) for c, m in ((5, 11), (6, 12), (11, 23), (12, 24))])
            if agree > 0.5 * torso:
                continue
            used += 1
            # silhouettes: a limb point lying on ANOTHER person and not on ours belongs to them
            reject = set()
            if om is not None and xm is not None:
                omd = _dilate(om, 2)
                for c in (7, 8, 9, 10, 13, 14, 15, 16):
                    yy = int(min(max(k[c][1], 0), H - 1)) // MASK_STEP; xx = int(min(max(k[c][0], 0), W - 1)) // MASK_STEP
                    yy = min(yy, om.shape[0] - 1); xx = min(xx, om.shape[1] - 1)
                    if xm[yy, xx] and not omd[yy, xx]:
                        reject.add(c)
                        if c in (7, 8):
                            reject.add(c + 2)      # elbow on someone else -> its wrist too
                        if c in (13, 14):
                            reject.add(c + 2)
                masked += len(reject)
            for c, m in COCO2MP.items():
                if sc[c] < 0.45 or c in reject:
                    continue
                new = k[c] / [W, H]
                d = new - I[m, :2]
                if np.linalg.norm(d * [W, H]) > 0.08 * torso:
                    fixed += 1
                I[m, :2] = new
                I[m, 3] = max(I[m, 3], min(1.0, float(sc[c])))
                for f in FOLLOW.get(m, ()):
                    I[f, :2] += d
    finally:
        cap.release()
    return {"rtmpose": True, "rtmpose_frames": used, "rtmpose_joints_fixed": fixed, "rtmpose_tolak_orang_lain": masked}


def _fix_jumps(frames, choice, W, H, win: int = 15):
    """A body cannot move half a torso between frames: where the chosen person suddenly sits far from
    the path around it (the tracker grabbed a neighbour for a few frames), take the candidate that is
    on the path, or leave the frame empty (filled from its neighbours later)."""
    n = len(choice)
    hip = np.full((n, 2), np.nan); tor = np.full(n, np.nan)
    for t, c in enumerate(choice):
        if c is not None:
            q = frames[t][c]; hip[t] = q["hip"] * [W / H, 1]; tor[t] = q["torso"]
    ok = ~np.isnan(hip[:, 0])
    if ok.sum() < win:
        return choice, 0
    tmed = float(np.nanmedian(tor))
    trend = np.full((n, 2), np.nan)
    for t in range(n):
        sl = slice(max(0, t - win), min(n, t + win + 1))
        h = hip[sl][ok[sl]]
        if len(h):
            trend[t] = np.median(h, axis=0)
    fixed = 0
    out = list(choice)
    for t in range(n):
        if not ok[t] or np.isnan(trend[t, 0]):
            continue
        if np.linalg.norm(hip[t] - trend[t]) <= 0.5 * tmed:
            continue
        best, bd = None, 0.35 * tmed
        for j, q in enumerate(frames[t]):
            d = float(np.linalg.norm(q["hip"] * [W / H, 1] - trend[t]))
            if d < bd:
                best, bd = j, d
        out[t] = best
        fixed += 1
    return out, fixed


def track(video: Path, model: Path, rule: str, out: Path, rtm: Path | None = None) -> dict:
    cap = cv2.VideoCapture(str(video)); n_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cap.release()
    focus = _focus_x(rule)
    if focus is None:
        hx, hy, _ = pick_initial(video, model, rule)
    frames, W, H = _detect_all(video, model, focus)
    if focus is not None:
        near = [q for C in frames[:45] for q in C if abs(q["sh"][0] - focus) < 0.12]
        if not near:
            raise RuntimeError(f"Tidak ada orang di posisi {focus:.0%} lebar gambar pada awal video.")
        hx, hy = np.median([q["hip"] for q in near], axis=0)
    choice = _select_track(frames, W, H, np.array([hx, hy]))
    for _ in range(2):                       # look again where the dancer went missing, then re-select
        if not _rescue_gaps(video, model, frames, choice, W, H):
            break
        choice = _select_track(frames, W, H, np.array([hx, hy]))
    choice, jumps = _fix_jumps(frames, choice, W, H)
    world, imgl, valid = [], [], []
    for t, c in enumerate(choice):
        if c is None:
            world.append(np.zeros((33, 3))); imgl.append(np.zeros((33, 4))); valid.append(False)
        else:
            q = frames[t][c]; world.append(q["world"]); imgl.append(q["img"]); valid.append(True)
    valid = np.array(valid, bool)
    own_m, oth_m = [], []
    for t, c in enumerate(choice):
        om = frames[t][c].get("mask") if c is not None else None
        others = [q.get("mask") for j, q in enumerate(frames[t]) if j != c and q.get("mask") is not None]
        own_m.append(om)
        oth_m.append(np.logical_or.reduce(others) if others else None)
    extra = refine_rtmpose(video, imgl, valid, W, H, rtm, own_m, oth_m) if valid.any() else {}
    if len(valid) == 0:
        raise RuntimeError("Video kosong atau tidak bisa dibaca.")
    if valid.mean() < 0.5:
        raise RuntimeError(f"Orang hanya terlacak di {valid.mean():.0%} frame. Coba video yang badannya terlihat jelas.")
    people = count_people(video, model)
    np.savez_compressed(out, world=np.array(world), img=np.array(imgl), valid=valid,
                        fps=FPS, width=W, height=H, people=people)
    return {"frames": int(len(valid)), "tracked_ratio": float(valid.mean()), "width": W, "height": H,
            "frames_est": n_est, "people": people, "lompatan_orang_diperbaiki": jumps, **extra}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--person", default="terbesar")
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--rtm", type=Path, default=Path(__file__).resolve().parent.parent / ".cache" / "rtmpose-x.onnx")
    a = ap.parse_args(argv)
    a.workdir.mkdir(parents=True, exist_ok=True)
    norm = a.workdir / "normalized.mp4"
    normalise_video(a.video, norm)
    info = track(norm, a.model, a.person, a.workdir / "pose.npz", a.rtm)
    print(info)


if __name__ == "__main__":
    sys.exit(main())
