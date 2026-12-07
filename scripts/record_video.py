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
import hashlib, hmac, json, os, pathlib, re, subprocess, sys, time, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOB_ID = os.environ["JOB_ID"]
JOB_FILE = ROOT / "video" / "jobs" / f"{JOB_ID}.json"
OUT_DIR = ROOT / "video" / "results"
TARGET = os.environ.get("ADB_TARGET", "").strip()
# VSPhone OpenAPI (V2 simplified signature)
VS_AK = os.environ.get("VSPHONE_AK", "").strip()
VS_SK = os.environ.get("VSPHONE_SK", "").strip()
VS_PAD = os.environ.get("VSPHONE_PAD", "").strip()
VS_HOST = os.environ.get("VSPHONE_HOST", "").strip() or "https://api.vsphone.com"
PLACE_ID = os.environ.get("PLACE_ID", "").strip()
LOAD_WAIT = int(os.environ.get("LOAD_WAIT") or 75)
ROBLOX_PKG = "com.roblox.client"


def run(cmd, check=True, timeout=None):
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=check, timeout=timeout, capture_output=True, text=True)


def adb(*args, check=True, timeout=None):
    return run(["adb", "-s", TARGET, *args], check=check, timeout=timeout)


def _vs_headers_v2(path, raw):
    ts = str(int(time.time()))
    sign = hashlib.sha256((VS_SK + ts + path + raw).encode()).hexdigest()
    return {"X-Access-Key": VS_AK, "X-Timestamp": ts, "X-Sign": sign, "Content-Type": "application/json"}


def _vs_headers_v4(path, raw):
    host = VS_HOST.split("://", 1)[-1].split("/", 1)[0]
    x_date = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    short = x_date[:8]
    ctype, signed = "application/json", "content-type;host;x-content-sha256;x-date"
    body_sha = hashlib.sha256(raw.encode()).hexdigest()
    canonical = (f"host:{host}\nx-date:{x_date}\ncontent-type:{ctype}\n"
                 f"signedHeaders:{signed}\nx-content-sha256:{body_sha}")
    scope = f"{short}/armcloud-paas/request"
    to_sign = f"HMAC-SHA256\n{x_date}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    h = lambda k, m: hmac.new(k, m.encode(), hashlib.sha256).digest()
    key = h(h(h(VS_SK.encode(), short), "armcloud-paas"), "request")
    sig = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return {"x-date": x_date, "x-host": host, "Content-Type": ctype,
            "authorization": f"HMAC-SHA256 Credential={VS_AK}, SignedHeaders={signed}, Signature={sig}"}


def vs_post(path, body):
    """POST ke VSPhone OpenAPI. Coba tanda tangan V2, kalau ditolak pakai V4."""
    raw = json.dumps(body, separators=(",", ":"))
    last = ""
    for name, make in (("V2", _vs_headers_v2), ("V4", _vs_headers_v4)):
        req = urllib.request.Request(VS_HOST + path, data=raw.encode(), method="POST", headers=make(path, raw))
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = f"{name}: HTTP {e.code} {e.read().decode(errors='ignore')[:200]}"
            print("VSPhone API ditolak ->", last, flush=True)
            continue
        if res.get("code") == 200:
            print(f"VSPhone API OK (tanda tangan {name})", flush=True)
            return res.get("data")
        last = f"{name}: code {res.get('code')} {res.get('msg')}"
        print("VSPhone API gagal ->", last, flush=True)
        if res.get("code") not in (2019, 2031, 2032, 2033, 401):
            break
    raise RuntimeError("VSPhone API " + path + " gagal. " + last)


def vsphone_adb_target():
    """Nyalakan ADB di HP VSPhone, buka SSH tunnel, kembalikan alamat adb lokal."""
    # 1) nyalakan ADB di HP (wajib, kalau tidak info ADB tidak lengkap)
    try:
        r = vs_post("/vsphone/api/padApi/openOnlineAdb", {"padCodes": [VS_PAD], "openStatus": 1})
        print("Nyalakan ADB:", r, flush=True)
    except Exception as e:
        print("openOnlineAdb gagal (lanjut):", e, flush=True)
    # 2) ambil info koneksi; ulangi sampai lengkap (ada adb-proxy / user panjang)
    data, cmd, key = {}, "", ""
    for attempt in range(10):
        time.sleep(4 if attempt else 6)
        data = vs_post("/vsphone/api/padApi/adb", {"padCode": VS_PAD, "enable": True})
        if isinstance(data, list):
            data = data[0] if data else {}
        cmd, key = data.get("command", "") or "", data.get("key", "") or ""
        lspec = re.search(r"-L\s+\S+", cmd)
        complete = bool(cmd and key and lspec and not re.search(r":localhost:1(\s|$)", cmd + " "))
        print(f"Info ADB (percobaan {attempt + 1}): {'lengkap' if complete else 'belum lengkap'} -> {cmd}", flush=True)
        if complete:
            break
    else:
        raise RuntimeError("VSPhone belum memberi info ADB lengkap. Pastikan HP menyala & tidak kedaluwarsa.")
    adb_hint = data.get("adb", "") or ""
    print("Info ADB VSPhone -> command:", cmd, "| adb:", adb_hint, "| berlaku s/d:", data.get("expireTime"), flush=True)
    # jalankan perintah SSH persis seperti yang diberikan VSPhone (password = key)
    import shlex
    parts = shlex.split(cmd)
    if not parts or parts[0] != "ssh":
        raise RuntimeError("Format perintah SSH VSPhone tidak dikenali")
    ssh_cmd = ["sshpass", "-p", key, "ssh", "-oStrictHostKeyChecking=no", "-oUserKnownHostsFile=/dev/null",
               "-oServerAliveInterval=15"] + parts[1:]
    # kalau port di "adb connect" beda dengan port -L, teruskan juga port itu ke tujuan yang sama
    hm = re.search(r"(?:localhost|127\.0\.0\.1):(\d+)", adb_hint)
    if "-L" in parts and hm:
        spec = parts[parts.index("-L") + 1].split(":")
        if len(spec) >= 3 and spec[-3] != hm.group(1):
            ssh_cmd[-1:-1] = ["-L", f"{hm.group(1)}:{spec[-2]}:{spec[-1]}"]
    print("Membuka tunnel ADB VSPhone...", flush=True)
    subprocess.run(ssh_cmd, check=True, timeout=60)
    time.sleep(3)
    pm = re.search(r"((?:localhost|127\.0\.0\.1):\d+)", adb_hint)
    if pm:
        return pm.group(1)
    lm = re.search(r"-L\s+(?:[\w.]+:)?(\d+):", cmd)
    if not lm:
        raise RuntimeError("Tidak menemukan port ADB lokal dari info VSPhone")
    return f"localhost:{lm.group(1)}"


def set_status(status, extra=None):
    job = json.loads(JOB_FILE.read_text())
    job["status"] = status
    job.update(extra or {})
    text = json.dumps(job, indent=2)
    JOB_FILE.write_text(text)
    (ROOT / "video" / "current.json").write_text(text)


def main():
    global TARGET
    if VS_AK and VS_SK and VS_PAD:
        TARGET = vsphone_adb_target()
    if not TARGET or not PLACE_ID:
        sys.exit("Isi secret VSPHONE_AK + VSPHONE_SK (atau VMOS_ADB) di repo.")
    job = json.loads(JOB_FILE.read_text())
    duration = max(5, min(170, int(job.get("duration", 30))))

    key = os.environ.get("ADB_KEY", "").strip()
    if key:
        d = pathlib.Path.home() / ".android"; d.mkdir(exist_ok=True)
        (d / "adbkey").write_text(key + "\n")

    run(["adb", "start-server"], check=False)
    v = run(["adb", "version"], check=False)
    print((v.stdout or "").splitlines()[0] if v.stdout else "adb ?", flush=True)
    ok = False
    for attempt in range(8):
        r = run(["adb", "connect", TARGET], check=False, timeout=20)
        print((r.stdout + r.stderr).strip(), flush=True)
        st = run(["adb", "-s", TARGET, "get-state"], check=False, timeout=15)
        state = (st.stdout + st.stderr).strip()
        print("status perangkat:", state, flush=True)
        if state == "device":
            ok = True
            break
        if "unauthorized" in state:
            print("Perangkat meminta otorisasi ADB (unauthorized).", flush=True)
        if "offline" in state:
            run(["adb", "reconnect", "offline"], check=False, timeout=15)
            time.sleep(4)
            st = run(["adb", "-s", TARGET, "get-state"], check=False, timeout=15)
            state = (st.stdout + st.stderr).strip()
            print("setelah reconnect:", state, flush=True)
            if state == "device":
                ok = True
                break
        run(["adb", "disconnect", TARGET], check=False, timeout=10)
        if attempt == 3:
            run(["adb", "kill-server"], check=False, timeout=10)
            run(["adb", "start-server"], check=False, timeout=20)
        time.sleep(5)
    if not ok:
        raise RuntimeError(f"ADB tidak tersambung ke {TARGET} (status terakhir: {state})")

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
    except BaseException as e:
        try:
            set_status("failed", {"error": str(e)[:300]})
        except Exception:
            pass
        raise
