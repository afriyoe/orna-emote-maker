"""Make a TikTok promo video (1080x1920) for an emote, in the style:

    NEW EMOTE / <judul>
    [ logo | Nama toko / By ... ]
    [ video asli ]  [ screenshot produk 1..4 ]
    [ 3 karakter ORNA menari: depan, sudut belakang, depan ]

Inputs
  output/<name>/meta.json + ORNA_<name>.blend      (made by run.py)
  brand/brand.yml (+ brand/logo.png|jpg|webp)       nama toko, by, username
  promo/<name>/promo.yml (+ produk_*.png|jpg|webp)  judul, audio, ulang
Output
  output/<name>/promo_tiktok.mp4  (+ meta.json "promo")
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import OUTPUT_DIR, ROOT, write_json  # noqa: E402

W, H = 1080, 1920
FPS = 30
S = W / 576                      # layout is designed on a 576x1024 grid (like the reference)
FONT_DIR = ROOT / "assets" / "fonts"
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
HERE = Path(__file__).resolve().parent


class PromoError(RuntimeError):
    pass


def px(v: float) -> int:
    return int(round(v * S))


def font(kind: str, size: float):
    if kind == "slab":
        return ImageFont.truetype(str(FONT_DIR / "AlfaSlabOne-Regular.ttf"), px(size))
    f = ImageFont.truetype(str(FONT_DIR / "Inter.ttf"), px(size))
    try:
        f.set_variation_by_name({"bold": "Bold", "semibold": "SemiBold", "regular": "Regular"}.get(kind, "Regular"))
    except (OSError, ValueError):
        pass
    return f


def read_yaml(p: Path) -> dict:
    if not p.exists():
        return {}
    try:
        d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise PromoError(f"{p.name} tidak valid: {e}") from e
    return d if isinstance(d, dict) else {}


def find_image(folder: Path, stem: str) -> Path | None:
    for ext in IMG_EXTS:
        for cand in (folder / f"{stem}{ext}", folder / f"{stem}{ext.upper()}"):
            if cand.exists():
                return cand
    return None


def fit_text(draw, text, kind, size, max_w, min_size=10):
    s = size
    while s > min_size:
        f = font(kind, s)
        if draw.textlength(text, font=f) <= max_w:
            return f, text
        s -= 1
    f = font(kind, min_size)
    while text and draw.textlength(text + "…", font=f) > max_w:
        text = text[:-1]
    return f, text + "…"


def outlined(draw, xy, text, f, fill="white", stroke=None, anchor="mm"):
    draw.text(xy, text, font=f, fill=fill, anchor=anchor,
              stroke_width=stroke if stroke is not None else max(2, px(2.2)), stroke_fill="black")


def rounded_image(img: Image.Image, size: tuple[int, int], radius: int, cover=True) -> Image.Image:
    img = img.convert("RGBA")
    img = ImageOps.fit(img, size, Image.LANCZOS) if cover else ImageOps.contain(img, size, Image.LANCZOS)
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    canvas.paste(img, ((size[0] - img.width) // 2, (size[1] - img.height) // 2))
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=radius, fill=255)
    canvas.putalpha(Image.composite(canvas.getchannel("A"), Image.new("L", size, 0), mask))
    return canvas


# ---------------------------------------------------------------- static layer
VIDEO_BOX = (px(87), px(292), px(159), px(283))          # x, y, w, h of the original video
PRODUCT_AREA = (px(262), px(312), px(210), px(270))       # x, y, w, h for screenshots
DANCER_BOX = (px(0), px(560), W, px(360))                 # dancers band


def product_slots(n: int):
    x, y, w, h = PRODUCT_AREA
    g = px(6)
    if n == 1:
        return [(x, y, w, h)]
    if n == 2:
        cw = (w - g) // 2
        return [(x, y + h // 6, cw, h * 2 // 3), (x + cw + g, y + h // 6, cw, h * 2 // 3)]
    cw, ch = (w - g) // 2, (h - g) // 2
    slots = [(x, y, cw, ch), (x + cw + g, y, cw, ch)]
    if n == 3:
        slots.append((x + (w - cw) // 2, y + ch + g, cw, ch))
    else:
        slots += [(x, y + ch + g, cw, ch), (x + cw + g, y + ch + g, cw, ch)]
    return slots


def build_static(brand: dict, promo: dict, logo: Path | None, products: list[Path], out: Path):
    im = Image.new("RGBA", (W, H), (10, 10, 11, 255))
    d = ImageDraw.Draw(im)
    step = px(64)
    for gx in range(0, W + 1, step):
        d.line([(gx, 0), (gx, H)], fill=(40, 40, 42), width=max(1, px(1)))
    for gy in range(0, H + 1, step):
        d.line([(0, gy), (W, gy)], fill=(40, 40, 42), width=max(1, px(1)))
    # title
    t1 = str(promo.get("judul_atas") or "NEW EMOTE").upper()
    t2 = str(promo.get("judul") or "").strip()
    f1, t1 = fit_text(d, t1, "slab", 40, px(500))
    outlined(d, (W // 2, px(150)), t1, f1, stroke=px(3))
    if t2:
        f2, t2 = fit_text(d, t2, "slab", 30, px(520), 16)
        outlined(d, (W // 2, px(189)), t2, f2, stroke=px(2.5))
    # store card
    cx, cy, cw, ch = px(108), px(208), px(360), px(98)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([cx + px(3), cy + px(4), cx + cw + px(3), cy + ch + px(4)], radius=px(9), fill=(0, 0, 0, 140))
    im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(px(4))))
    d.rounded_rectangle([cx, cy, cx + cw, cy + ch], radius=px(9), fill=(255, 255, 255, 255))
    lx, ly, ls = cx + px(4), cy + px(4), ch - px(8)
    if logo:
        try:
            im.alpha_composite(rounded_image(Image.open(logo), (ls, ls), px(6)), (lx, ly))
        except OSError as e:
            raise PromoError(f"Logo tidak bisa dibuka: {e}") from e
    else:
        d.rounded_rectangle([lx, ly, lx + ls, ly + ls], radius=px(6), fill=(255, 122, 26, 255))
        fl, _ = fit_text(d, "ORNA", "bold", 22, ls - px(8))
        d.text((lx + ls // 2, ly + ls // 2), "ORNA", font=fl, fill="white", anchor="mm")
    tx = lx + ls + px(10)
    name = str(brand.get("nama_toko") or "ORNA KUY").upper()
    fn, name = fit_text(d, name, "bold", 18, cx + cw - tx - px(10))
    d.text((tx, cy + px(42)), name, font=fn, fill=(17, 17, 17), anchor="ls")
    by = str(brand.get("by") or "").strip()
    if by:
        fb, by = fit_text(d, f"By {by}", "regular", 12, cx + cw - tx - px(10))
        d.text((tx, cy + px(62)), by, font=fb, fill=(90, 90, 96), anchor="ls")
    # product screenshots
    for p, (sx, sy, sw, sh) in zip(products[:4], product_slots(min(4, len(products)))):
        try:
            img = Image.open(p)
        except OSError as e:
            raise PromoError(f"Screenshot {p.name} tidak bisa dibuka: {e}") from e
        d.rounded_rectangle([sx, sy, sx + sw, sy + sh], radius=px(5), fill=(30, 30, 33, 255))
        tile = rounded_image(img, (sw - px(4), sh - px(4)), px(4), cover=False)
        im.alpha_composite(tile, (sx + px(2), sy + px(2)))
    # placeholder frame behind the original video (video is overlaid by ffmpeg)
    vx, vy, vw, vh = VIDEO_BOX
    d.rectangle([vx - px(1), vy - px(1), vx + vw + px(1), vy + vh + px(1)], fill=(0, 0, 0, 255))
    user = str(brand.get("username") or "").strip().lstrip("@")
    if user:
        fu = font("bold", 14)
        outlined(d, (W // 2, H - px(70)), "@" + user, fu, stroke=px(1.5))
    im.convert("RGB").save(out)


# ---------------------------------------------------------------- render dancers
# dancer layouts by count: camera angle (0 = front), x-centre on the 576 grid, draw order (z)
LAYOUTS = {
    1: [{"angle": 0, "cx": 288, "z": 0}],
    2: [{"angle": 0, "cx": 200, "z": 0}, {"angle": 0, "cx": 376, "z": 1}],
    3: [{"angle": 155, "cx": 288, "z": 0}, {"angle": 0, "cx": 190, "z": 1}, {"angle": 0, "cx": 395, "z": 2}],
    4: [{"angle": 155, "cx": 236, "z": 0}, {"angle": 155, "cx": 340, "z": 1},
        {"angle": 0, "cx": 132, "z": 2}, {"angle": 0, "cx": 444, "z": 3}],
}
MAX_DANCERS = max(LAYOUTS)
DANCER_W, DANCER_H = px(250), px(330)


def render_view(blend: Path, angle: float, outdir: Path):
    outdir.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, str(HERE / "render_frames.py"), str(blend), str(outdir),
                        "--width", str(DANCER_W), "--height", str(DANCER_H), "--angle", str(angle),
                        "--transparent", "--tight"], capture_output=True, text=True, timeout=3600)
    if r.returncode != 0 or not list(outdir.glob("r_*.png")):
        raise PromoError("Render karakter gagal: " + (r.stderr or r.stdout)[-300:])


def compose(static: Path, video: Path, seg: dict, views: dict[float, Path], out: Path, audio: bool, loops: int,
            dancers: list[dict]):
    n = int(seg["frames"]); dur = n / FPS
    vx, vy, vw, vh = VIDEO_BOX
    total = dur * loops
    inputs = ["-loop", "1", "-framerate", str(FPS), "-i", str(static),
              "-stream_loop", str(loops - 1), "-ss", f"{seg['start_s']:.3f}", "-t", f"{dur:.3f}", "-i", str(video)]
    order = sorted(range(len(dancers)), key=lambda i: dancers[i]["z"])
    for i in order:
        inputs += ["-stream_loop", str(loops - 1), "-framerate", str(FPS), "-start_number", "1",
                   "-i", str(views[dancers[i]["angle"]] / "r_%04d.png")]
    f = [f"[1:v]fps={FPS},scale={vw}:{vh}:force_original_aspect_ratio=increase,crop={vw}:{vh},setsar=1[vid]",
         f"[0:v][vid]overlay={vx}:{vy}:shortest=0[b0]"]
    last = "b0"
    dy = DANCER_BOX[1] + (DANCER_BOX[3] - DANCER_H) // 2
    for k, i in enumerate(order):
        x = px(dancers[i]["cx"]) - DANCER_W // 2
        f.append(f"[{2 + k}:v]format=rgba[d{k}]")
        f.append(f"[{last}][d{k}]overlay={x}:{dy}:eof_action=repeat[b{k + 1}]")
        last = f"b{k + 1}"
    f.append(f"[{last}]format=yuv420p[outv]")
    cmd = ["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(f), "-map", "[outv]"]
    if audio:
        cmd += ["-map", "1:a?", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-t", f"{total:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-movflags", "+faststart", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0 or not out.exists():
        raise PromoError("Gagal menyusun video promo: " + r.stderr[-400:])


def count_people_safe(video: Path) -> int | None:
    model = ROOT / ".cache" / "pose_landmarker_heavy.task"
    if not model.exists():
        return None
    try:
        from track import count_people
        return count_people(video, model)
    except Exception as e:  # counting is best-effort
        print("Gagal menghitung orang di video:", e)
        return None


def make_promo(name: str, work: Path) -> dict:
    outdir = OUTPUT_DIR / name
    meta_p = outdir / "meta.json"
    if not meta_p.exists():
        raise PromoError(f"Emote '{name}' belum ada. Buat emote-nya dulu.")
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    if meta.get("status") != "ok":
        raise PromoError(f"Emote '{name}' gagal dibuat, jadi video promo tidak bisa dibuat.")
    blend = outdir / f"ORNA_{name}.blend"
    video = ROOT / meta.get("video", "")
    if not blend.exists() or not video.exists():
        raise PromoError("File .blend atau video sumber tidak ditemukan.")
    brand = read_yaml(ROOT / "brand" / "brand.yml")
    pdir = ROOT / "promo" / name
    promo = read_yaml(pdir / "promo.yml")
    promo.setdefault("judul", name.replace("_", " ").title())
    logo = find_image(ROOT / "brand", "logo")
    products = sorted(p for p in pdir.glob("*") if p.suffix.lower() in IMG_EXTS) if pdir.exists() else []
    audio = str(promo.get("audio", True)).lower() not in ("false", "0", "tidak", "no")
    people = meta.get("orang_di_video")
    if not people:  # emotes made before people counting existed
        people = count_people_safe(video)
        if people:
            meta["orang_di_video"] = people
    max_n = max(1, min(MAX_DANCERS, int(people or 1)))
    try:
        wanted = int(promo.get("jumlah_karakter", 1) or 1)
    except (TypeError, ValueError):
        wanted = 1
    n_dancers = max(1, min(wanted, max_n))
    dancers = LAYOUTS[n_dancers]
    loops = max(1, min(3, int(promo.get("ulang", 1) or 1)))
    work.mkdir(parents=True, exist_ok=True)
    static = work / "static.png"
    build_static(brand, promo, logo, products, static)
    views = {}
    for ang in sorted({d["angle"] for d in dancers}):
        views[ang] = work / f"view_{int(ang)}"
        if views[ang].exists():
            shutil.rmtree(views[ang])
        render_view(blend, ang, views[ang])
    out = outdir / "promo_tiktok.mp4"
    compose(static, video, meta["segment"], views, out, audio, loops, dancers)
    thumb = outdir / "promo_cover.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1.5", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(thumb)])
    meta["promo"] = {"file": out.name, "cover": thumb.name if thumb.exists() else None,
                     "created": dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).strftime("%Y-%m-%d %H:%M WIB"),
                     "produk": len(products), "audio": audio, "judul": promo.get("judul"),
                     "karakter": n_dancers, "karakter_maks": max_n}
    write_json(meta_p, meta)
    return meta["promo"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--list", type=Path)
    a = ap.parse_args(argv)
    names = list(a.names)
    if a.list and a.list.exists():
        names += [l.strip() for l in a.list.read_text(encoding="utf-8").splitlines() if l.strip()]
    failed = 0
    for n in names:
        print(f"=== Video promo: {n} ===", flush=True)
        try:
            info = make_promo(n, ROOT / ".work" / f"promo_{n}")
            print("OK", info)
        except PromoError as e:
            failed += 1
            print(f"::error::Promo {n}: {e}")
            mp = OUTPUT_DIR / n / "meta.json"
            if mp.exists():
                m = json.loads(mp.read_text(encoding="utf-8"))
                m["promo"] = {"error": str(e)}
                write_json(mp, m)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
