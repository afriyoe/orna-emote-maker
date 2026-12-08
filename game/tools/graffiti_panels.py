"""Panel dinding grafiti dari gambar milik pengguna (PNG transparan), ditempel di atas beton yang posisinya
disamakan dengan pola beton dinding (UV dunia, ulang tiap 12 studs) supaya tepi panel tidak kelihatan.
Juga latar kota (gambar pengguna) untuk di balik tembok."""
import numpy as np, json
from PIL import Image, ImageFilter

TEX = "/tmp/gw/tex"
UP = "/mnt/user-data/uploads"
TILE = 12.0
con_c = np.asarray(Image.open(f"{TEX}/concrete_color.png").convert("RGB"), np.float32) / 255
con_r = np.asarray(Image.open(f"{TEX}/concrete_rough.png").convert("L"), np.float32) / 255
con_n = np.asarray(Image.open(f"{TEX}/concrete_normal.png").convert("RGB"), np.float32)
CS = con_c.shape[0]

# nama, file, pusat x (studs), z bawah, lebar (studs)
PANELS = [
    ("g_orna", "7b3b35a9-image.png", 0.0, 1.8, 19.0),
    ("g_skull", "5e64d795-image.png", -31.0, 4.0, 15.0),
    ("g_tiger", "693f939b-image.png", -18.0, 10.0, 11.5),
    ("g_phoenix", "1d36cbdf-image.png", 27.0, 1.8, 17.0),
]
spec = {}
for name, f, cx, z0, w in PANELS:
    art = Image.open(f"{UP}/{f}").convert("RGBA")
    aw, ah = art.size
    h = w * ah / aw
    W = 1024
    H = int(round(W * h / w))
    art = np.asarray(art.resize((W, H), Image.LANCZOS), np.float32) / 255
    x0 = cx - w / 2
    xs = x0 + (np.arange(W) + 0.5) / W * w
    zs = z0 + h - (np.arange(H) + 0.5) / H * h
    ui = ((xs / TILE) % 1.0 * CS).astype(int) % CS
    vi = ((1 - (zs / TILE) % 1.0) * CS).astype(int) % CS
    base = con_c[vi[:, None], ui[None, :]]   # sama persis dengan beton dinding di sekitarnya
    rough = con_r[vi[:, None], ui[None, :]]
    nrm = con_n[vi[:, None], ui[None, :]]
    a = art[..., 3:4]
    # cat semprot menyerap tekstur beton + sedikit aus
    lum = base.mean(-1, keepdims=True)
    rng = np.random.default_rng(len(name))
    wear = np.asarray(Image.fromarray((rng.random((H // 8 + 1, W // 8 + 1)) * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32)[..., None] / 255
    paint = art[..., :3] * (0.72 + 0.5 * lum)
    aa = np.clip(a * (0.85 + 0.25 * wear), 0, 1)
    col = base * (1 - aa) + paint * aa
    rough = rough * (1 - aa[..., 0]) + 0.6 * aa[..., 0]
    Image.fromarray((np.clip(col, 0, 1) * 255).astype(np.uint8)).save(f"{TEX}/{name}_color.png", optimize=True)
    Image.fromarray((np.clip(rough, 0, 1) * 255).astype(np.uint8)).save(f"{TEX}/{name}_rough.png", optimize=True)
    flat = np.array([128, 128, 255], np.float32)
    nn = nrm * (1 - aa * 0.6) + flat * (aa * 0.6)
    Image.fromarray(nn.astype(np.uint8)).save(f"{TEX}/{name}_normal.png", optimize=True)
    spec[name] = dict(x0=x0, x1=x0 + w, z0=z0, z1=z0 + h)
    print(name, "x", round(x0, 2), round(x0 + w, 2), "z", z0, round(z0 + h, 2), (W, H))

# latar kota: potong bagian langit + gedung (tanpa sungai/trotoar depan)
city = Image.open(f"{UP}/199d9548-image.png").convert("RGB")
cw, chh = city.size
crop = city.crop((0, 0, cw, int(chh * 0.80)))
crop = crop.resize((1024, int(round(1024 * crop.size[1] / crop.size[0]))), Image.LANCZOS)
crop.save(f"{TEX}/city_color.png", optimize=True)
spec["city"] = dict(aspect=crop.size[0] / crop.size[1])
json.dump(spec, open("/tmp/gw/panels.json", "w"), indent=1)
print("city", crop.size)
