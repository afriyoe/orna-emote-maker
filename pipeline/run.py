"""Run the whole pipeline for one or more videos.

  python pipeline/run.py input/dance.mp4 [--orang kanan --mulai 14.5 ...]

Each video gets output/<name>/ with:
  ORNA_<name>.rbxanim   -> import in Roblox Studio (RBXMonkey plugin > Import from File)
  ORNA_<name>.blend     -> optional, to edit in Blender
  preview.mp4 / preview.gif, LAPORAN.md, meta.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import LINK_EXTS, OUTPUT_DIR, RIGS, ROOT, VIDEO_EXTS, SettingsError, load_settings, slugify, write_json  # noqa: E402
from download import DownloadError, download  # noqa: E402

HERE = Path(__file__).resolve().parent


class StepError(RuntimeError):
    pass


def step(name: str, args: list[str]) -> str:
    print(f"::group::{name}", flush=True)
    t = time.time()
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    print(out[-4000:])
    print(f"({time.time() - t:.0f} s)\n::endgroup::", flush=True)
    if r.returncode != 0:
        msg = ""
        for line in reversed(out.strip().splitlines()):
            if "Error" in line or "error" in line:
                msg = line.split("Error:", 1)[-1].strip() or line.strip()
                break
        raise StepError(f"{name} gagal: {msg or 'lihat log Actions'}")
    return r.stdout


def write_report(outdir: Path, meta: dict) -> None:
    name = meta["name"]
    lines = [f"# Laporan emote: {name}", ""]
    if meta["status"] != "ok":
        lines += [f"**Status: GAGAL** ❌", "", f"Pesan: {meta.get('error', '-')}", "",
                  "Coba cek: seluruh badan terlihat di video, pilihan `orang` sudah benar, "
                  "dan `mulai` tidak melewati panjang video."]
        (outdir / "LAPORAN.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    seg = meta["segment"]; checks = meta["validation"]["checks"]
    if meta.get("revisi_terakhir"):
        r = meta["revisi_terakhir"]
        lines += [f"**Revisi terakhir ({r.get('waktu', '')}):** detik {r['detik'][0]}-{r['detik'][1]} dibuat ulang "
                  f"(varian {r['dipilih']}), frame bermasalah {r['frame_bermasalah_sebelum']}% -> "
                  f"{r['frame_bermasalah_sesudah']}%. Bagian lain tidak diubah.", ""]
    if meta.get("error_revisi"):
        lines += [f"**Revisi terakhir GAGAL:** {meta['error_revisi']} (emote lama tetap dipakai)", ""]
    ok_all = all(c["ok"] for c in checks.values())
    lines += [f"**Status: {'SIAP UPLOAD ✅' if ok_all else 'PERLU DICEK ⚠️'}**", "",
              f"![preview](preview.gif)", "",
              "## Bagian video", "",
              f"- Diambil dari detik **{seg['start_s']} – {seg['end_s']}** ({seg['mode']})",
              f"- Panjang emote: **{checks['durasi_detik']['value']} detik** ({seg['frames']} frame, 30 fps)",
              f"- Orang yang diambil: **{meta['settings']['orang']}**",
              *([f"- Sumber: {meta['source_url']}"] if meta.get("source_url") else []),
              f"- Orang terlacak di {meta['tracked_ratio']:.0%} frame video", ""]
    if meta.get("turns_repaired"):
        lines += ["## Putaran yang diperbaiki otomatis", ""]
        for t in meta["turns_repaired"]:
            kind = "putaran penuh" if t["spin"] else "belokan cepat"
            lines.append(f"- Detik {t['start_s']}–{t['end_s']}: {kind} ({t['turn_deg']}°)")
        lines.append("")
    lines += ["## Validasi emote Roblox", "", "| Cek | Nilai | Batas | Hasil |", "|---|---|---|---|"]
    label = {"durasi_detik": "Durasi (detik)", "gerak_tercepat_stud_per_frame": "Gerak tercepat (stud/frame)",
             "geser_badan_maks_stud": "Geser badan maks (stud)", "sambungan_loop_derajat": "Sambungan loop (°)",
             "kaki_meluncur_stud_per_detik": "Kaki meluncur (stud/detik)",
             "tembus_badan_persen": "Tembus badan (% frame, badan blocky + manusia tinggi)",
             "terpelintir_persen": "Lengan/kaki terpelintir (% frame)", "siku_lutut_salah_persen": "Siku/lutut salah arah (% frame)",
             "gerak_patah_persen": "Gerak patah/kedutan (% frame)", "frame_bermasalah_persen": "Total frame bermasalah (%)",
             "tembus_mesh_persen": "Tembus (mesh asli patung, % frame)",
             "beda_dengan_video_persen": "Gerak beda dengan video (% frame, arah/depan-belakang lengan & kaki)"}
    for k, c in checks.items():
        res = "❌" if not c["ok"] else ("⚠️" if c.get("warn") else "✅")
        lines.append(f"| {label.get(k, k)} | {c['value']} | {c['limit']} | {res} |")
    pd = checks.get("beda_dengan_video_persen", {}).get("per_detik") or {}
    worst = [(k, v) for k, v in sorted(pd.items(), key=lambda kv: -kv[1]) if v >= 30][:3]
    if worst:
        lines += ["", "**Detik yang paling beda dengan video:** " + ", ".join(f"{k} ({int(v)}%)" for k, v in worst)
                  + " – bisa diperbaiki dengan **Revisi sebagian** di dashboard."]
    lines += ["", "## File", "",
              f"- [`ORNA_{name}.rbxanim`](ORNA_{name}.rbxanim) – impor di Roblox Studio",
              f"- [`ORNA_{name}.blend`](ORNA_{name}.blend) – opsional, untuk diedit di Blender",
              "- [`preview.mp4`](preview.mp4) – video perbandingan", "",
              "## Langkah di Roblox Studio", "",
              "1. Masukkan rig: **Avatar → Karakter → R15 → Block Avatar**.",
              "2. Plugin **RBXMonkey** → klik Rig → **Import Animation from File(s)** → pilih file `.rbxanim`.",
              "3. **Avatar → Editor Klip** → ikon **Editor Kurva** di samping waktu → **Konfirmasi**.",
              "4. **⋯ → Publikasikan di Roblox** → nyalakan **Buat Objek Animasi di Workspace** → "
              "**Tipe Animasi: Emote** → **Simpan**.",
              "5. Klik kanan objek **Animation** baru di Workspace → **Simpan ke Roblox** → "
              "**Item Avatar / Emote** → pastikan tanpa eror → bayar 80 Robux.", "",
              f"_Dibuat {meta['created']} · Blender {meta['validation'].get('blender', '?')}_"]
    (outdir / "LAPORAN.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def process(video: Path, overrides: dict, model: Path, addon: Path) -> dict:
    name = slugify(video.stem)
    outdir = OUTPUT_DIR / name
    work = ROOT / ".work" / name
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    meta = {"name": name, "video": str(video.relative_to(ROOT)) if video.is_relative_to(ROOT) else video.name,
            "created": dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).strftime("%Y-%m-%d %H:%M WIB"),
            "status": "error"}
    try:
        if video.suffix.lower() in LINK_EXTS:
            print(f"::group::0/4 Download video dari link", flush=True)
            try:
                video, url = download(video)
            finally:
                print("::endgroup::", flush=True)
            meta["source_url"] = url
            meta["video"] = str(video.relative_to(ROOT)) if video.is_relative_to(ROOT) else video.name
        st = load_settings(video, overrides)
        meta["settings"] = dict(st.__dict__)
        step("1/4 Melacak pose dari video",
             [str(HERE / "track.py"), str(video), "--model", str(model), "--person", st.orang, "--workdir", str(work)])
        step("2/4 Membersihkan gerakan & memilih bagian",
             [str(HERE / "clean.py"), str(work / "pose.npz"), str(video), "--out", str(work / "motion.npz"),
              "--meta", str(work / "clean.json"), "--overrides", json.dumps(overrides)])
        meta.update(json.loads((work / "clean.json").read_text()))
        tmp_out, meta["varian"] = retarget_best(work, name, st, addon)
        meta["validation"] = json.loads((work / "validation.json").read_text())
        seg = meta["segment"]
        step("4/4 Membuat preview",
             [str(HERE / "preview.py"), "--blend", str(tmp_out / f"ORNA_{name}.blend"),
              "--joints", str(work / "joints.npz"), "--video", str(work / "normalized.mp4"),
              "--start", str(seg["start_s"]), "--frames", str(seg["frames"]), "--workdir", str(work),
              "--mp4", str(tmp_out / "preview.mp4"), "--gif", str(tmp_out / "preview.gif")])
        meta["status"] = "ok"
        save_data(work, tmp_out)
        if outdir.exists():
            shutil.rmtree(outdir)
        shutil.copytree(tmp_out, outdir)
    except (StepError, SettingsError, DownloadError) as e:
        meta["error"] = str(e)
    except Exception as e:  # unexpected: keep a short message, full trace in the log
        traceback.print_exc()
        meta["error"] = f"Kesalahan tak terduga: {e}"
    outdir.mkdir(parents=True, exist_ok=True)
    write_json(outdir / "meta.json", meta)
    write_report(outdir, meta)
    return meta


# Two retarget variants run side by side (smoothed arms / tracked arms); the one with fewer problem
# frames wins (tie -> smoother). The post-solve guards react strongly to small changes, so picking the
# better of two is more reliable than any single setting.
VARIANTS = {"halus": {"ORNA_EURO_MIN": "1.2"}, "asli": {"ORNA_EURO_MIN": "0"}}


def _score(v: dict) -> float:
    c = v.get("checks", {})
    g = lambda k: float(c.get(k, {}).get("value", 0) or 0)  # noqa: E731
    return g("frame_bermasalah_persen") + 0.5 * g("tembus_mesh_persen") + 0.2 * g("beda_dengan_video_persen") + (100 if not c.get("gerak_tercepat_stud_per_frame", {}).get("ok", True) else 0)


def add_fidelity(vw: Path, vf: Path) -> None:
    """How closely the emote follows the video (the other checks only say if a pose is possible)."""
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import fidelity
        anim = next((vw / "out").glob("*.rbxanim"))
        r = fidelity.measure(str(anim), str(vw / "motion.npz"))
        v = json.loads(vf.read_text())
        v["checks"]["beda_dengan_video_persen"] = {
            "value": r["gerak_salah_persen"], "limit": "kecil (dibanding gerak di video)", "ok": True,
            "warn": bool(r["gerak_salah_persen"] > 30), "per_detik": r["per_detik_salah_persen"]}
        vf.write_text(json.dumps(v))
    except Exception as e:  # noqa: BLE001 - extra information only
        print(f"(ukur kemiripan dengan video gagal: {e})")


def retarget_best(work: Path, name: str, st, addon: Path):
    print("::group::3/4 Memasang gerakan ke rig ORNA & bake .rbxanim (2 varian, dipilih terbaik)", flush=True)
    t = time.time(); procs = {}
    for vn, env in VARIANTS.items():
        vw = work / f"var_{vn}"
        if vw.exists():
            shutil.rmtree(vw)
        vw.mkdir(parents=True)
        shutil.copy(work / "motion.npz", vw / "motion.npz")
        args = [sys.executable, str(HERE / "retarget.py"), "--rig", str(RIGS[st.rig]["file"]), "--motion",
                str(vw / "motion.npz"), "--addon", str(addon), "--outdir", str(vw / "out"), "--workdir", str(vw),
                "--name", name, "--export-rig", str(RIGS["blocky"]["file"])]
        procs[vn] = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     env={**os.environ, **env})
    scores, logs = {}, {}
    for vn, pr in procs.items():
        logs[vn] = pr.communicate()[0] or ""
        vf = work / f"var_{vn}" / "validation.json"
        if pr.returncode == 0 and vf.exists():
            add_fidelity(work / f"var_{vn}", vf)
            scores[vn] = _score(json.loads(vf.read_text()))
        print(f"[{vn}] kode {pr.returncode}, skor {scores.get(vn)}")
    if not scores:
        print(logs.get("halus", "")[-4000:]); print("::endgroup::", flush=True)
        msg = next((ln.split("Error:", 1)[-1].strip() for ln in reversed(logs.get("halus", "").splitlines())
                    if "Error" in ln), "")
        raise StepError(f"3/4 Memasang gerakan gagal: {msg or 'lihat log Actions'}")
    best = min(scores, key=lambda vn: (scores[vn] - (0.3 if vn == "halus" else 0.0)))
    print(logs[best][-3000:])
    vw = work / f"var_{best}"
    for f in vw.iterdir():
        if f.is_file() and f.name != "motion.npz":
            shutil.copy(f, work / f.name)
    print(f"dipilih: {best} ({time.time() - t:.0f} s)\n::endgroup::", flush=True)
    return vw / "out", {"dipilih": best, "skor": scores}


def save_data(work: Path, out: Path) -> None:
    """Keep the cleaned motion with the emote (~0.5 MB) so later partial revisions need no re-tracking."""
    d = out / "_data"; d.mkdir(parents=True, exist_ok=True)
    for f in ("motion.npz", "joints.npz", "clean.json"):
        if (work / f).exists():
            shutil.copy(work / f, d / f)


def process_revisi(video: Path, overrides: dict, model: Path, addon: Path, window: str) -> dict:
    """Re-make only seconds A-B of an existing emote; every other frame stays exactly the same."""
    import revise
    name = slugify(video.stem)
    outdir = OUTPUT_DIR / name
    work = ROOT / ".work" / name
    meta_f = outdir / "meta.json"
    if not meta_f.exists():
        raise SystemExit(f"{name}: belum ada emote untuk direvisi, proses penuh dulu")
    meta = json.loads(meta_f.read_text())
    try:
        src = video
        if video.suffix.lower() in LINK_EXTS:
            print("::group::0 Download video dari link", flush=True)
            try:
                src, _ = download(video)
            finally:
                print("::endgroup::", flush=True)
        st = load_settings(video, {**(meta.get("settings") or {}), **{k: v for k, v in overrides.items() if v}})
        rig_file = RIGS[st.rig]["file"]
        work.mkdir(parents=True, exist_ok=True)
        print("::group::Revisi sebagian", flush=True)
        t = time.time()
        try:
            info = revise.revise(name, window, OUTPUT_DIR, ROOT / ".work", rig_file, RIGS["blocky"]["file"], addon)
        except revise.RevisiError as e:
            if str(e) != "NO_DATA":
                raise
            print("Emote lama belum menyimpan data gerak: lacak ulang sekali (bagian lain tetap tidak berubah)")
            step("Melacak pose dari video", [str(HERE / "track.py"), str(src), "--model", str(model), "--person",
                                             st.orang, "--workdir", str(work)])
            step("Membersihkan gerakan", [str(HERE / "clean.py"), str(work / "pose.npz"), str(src), "--out",
                                          str(work / "motion.npz"), "--meta", str(work / "clean.json"),
                                          "--overrides", json.dumps(meta.get("settings") or {})])
            save_data(work, outdir)
            info = revise.revise(name, window, OUTPUT_DIR, ROOT / ".work", rig_file, RIGS["blocky"]["file"], addon)
        print(f"({time.time() - t:.0f} s)\n::endgroup::", flush=True)
        anim = next(outdir.glob("ORNA_*.rbxanim"))
        blend = outdir / f"ORNA_{name}.blend"
        step("Memperbarui file .blend", [str(ROOT / "tools" / "rbxview.py"), str(anim), str(rig_file), str(blend)])
        norm = work / "normalized.mp4"
        if not norm.exists():
            from track import normalise_video
            normalise_video(src, norm)
        seg = meta["segment"]
        joints = outdir / "_data" / "joints.npz"
        if joints.exists():
            step("Memperbarui preview", [str(HERE / "preview.py"), "--blend", str(blend), "--joints", str(joints),
                                         "--video", str(norm), "--start", str(seg["start_s"]), "--frames",
                                         str(seg["frames"]), "--workdir", str(work), "--mp4",
                                         str(outdir / "preview.mp4"), "--gif", str(outdir / "preview.gif")])
        meta.setdefault("riwayat_revisi", []).append(
            {**info, "waktu": dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).strftime("%Y-%m-%d %H:%M WIB")})
        meta["revisi_terakhir"] = meta["riwayat_revisi"][-1]
        meta.pop("error", None)
        meta["status"] = "ok"
    except (StepError, SettingsError, DownloadError) as e:
        meta["error_revisi"] = str(e)
    except Exception as e:
        traceback.print_exc()
        meta["error_revisi"] = f"Revisi gagal: {e}"
    write_json(meta_f, meta)
    write_report(outdir, meta)
    if "error_revisi" in meta:
        meta = {**meta, "status": "error", "error": meta["error_revisi"]}
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="*", type=Path)
    ap.add_argument("--list", type=Path, help="file with one video path per line")
    ap.add_argument("--from-env", action="store_true", help="read overrides from INPUT_* env (workflow)")
    ap.add_argument("--model", type=Path, default=ROOT / ".cache" / "pose_landmarker_heavy.task")
    ap.add_argument("--addon", type=Path, default=ROOT / ".cache" / "Blender-Animations-Plugin")
    for k in ("orang", "mulai", "durasi", "loop", "geser_badan", "kedalaman", "rig"):
        ap.add_argument(f"--{k}", default=None)
    ap.add_argument("--revisi", default=None, help="hanya buat ulang detik A-B (contoh 2-4), sisanya tetap")
    a = ap.parse_args(argv)
    revisi = (a.revisi or os.environ.get("INPUT_REVISI", "") if a.from_env else a.revisi or "").strip()
    keys = ("orang", "mulai", "durasi", "loop", "geser_badan", "kedalaman", "rig")
    overrides = {k: getattr(a, k) for k in keys}
    if a.from_env:
        import os
        for k in keys:
            v = os.environ.get(f"INPUT_{k.upper()}", "").strip()
            if v and v.lower() not in ("ikuti pengaturan", "default", "-"):
                overrides[k] = v
    videos = list(a.videos)
    if a.list and a.list.exists():
        videos += [Path(line) for line in a.list.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not videos:
        print("Tidak ada video untuk diproses.")
        return 0
    results = []
    for v in videos:
        v = v.resolve()
        if not v.exists() or v.suffix.lower() not in VIDEO_EXTS | LINK_EXTS:
            print(f"Lewati {v.name}: bukan file video yang didukung")
            continue
        print(f"=== Memproses {v.name} ===", flush=True)
        if revisi:
            results.append(process_revisi(v, overrides, a.model.resolve(), a.addon.resolve(), revisi))
        else:
            results.append(process(v, overrides, a.model.resolve(), a.addon.resolve()))
    for m in results:
        print(f"{m['name']}: {m['status']} {m.get('error', '')}")
    return 0 if results and all(m["status"] == "ok" for m in results) else 1


if __name__ == "__main__":
    sys.exit(main())
