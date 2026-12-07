"""Rekam video promo ORNA di HP cloud (VMOS) lewat ADB.

Alur: buka game Roblox (deeplink) -> tunggu avatar dimuat -> screenrecord selama durasi job
-> tarik file -> ubah ke 1080x1920 (9:16) -> simpan ke video/results/<job>.mp4 -> tandai job selesai.

Variabel lingkungan:
  ADB_TARGET   host:port ADB dari panel VMOS
  ADB_KEY      (opsional) isi file adbkey kalau perangkat meminta otorisasi
  PLACE_ID     ID place game ORNA
  LOAD_WAIT    detik menunggu game + avatar siap sebelum merekam (default 75)
  JOB_ID       ID job dari dashboard
"""
import json, os, pathlib, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOB_ID = os.environ["JOB_ID"]
JOB_FILE = ROOT / "video" / "jobs" / f"{JOB_ID}.json"
OUT_DIR = ROOT / "video" / "results"
TARGET = os.environ.get("ADB_TARGET", "").strip()
PLACE_ID = os.environ.get("PLACE_ID", "").strip()
LOAD_WAIT = int(os.environ.get("LOAD_WAIT") or 75)
ROBLOX_PKG = "com.roblox.client"


def run(cmd, check=True, timeout=None):
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=check, timeout=timeout, capture_output=True, text=True)


def adb(*args, check=True, timeout=None):
    return run(["adb", "-s", TARGET, *args], check=check, timeout=timeout)


def set_status(status, extra=None):
    job = json.loads(JOB_FILE.read_text())
    job["status"] = status
    job.update(extra or {})
    text = json.dumps(job, indent=2)
    JOB_FILE.write_text(text)
    (ROOT / "video" / "current.json").write_text(text)


def main():
    if not TARGET or not PLACE_ID:
        sys.exit("Secret VMOS_ADB dan ROBLOX_PLACE_ID belum diisi di repo.")
    job = json.loads(JOB_FILE.read_text())
    duration = max(5, min(170, int(job.get("duration", 30))))

    key = os.environ.get("ADB_KEY", "").strip()
    if key:
        d = pathlib.Path.home() / ".android"; d.mkdir(exist_ok=True)
        (d / "adbkey").write_text(key + "\n")

    run(["adb", "connect", TARGET])
    time.sleep(2)
    adb("wait-for-device", timeout=60)

    # bersihkan sesi lama, layar menyala, lalu buka game
    adb("shell", "am", "force-stop", ROBLOX_PKG, check=False)
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
    adb("shell", "rm", "-f", "/sdcard/orna.mp4", check=False)
    adb("shell", "am", "start", "-a", "android.intent.action.VIEW",
        "-d", f"roblox://placeId={PLACE_ID}", ROBLOX_PKG)
    print(f"Menunggu game & avatar siap {LOAD_WAIT} detik...", flush=True)
    time.sleep(LOAD_WAIT)

    # rekam (screenrecord maksimal 180 detik)
    adb("shell", "screenrecord", "--bit-rate", "16000000", "--time-limit", str(duration),
        "/sdcard/orna.mp4", timeout=duration + 60)
    time.sleep(2)
    raw = ROOT / "raw.mp4"
    adb("pull", "/sdcard/orna.mp4", str(raw), timeout=180)
    adb("shell", "am", "force-stop", ROBLOX_PKG, check=False)

    # 9:16 1080x1920: kalau rekaman landscape, ambil bagian tengah
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{JOB_ID}.mp4"
    vf = ("crop='if(gt(iw,ih),ih*9/16,iw)':'if(gt(iw,ih),ih,iw*16/9)',"
          "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30")
    run(["ffmpeg", "-y", "-i", str(raw), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(out)])
    raw.unlink(missing_ok=True)
    size_mb = out.stat().st_size / 1e6
    print(f"Selesai: {out.name} ({size_mb:.1f} MB)")
    set_status("done", {"finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        try:
            set_status("failed", {"error": str(e)[:300]})
        except Exception:
            pass
        raise
