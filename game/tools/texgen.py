"""Tekstur prosedural realistis untuk Garasi Malam ORNA (tanpa gambar berhak cipta):
beton bekisting bernoda, aspal, pilar bergaris bahaya, dan dinding grafiti buatan sendiri.
Keluaran: /tmp/gw/tex/*.png (color, rough, normal)."""
import numpy as np, math, os, random
from PIL import Image, ImageDraw, ImageFont, ImageFilter

OUT = "/tmp/gw/tex"
FONTS = "/tmp/gw/fonts"
os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(7)
random.seed(7)


def noise(h, w, scale, octaves=5, seed=0, persist=0.5):
    r = np.random.default_rng(seed)
    out = np.zeros((h, w), np.float32)
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        s = max(1, int(scale / (2 ** o)))
        gh, gw = h // s + 2, w // s + 2
        g = r.random((gh, gw)).astype(np.float32)
        img = Image.fromarray((g * 255).astype(np.uint8)).resize((gw * s, gh * s), Image.BICUBIC)
        a = np.asarray(img, np.float32)[:h, :w] / 255.0
        out += a * amp
        tot += amp
        amp *= persist
    return out / tot


def tileable(a):
    """buat bisa diulang tanpa sambungan (campur dengan versi tergeser)."""
    h, w = a.shape[:2]
    sh = np.roll(np.roll(a, h // 2, 0), w // 2, 1)
    y = np.abs(np.linspace(-1, 1, h))[:, None]
    x = np.abs(np.linspace(-1, 1, w))[None, :]
    m = np.clip(np.maximum(x, y) * 1.6 - 0.6, 0, 1)
    if a.ndim == 3:
        m = m[..., None]
    return a * (1 - m) + sh * m


def normal_from_height(hgt, strength=4.0):
    gy, gx = np.gradient(hgt.astype(np.float32))
    nx, ny, nz = -gx * strength, gy * strength, np.ones_like(hgt)
    l = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
    n = np.stack([nx / l, ny / l, nz / l], -1)
    return ((n * 0.5 + 0.5) * 255).astype(np.uint8)


def save(name, arr):
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(f"{OUT}/{name}.png")


def to8(a):
    return np.clip(a * 255, 0, 255)


S = 1024

# ---------------------------------------------------------------- beton
def concrete(seed, base=(0.30, 0.29, 0.30), streaks=True, panel=True, size=S):
    n1 = noise(size, size, 160, 6, seed)
    n2 = noise(size, size, 18, 3, seed + 1)
    pores = (rng.random((size, size)) > 0.9965).astype(np.float32)
    pores = np.asarray(Image.fromarray((pores * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)), np.float32) / 255
    v = 0.78 + 0.28 * (n1 - 0.5) + 0.10 * (n2 - 0.5) - 0.35 * pores
    if streaks:   # rembesan air vertikal
        cols = noise(1, size, 9, 3, seed + 2)[0]
        mask = np.clip((cols - 0.55) * 4, 0, 1)
        fall = np.linspace(1, 0.15, size)[:, None] ** 0.8
        v -= 0.22 * mask[None, :] * fall * noise(size, size, 40, 3, seed + 3)
    if panel:     # sambungan papan bekisting + lubang besi
        v[:, :6] -= 0.18; v[:, -6:] -= 0.18; v[:6, :] -= 0.14; v[-6:, :] -= 0.14
        for (px, py) in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
            cx, cy = int(px * size), int(py * size)
            yy, xx = np.ogrid[:size, :size]
            d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
            v -= 0.45 * np.clip(1 - d / 13, 0, 1)
            v -= 0.12 * np.clip(1 - d / 40, 0, 1) * (yy > cy)   # karat/air turun dari lubang
    grime = noise(size, size, 300, 4, seed + 4)
    blot = np.clip(noise(size, size, 120, 4, seed + 6) - 0.55, 0, 1) * 1.6
    v *= (0.8 + 0.35 * grime) * (1 - 0.35 * blot)
    col = np.stack([v * base[0] / 0.42, v * base[1] / 0.42, v * base[2] / 0.42], -1)
    # sedikit lumut kehijauan di bawah
    moss = np.clip(noise(size, size, 60, 4, seed + 5) - 0.62, 0, 1) * 2.2 * np.linspace(0, 1, size)[:, None] ** 3
    col[..., 0] -= moss * 0.10; col[..., 2] -= moss * 0.12; col[..., 1] += moss * 0.02
    rough = 0.82 + 0.12 * (n2 - 0.5)
    height = n1 * 0.6 + n2 * 0.4 - pores
    return np.clip(col, 0, 1), rough, height


col, rough, hgt = concrete(1)
col, rough, hgt = tileable(col), tileable(rough), tileable(hgt)
save("concrete_color", to8(col)); save("concrete_rough", to8(rough)); save("concrete_normal", normal_from_height(hgt, 3))

colc, roughc, hgtc = concrete(9, base=(0.30, 0.29, 0.31), streaks=False, panel=False)
save("ceiling_color", to8(tileable(colc))); save("ceiling_rough", to8(tileable(roughc))); save("ceiling_normal", normal_from_height(tileable(hgtc), 5))

# ---------------------------------------------------------------- aspal
na = noise(S, S, 90, 5, 21)
spk = rng.random((S, S)).astype(np.float32)
agg = np.asarray(Image.fromarray((spk * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8)), np.float32) / 255
v = 0.20 + 0.06 * (na - 0.5) + 0.10 * (agg - 0.5)
light = (spk > 0.985) * 0.18
v += light
crk = Image.new("L", (S, S), 0); dc = ImageDraw.Draw(crk)
for _ in range(9):
    x, y = random.uniform(0, S), random.uniform(0, S); a = random.uniform(0, math.pi * 2)
    pts = [(x, y)]
    for _k in range(random.randint(6, 16)):
        a += random.uniform(-0.6, 0.6); x += math.cos(a) * 18; y += math.sin(a) * 18; pts.append((x, y))
    dc.line(pts, fill=255, width=random.randint(1, 3))
crk = np.asarray(crk.filter(ImageFilter.GaussianBlur(0.6)), np.float32) / 255
patch = np.clip(noise(S, S, 220, 3, 23) - 0.6, 0, 1) * 1.5
v = v * (1 - 0.5 * crk) * (1 - 0.25 * patch) + 0.04 * patch
acol = np.stack([v, v * 0.99, v * 1.03], -1)
arough = np.clip(0.78 + 0.15 * (agg - 0.5), 0, 1)
ah = agg * 0.7 + na * 0.3 - crk * 0.8
save("asphalt_color", to8(tileable(acol))); save("asphalt_rough", to8(tileable(arough))); save("asphalt_normal", normal_from_height(tileable(ah), 2.5))


# ---------------------------------------------------------------- pilar (garis bahaya di bawah, cat terkelupas)
def pillar_tex():
    w, h = 512, 1024     # u = keliling 1 sisi, v = tinggi 16 studs
    c, r, hh = concrete(31, base=(0.36, 0.35, 0.35), streaks=True, panel=False, size=1024)
    c = c[:, :w]; r = r[:, :w]; hh = hh[:, :w]
    band = int(h * 3.2 / 16)
    yy, xx = np.mgrid[:h, :w]
    stripe = (((xx + (h - yy)) // 64) % 2 == 0)
    chip = noise(h, w, 30, 4, 33) > 0.66
    zone = yy > h - band
    yel = np.array([0.86, 0.66, 0.08]); blk = np.array([0.05, 0.05, 0.05])
    paint = np.where(stripe[..., None], yel, blk)
    m = (zone & ~chip)[..., None]
    c = np.where(m, paint * (0.75 + 0.3 * noise(h, w, 50, 3, 34))[..., None], c)
    r = np.where(zone & ~chip, 0.55, r)
    dirt = np.clip(np.linspace(-0.6, 1, h), 0, 1)[:, None] ** 2
    c *= (1 - 0.35 * dirt * noise(h, w, 80, 3, 35))[..., None]
    return c, r, hh


pc, pr, ph = pillar_tex()
save("pillar_color", to8(pc)); save("pillar_rough", to8(pr)); save("pillar_normal", normal_from_height(ph, 6))


# ---------------------------------------------------------------- grafiti buatan sendiri
def spray_layer(size, draw_fn, blur=2.0):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    draw_fn(d)
    soft = m.filter(ImageFilter.GaussianBlur(blur))
    over = m.filter(ImageFilter.GaussianBlur(blur * 6)).point(lambda p: int(p * 0.25))   # semprotan berlebih
    a = np.maximum(np.asarray(soft, np.float32), np.asarray(over, np.float32)) / 255
    return a


def add_drips(alpha, count, maxlen, seed):
    r = np.random.default_rng(seed)
    h, w = alpha.shape
    ys, xs = np.nonzero(alpha > 0.85)
    if len(xs) == 0:
        return alpha
    # tetesan dimulai dari tepi bawah huruf
    lowest = {}
    for x, y in zip(xs, ys):
        if y > lowest.get(x, -1):
            lowest[x] = y
    cols = list(lowest.keys())
    img = Image.fromarray((alpha * 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for _ in range(count):
        x = cols[r.integers(len(cols))]
        y = lowest[x] - 2
        ln = int(r.uniform(0.15, 1) ** 1.6 * maxlen)
        wd = float(r.uniform(1.5, 3.5))
        steps = max(2, ln // 4)
        pts = [(x + math.sin(k * 0.7) * 0.6, y + k * ln / steps) for k in range(steps + 1)]
        for k in range(steps):
            ww = max(1, int(wd * (1 - 0.35 * k / steps)))
            d.line([pts[k], pts[k + 1]], fill=230, width=ww)
        ex, ey = pts[-1]
        d.ellipse([ex - wd * 0.9, ey - wd * 0.5, ex + wd * 0.9, ey + wd * 1.3], fill=230)
    return np.asarray(img.filter(ImageFilter.GaussianBlur(0.7)), np.float32) / 255


def comp(base, alpha, color, wear_seed=0):
    wear = noise(alpha.shape[0], alpha.shape[1], 25, 3, wear_seed)
    a = np.clip(alpha * (0.78 + 0.35 * wear), 0, 1)[..., None]
    lum = base.mean(-1, keepdims=True)   # cat menyerap tekstur beton
    c = np.array(color)[None, None, :] * (0.7 + 0.6 * lum)
    return base * (1 - a) + c * a


def crown(d, x, y, s, width):
    pts = [(x, y + s), (x + 0.1 * s, y + 0.25 * s), (x + 0.3 * s, y + 0.6 * s), (x + 0.5 * s, y), (x + 0.7 * s, y + 0.6 * s),
           (x + 0.9 * s, y + 0.25 * s), (x + s, y + s), (x, y + s)]
    d.line(pts, fill=255, width=width, joint="curve")
    d.line([(x + 0.05 * s, y + 1.12 * s), (x + 0.95 * s, y + 1.12 * s)], fill=255, width=width)
    for px, py in ((x + 0.1 * s, y + 0.25 * s), (x + 0.5 * s, y), (x + 0.9 * s, y + 0.25 * s)):
        d.ellipse([px - width, py - width * 2.2, px + width, py - width * 0.2], outline=255, width=max(2, width // 2))


def star(d, cx, cy, r, width):
    pts = []
    for k in range(6):
        a = -math.pi / 2 + k * 4 * math.pi / 5
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.line(pts, fill=255, width=width, joint="curve")


def graffiti_wall(name, wpx, hpx, items, seed):
    tile = np.asarray(Image.open(f"{OUT}/concrete_color.png").convert("RGB"), np.float32) / 255
    reps_x, reps_y = max(1, round(wpx / hpx * 2)), 2
    big = np.tile(tile, (reps_y, reps_x, 1))
    base = np.asarray(Image.fromarray((big * 255).astype(np.uint8)).resize((wpx, hpx), Image.BICUBIC), np.float32) / 255
    base = base * 0.82
    for it in items:
        alpha = spray_layer((wpx, hpx), it["draw"], it.get("blur", 1.6))
        if it.get("outline"):   # garis tepi hanya di huruf, bukan di tetesan
            ol = np.asarray(Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(it["outline"])), np.float32) / 255
            base = comp(base, ol, it.get("outline_color", (0.08, 0.06, 0.1)), seed + 50)
        if it.get("drips"):
            alpha = add_drips(alpha, it["drips"], it.get("drip_len", hpx * 0.12), seed + len(it))
        base = comp(base, alpha, it["color"], seed + 60)
    save(name + "_color", to8(base))
    r = np.full((hpx, wpx), 0.85, np.float32)
    save(name + "_rough", to8(r))
    hgt = base.mean(-1)
    save(name + "_normal", normal_from_height(hgt, 3))


def F(fname, size):
    return ImageFont.truetype(f"{FONTS}/{fname}", size)


W1, H1 = 1024, 512   # dinding kiri belakang mobil merah (40 x 20 studs)
graffiti_wall("graffitiA", W1, H1, [
    {"draw": lambda d: d.text((70, 170), "ORNA KUY", font=F("SedgwickAveDisplay-Regular.ttf", 190), fill=255),
     "color": (0.93, 0.91, 0.95), "outline": 9, "drips": 45, "drip_len": 110},
    {"draw": lambda d: crown(d, 250, 60, 120, 9), "color": (0.92, 0.88, 0.94), "drips": 10, "drip_len": 50},
    {"draw": lambda d: star(d, 640, 140, 70, 10), "color": (0.75, 0.06, 0.1), "drips": 12, "drip_len": 70},
    {"draw": lambda d: star(d, 110, 120, 46, 8), "color": (0.7, 0.05, 0.08), "drips": 6, "drip_len": 50},
    {"draw": lambda d: d.text((760, 360), "orna", font=F("PermanentMarker-Regular.ttf", 70), fill=255), "color": (0.75, 0.3, 0.8)},
    {"draw": lambda d: d.text((40, 400), "emote", font=F("RubikSprayPaint-Regular.ttf", 46), fill=255), "color": (0.85, 0.85, 0.85)},
], 3)
W2, H2 = 1024, 256   # dinding kanan rendah (40 x 10 studs)
graffiti_wall("graffitiB", W2, H2, [
    {"draw": lambda d: crown(d, 790, 40, 150, 10), "color": (0.9, 0.84, 0.9), "drips": 16, "drip_len": 60},
    {"draw": lambda d: star(d, 360, 110, 70, 10), "color": (0.75, 0.06, 0.1), "drips": 10, "drip_len": 60},
    {"draw": lambda d: d.text((60, 70), "KUY!", font=F("SedgwickAveDisplay-Regular.ttf", 120), fill=255),
     "color": (0.8, 0.8, 0.84), "outline": 7, "drips": 25, "drip_len": 60},
    {"draw": lambda d: d.text((500, 150), "ornakuy", font=F("PermanentMarker-Regular.ttf", 50), fill=255), "color": (0.6, 0.6, 0.65)},
], 5)
print("OK", sorted(os.listdir(OUT)))
