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


def track(video: Path, model: Path, rule: str, out: Path) -> dict:
    cap = cv2.VideoCapture(str(video))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    n_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    hx, hy, hgt = pick_initial(video, model, rule)
    # crop width follows the person: ~0.62x their height (in px), at least 35% of frame width
    crop_w = int(min(W, max(0.35 * W, 0.62 * hgt * H)))
    lm = _landmarker(model, vision.RunningMode.VIDEO, 2)
    world, imgl, valid = [], [], []
    prev = np.array([hx, hy]); lost = 0; i = 0
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                break
            cw = crop_w if lost < 15 else W  # widen the search after losing the person
            cx = int(prev[0] * W)
            x0 = int(min(max(0, cx - cw // 2), W - cw)); x1 = x0 + cw
            crop = np.ascontiguousarray(cv2.cvtColor(img[:, x0:x1], cv2.COLOR_BGR2RGB))
            res = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop), int(i * 1000 / FPS))
            sel = None
            for k, lms in enumerate(res.pose_landmarks):
                hip = np.array([((lms[23].x + lms[24].x) / 2 * cw + x0) / W, (lms[23].y + lms[24].y) / 2])
                d = np.linalg.norm(hip - prev)
                if d < (0.25 if lost < 15 else 0.6) and (sel is None or d < sel[2]):
                    sel = (k, hip, d)
            if sel is None:
                world.append(np.zeros((33, 3))); imgl.append(np.zeros((33, 4))); valid.append(False)
                lost += 1
            else:
                k, hip, _ = sel
                prev = hip; lost = 0
                pl = res.pose_landmarks[k]; wl = res.pose_world_landmarks[k]
                imgl.append(np.array([[(q.x * cw + x0) / W, q.y, q.z, q.visibility] for q in pl]))
                world.append(np.array([[q.x, q.y, q.z] for q in wl]))
                valid.append(True)
            i += 1
    finally:
        lm.close()
        cap.release()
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
