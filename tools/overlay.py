"""Draw the tracked skeleton (pose.npz) over the video, to SEE what the pipeline read.
Usage: overlay.py work_dir/pose.npz video.mp4 out.jpg frame,frame,...  (or out.mp4 for a whole video)"""
import sys
import cv2
import numpy as np

BONES = [(11, 12, (255, 255, 255)), (11, 23, (255, 255, 255)), (12, 24, (255, 255, 255)), (23, 24, (255, 255, 255)),
         (11, 13, (0, 200, 0)), (13, 15, (0, 255, 0)), (12, 14, (0, 140, 255)), (14, 16, (0, 180, 255)),
         (23, 25, (0, 200, 0)), (25, 27, (0, 255, 0)), (24, 26, (0, 140, 255)), (26, 28, (0, 180, 255)),
         (27, 31, (0, 255, 0)), (28, 32, (0, 180, 255)), (15, 19, (0, 255, 0)), (16, 20, (0, 180, 255))]


def draw(img, I, ok):
    H, W = img.shape[:2]
    if not ok:
        cv2.putText(img, "TIDAK TERLACAK", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 255), 3)
        return img
    P = (I[:, :2] * [W, H]).astype(int)
    for a, b, c in BONES:
        th = 5 if min(I[a, 3], I[b, 3]) > 0.5 else 2
        cv2.line(img, tuple(P[a]), tuple(P[b]), c, th)
    for k in (0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28):
        cv2.circle(img, tuple(P[k]), 7, (0, 0, 255) if I[k, 3] < 0.5 else (255, 0, 255), -1)
    return img


def main(npz, video, out, frames=None):
    d = np.load(npz)
    img_lm, valid = d["img"], d["valid"]
    cap = cv2.VideoCapture(video)
    if out.endswith(".mp4"):
        W = int(cap.get(3)); H = int(cap.get(4))
        vw = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), 30, (W // 2, H // 2))
        t = 0
        while True:
            ok, f = cap.read()
            if not ok or t >= len(valid):
                break
            vw.write(cv2.resize(draw(f, img_lm[t], valid[t]), (W // 2, H // 2))); t += 1
        vw.release(); return
    tiles = []
    for t in frames:
        cap.set(cv2.CAP_PROP_POS_FRAMES, t); ok, f = cap.read()
        if not ok:
            continue
        f = draw(f, img_lm[t], valid[t])
        cv2.putText(f, str(t), (20, f.shape[0] - 30), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 0), 3)
        tiles.append(cv2.resize(f, (f.shape[1] * 560 // f.shape[0], 560)))
    cv2.imwrite(out, np.hstack(tiles))


if __name__ == "__main__":
    fr = [int(x) for x in sys.argv[4].split(",")] if len(sys.argv) > 4 else None
    main(sys.argv[1], sys.argv[2], sys.argv[3], fr)
