"""Step 4: side-by-side preview video + GIF (reference vs rig).

Tries a real Blender Workbench render; if that fails (no GPU/EGL), draws a stick-figure
preview from the validated joint positions so a preview always exists.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

FPS = 30
W, H = 360, 640


def render_blender(blend: Path, frames_dir: Path, n: int) -> bool:
    script = Path(__file__).resolve().parent / "render_frames.py"
    r = subprocess.run([sys.executable, str(script), str(blend), str(frames_dir)],
                       capture_output=True, text=True, timeout=1800)
    ok = r.returncode == 0 and len(list(frames_dir.glob("r_*.png"))) >= n
    if not ok:
        print("Blender render gagal, pakai preview garis.\n", r.stdout[-800:], r.stderr[-800:])
    return ok


def render_sticks(joints_npz: Path, frames_dir: Path) -> None:
    d = np.load(joints_npz)
    pos, names = d["pos"], list(d["names"])
    heads, tails = pos[:, :, :3], pos[:, :, 3:]
    # front view: camera at +Y looking -Y -> screen x = -X, screen y = -Z
    xs = -np.concatenate([heads[..., 0], tails[..., 0]]).ravel()
    zs = np.concatenate([heads[..., 2], tails[..., 2]]).ravel()
    cx, scale = 0.0, H * 0.8 / max(6.0, zs.max() - min(0.0, zs.min()))
    for f in range(len(pos)):
        im = Image.new("RGB", (W, H), (24, 24, 28)); dr = ImageDraw.Draw(im)
        dr.line([(0, H * 0.9), (W, H * 0.9)], fill=(70, 70, 80), width=2)
        for j, n in enumerate(names):
            a = (W / 2 + (-heads[f, j, 0] - cx) * scale, H * 0.9 - heads[f, j, 2] * scale)
            b = (W / 2 + (-tails[f, j, 0] - cx) * scale, H * 0.9 - tails[f, j, 2] * scale)
            width = 16 if "Torso" in n else 11
            dr.line([a, b], fill=(230, 120, 40) if "Left" in n else (90, 160, 240), width=width)
            if n == "Head":
                dr.ellipse([a[0] - 14, a[1] - 34, a[0] + 14, a[1] - 6], fill=(220, 220, 220))
        im.save(frames_dir / f"r_{f + 1:04d}.png")


def make_videos(src_video: Path, start_s: float, frames_dir: Path, out_mp4: Path, out_gif: Path, n: int):
    dur = n / FPS
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{start_s:.3f}", "-t", f"{dur:.3f}", "-i", str(src_video),
           "-framerate", str(FPS), "-start_number", "1", "-i", str(frames_dir / "r_%04d.png"),
           "-filter_complex",
           f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1[a];"
           f"[1:v]scale={W}:{H},setsar=1[b];[a][b]hstack=inputs=2,format=yuv420p",
           "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-movflags", "+faststart",
           "-frames:v", str(n), str(out_mp4)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Gagal membuat video preview: {r.stderr[-400:]}")
    gif = ["ffmpeg", "-v", "error", "-y", "-i", str(out_mp4), "-vf",
           "fps=12,scale=360:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=96[p];[s1][p]paletteuse=dither=bayer",
           str(out_gif)]
    r = subprocess.run(gif, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Gagal membuat GIF preview: {r.stderr[-400:]}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", type=Path, required=True)
    ap.add_argument("--joints", type=Path, required=True)
    ap.add_argument("--video", type=Path, required=True, help="normalised 30 fps video")
    ap.add_argument("--start", type=float, required=True)
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--mp4", type=Path, required=True)
    ap.add_argument("--gif", type=Path, required=True)
    a = ap.parse_args(argv)
    fdir = a.workdir / "frames"; fdir.mkdir(parents=True, exist_ok=True)
    mode = "blender"
    if not render_blender(a.blend, fdir, a.frames):
        for p in fdir.glob("r_*.png"):
            p.unlink()
        render_sticks(a.joints, fdir); mode = "garis"
    make_videos(a.video, a.start, fdir, a.mp4, a.gif, a.frames)
    print("preview", mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
