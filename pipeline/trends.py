"""Daily list of trending TikTok dances for the dashboard.

1. Read candidate TikTok links from trends/kandidat/*.txt (collected each morning from dance hashtag
   pages in the owner's own browser, or pasted in the dashboard). Free: no paid API.
2. Read each link's details with yt-dlp (sound, views, date), keep recent popular videos, one per sound,
   skipping sounds already listed in the last days.
3. Download each candidate and check with MediaPipe that at least one person is clearly visible from
   head to thighs (bonus: down to the feet).
4. Save trends/latest.json (+ trends/YYYY-MM-DD.json and small cover images) for the dashboard.

Usage: python pipeline/trends.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import yaml

import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

ROOT = Path(__file__).resolve().parent.parent
TRENDS = ROOT / "trends"
MODEL = ROOT / ".cache" / "pose_landmarker_heavy.task"
WIB = dt.timezone(dt.timedelta(hours=7))
KANDIDAT = TRENDS / "kandidat"
GENERIC_SOUND = re.compile(r"original sound|suara asli|son original|sonido original|オリジナル|原声|πρωτότυπος|оригинальный|som original", re.I)

DEFAULTS = {
    "hashtags": ["dancechallenge", "dancetrend", "trenddance", "tiktokdance", "jedagjedug"],
    "per_hashtag": 15,       # links collected per hashtag page in the browser
    "jumlah": 5,             # trends to list per day
    "max_umur_hari": 21,     # only videos posted in the last N days
    "durasi_min": 6, "durasi_maks": 90,
    "sound_jeda_hari": 7,    # do not repeat a sound listed in the last N days
}


def load_cfg() -> dict:
    cfg = dict(DEFAULTS)
    f = ROOT / "trend.yml"
    if f.exists():
        cfg.update({k: v for k, v in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).items() if v is not None})
    return cfg


# ---------------------------------------------------------------- candidates
def read_candidates() -> tuple[list[str], list[Path]]:
    files = sorted(KANDIDAT.glob("*.txt")) if KANDIDAT.exists() else []
    urls = []
    for f in files:
        for m in re.finditer(r"https?://(?:www\.|vm\.|vt\.)?tiktok\.com/\S+", f.read_text(encoding="utf-8", errors="ignore")):
            u = m.group(0).split("?")[0].rstrip(").,]")
            if u not in urls:
                urls.append(u)
    return urls, files


def ytdlp_info(url: str) -> dict | None:
    base = [sys.executable, "-m", "yt_dlp", "-j", "--no-warnings", "--no-playlist", url]
    for cmd in (base, base[:3] + ["--impersonate", "chrome"] + base[3:]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0 and r.stdout.strip():
            try:
                return json.loads(r.stdout.splitlines()[0])
            except json.JSONDecodeError:
                pass
    return None


def normalise(d: dict, url: str) -> dict:
    ts = d.get("timestamp")
    artist = d.get("artist") or ", ".join(d.get("artists") or []) or ""
    return {
        "id": str(d.get("id") or ""),
        "url": d.get("webpage_url") or url,
        "author": d.get("uploader") or d.get("channel") or "",
        "desc": (d.get("description") or "")[:160],
        "music": d.get("track") or "",
        "music_author": artist,
        "plays": int(d.get("view_count") or 0),
        "likes": int(d.get("like_count") or 0),
        "created": dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat() if ts else "",
        "duration": float(d.get("duration") or 0),
        "cover_src": d.get("thumbnail") or "",
    }


def sound_key(c: dict) -> str:
    name = c["music"]
    who = c["music_author"] if not GENERIC_SOUND.search(name) else (c["music_author"] or c["author"])
    return re.sub(r"\W+", "", (name + "|" + who).lower()) or c["id"]


# ---------------------------------------------------------------- split-screen / grid videos
def split_screen(video: Path, samples: int = 12) -> float:
    """Collages (2x2 grids, side-by-side duets) have a sharp, fixed dividing line in the middle of the
    frame for the whole video. Returns how much the strongest vertical edge near the centre stands out
    (normal videos ~1.5-4, grids/duets ~6+). Horizontal lines are ignored: floors/walls make them too."""
    cap = cv2.VideoCapture(str(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    cols = []
    for i in np.linspace(n * 0.1, n * 0.9, samples).astype(int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i)); ok, img = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(cv2.resize(img, (270, 480)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        cols.append(np.abs(np.diff(g, axis=1)).mean(0))
    cap.release()
    if not cols:
        return 0.0
    P = np.median(np.array(cols), axis=0)
    L = len(P)
    return float(P[int(L * 0.42):int(L * 0.58)].max() / (np.median(P) + 1e-6))


SPLIT_LIMIT = 5.0


def collage(video: Path, samples: int = 10) -> bool:
    """2x2 grids whose panels differ in brightness slip under split_screen. A grid has a straight edge
    running along most of the centre column AND the centre row, or panels that are copies of each other.
    Checked on the 36 input videos: grids 0.56-0.84 of the height, everything else <= 0.26."""
    cap = cv2.VideoCapture(str(video)); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    V, H, S = [], [], []
    for i in np.linspace(n * 0.1, n * 0.9, samples).astype(int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i)); ok, img = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(cv2.resize(img, (272, 480)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        q = [g[:240, :136], g[:240, 136:], g[240:, :136], g[240:, 136:]]
        S.append(max(np.corrcoef(q[a].ravel(), q[b].ravel())[0, 1] for a, b in ((0, 1), (0, 2), (0, 3), (1, 2))))
        V.append(np.abs(np.diff(g, axis=1))); H.append(np.abs(np.diff(g, axis=0)))
    cap.release()
    if not V:
        return False
    v, h = np.median(V, 0), np.median(H, 0)
    lv = max((v[:, k] > 8).mean() for k in range(130, 142)); lh = max((h[k] > 8).mean() for k in range(200, 280))
    return bool((lv > 0.4 and lh > 0.55) or np.median(S) > 0.85)


# ---------------------------------------------------------------- body check
def body_check(video: Path, det, samples: int = 12) -> dict:
    """How clearly is the best-visible person shown? paha = head to thighs, kaki = down to the feet."""
    cap = cv2.VideoCapture(str(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    idx = np.linspace(n * 0.08, max(n * 0.92 - 1, 0), samples).astype(int) if n else []
    paha = kaki = 0; people = []; used = 0
    def ok(lm, i): return lm[i].visibility > 0.5 and -0.01 <= lm[i].x <= 1.01 and -0.01 <= lm[i].y <= 1.01
    for i in idx:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i)); good, img = cap.read()
        if not good:
            continue
        used += 1
        h = img.shape[0]
        if h > 960:
            img = cv2.resize(img, (int(img.shape[1] * 960 / h), 960))
        res = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))))
        best = 0; cnt = 0
        for lm in res.pose_landmarks:
            ys = [p.y for p in lm]
            if max(ys) - min(ys) < 0.3:          # tiny person in the background
                continue
            cnt += 1
            upper = ok(lm, 0) and ok(lm, 11) and ok(lm, 12) and ok(lm, 23) and ok(lm, 24)
            hip_y = (lm[23].y + lm[24].y) / 2
            # feet: MediaPipe invents hidden legs and squeezes them into the frame, so position alone passed
            # waist-up videos; the ankles' visibility separates them (seen >= 0.49, cut off <= 0.22)
            if upper and hip_y < 0.9:                       # some thigh below the hips is on screen
                feet = all(-0.01 <= lm[k].x <= 1.01 and lm[k].y <= 1.0 for k in (27, 28)) and \
                    (lm[27].visibility + lm[28].visibility) / 2 > 0.35
                best = max(best, 2 if feet else 1)
        people.append(cnt)
        paha += best >= 1; kaki += best >= 2
    cap.release()
    if not used:
        return {"ok": False, "alasan": "video tidak terbaca"}
    rp, rk = paha / used, kaki / used
    return {"ok": rp >= 0.6, "level": "kaki" if rk >= 0.55 else "paha", "frame_terlihat": round(rp, 2),
            "frame_kaki": round(rk, 2), "orang": int(np.percentile(people, 75)) if people else 0,
            "alasan": "" if rp >= 0.6 else f"badan terlihat jelas hanya di {rp:.0%} frame"}


def download(url: str, out: Path) -> Path | None:
    base = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "--retries", "3",
            "--max-filesize", "60M", "-f", "b[ext=mp4][height<=1024]/b[ext=mp4]/b", "-o", str(out), url]
    for cmd in (base, base[:3] + ["--impersonate", "chrome"] + base[3:]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0 and out.exists() and out.stat().st_size > 0:
            return out
    return None


def save_cover(c: dict, video: Path | None) -> str:
    """Small JPG kept in the repo (TikTok cover links expire). Falls back to a frame of the video."""
    (TRENDS / "covers").mkdir(parents=True, exist_ok=True)
    dst = TRENDS / "covers" / f"{c['id']}.jpg"
    img = None
    if c.get("cover_src"):
        try:
            with urllib.request.urlopen(urllib.request.Request(c["cover_src"], headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                img = cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_COLOR)
        except Exception:
            img = None
    if img is None and video is not None:
        cap = cv2.VideoCapture(str(video)); cap.set(cv2.CAP_PROP_POS_FRAMES, 30); good, img = cap.read(); cap.release()
        img = img if good else None
    if img is None:
        return ""
    w = 270
    img = cv2.resize(img, (w, int(img.shape[0] * w / img.shape[1])))
    cv2.imwrite(str(dst), img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return f"trends/covers/{dst.name}"


# ---------------------------------------------------------------- main
def blocked_ids() -> set:
    """Videos removed by hand from the trend list (trends/ditolak.json) never come back."""
    f = TRENDS / "ditolak.json"
    try:
        return {str(x.get("id")) for x in json.loads(f.read_text(encoding="utf-8")).get("items", [])}
    except Exception:
        return set()


def recent_history(days: int) -> tuple[set, set]:
    seen_ids, seen_sounds = blocked_ids(), set()
    today = dt.datetime.now(WIB).date()
    for f in sorted(TRENDS.glob("20??-??-??.json")):
        try:
            d = dt.date.fromisoformat(f.stem); data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for it in data.get("items", []):
            seen_ids.add(it.get("id"))
            if (today - d).days < days and it.get("sound_key"):
                seen_sounds.add(it["sound_key"])
    return seen_ids, seen_sounds


def main(argv=None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    cfg = load_cfg()
    urls, files = read_candidates()
    print(f"Link kandidat: {len(urls)} dari {len(files)} file")
    if not urls:
        print("Belum ada link kandidat di trends/kandidat/.")
        return 0
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:
        infos = list(ex.map(ytdlp_info, urls))
    raw = [normalise(d, u) for d, u in zip(infos, urls) if d]
    print(f"Detail terbaca: {len(raw)}")

    now = dt.datetime.now(dt.timezone.utc)
    seen_ids, seen_sounds = recent_history(int(cfg["sound_jeda_hari"]))
    cands, keys = [], set()
    for c in sorted(raw, key=lambda c: -c["plays"]):
        if not c["id"] or c["id"] in seen_ids:
            continue
        try:
            age = (now - dt.datetime.fromisoformat(c["created"].replace("Z", "+00:00"))).days if c["created"] else 0
        except ValueError:
            age = 0
        if age > int(cfg["max_umur_hari"]):
            continue
        if c["duration"] and not (cfg["durasi_min"] <= c["duration"] <= cfg["durasi_maks"]):
            continue
        k = sound_key(c)
        if k in keys or k in seen_sounds:
            continue
        c["sound_key"] = k; c["umur_hari"] = age
        keys.add(k); cands.append(c)
    print(f"Setelah filter umur/durasi/sound unik: {len(cands)}")

    opts = vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(MODEL)),
                                        running_mode=vision.RunningMode.IMAGE, num_poses=3,
                                        min_pose_detection_confidence=0.5, min_pose_presence_confidence=0.5)
    det = vision.PoseLandmarker.create_from_options(opts)
    picked, rejected = [], []
    try:
        with tempfile.TemporaryDirectory() as td:
            for c in cands:
                if len(picked) >= int(cfg["jumlah"]):
                    break
                vid = download(c["url"], Path(td) / f"{c['id']}.mp4")
                if vid is None:
                    rejected.append({"url": c["url"], "alasan": "gagal download"}); continue
                sp = split_screen(vid)
                if sp >= SPLIT_LIMIT:
                    rejected.append({"url": c["url"], "alasan": f"video kolase/layar terbagi (grid {sp:.1f})"})
                    vid.unlink(missing_ok=True); continue
                if collage(vid):
                    rejected.append({"url": c["url"], "alasan": "video kolase (panel 2x2)"}); vid.unlink(missing_ok=True); continue
                chk = body_check(vid, det)
                if not chk["ok"]:
                    rejected.append({"url": c["url"], "alasan": chk["alasan"]}); vid.unlink(missing_ok=True); continue
                if cfg.get("harus_kaki") and chk["level"] != "kaki":
                    # full body wanted: the feet must show in at least half the frames
                    rejected.append({"url": c["url"], "alasan": f"kaki terlihat hanya di {chk['frame_kaki']:.0%} frame (harus badan penuh)"})
                    vid.unlink(missing_ok=True); continue
                c.update({"badan": chk["level"], "orang": chk["orang"], "frame_terlihat": chk["frame_terlihat"]})
                c["cover"] = save_cover(c, vid)
                c.pop("cover_src", None)
                picked.append(c)
                print(f"  ✔ {c['music'][:40]!r} — {c['plays']:,} view — sampai {c['badan']} — {c['url']}")
                vid.unlink(missing_ok=True)
    finally:
        det.close()

    today = dt.datetime.now(WIB).date().isoformat()
    out = {"tanggal": today, "dibuat": dt.datetime.now(WIB).strftime("%Y-%m-%d %H:%M WIB"),
           "hashtags": cfg["hashtags"], "items": picked, "ditolak": rejected[:20],
           "kandidat": len(urls)}
    TRENDS.mkdir(exist_ok=True)
    day_file = TRENDS / f"{today}.json"
    if day_file.exists():        # second run on the same day: keep earlier picks, add new ones
        old = json.loads(day_file.read_text(encoding="utf-8"))
        ids = {i["id"] for i in picked}
        out["items"] = picked + [i for i in old.get("items", []) if i["id"] not in ids]
    for f in (day_file, TRENDS / "latest.json"):
        f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    days = sorted((f.stem for f in TRENDS.glob("20??-??-??.json")), reverse=True)
    for old in days[30:]:                                   # keep a month of history
        (TRENDS / f"{old}.json").unlink(missing_ok=True)
    (TRENDS / "index.json").write_text(json.dumps({"hari": days[:30]}, indent=1), encoding="utf-8")
    for f in files:                                         # links are used up: next batch starts fresh
        f.unlink(missing_ok=True)
    print(f"Trend hari ini: {len(picked)} video (ditolak {len(rejected)}).")
    return 0 if picked else 1


if __name__ == "__main__":
    sys.exit(main())
