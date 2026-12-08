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
import hashlib, hmac, json, os, pathlib, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOB_ID = os.environ["JOB_ID"]
DATA = pathlib.Path(os.environ.get("VIDEO_DATA_ROOT") or ROOT)
JOB_FILE = DATA / "video" / "jobs" / f"{JOB_ID}.json"
OUT_DIR = DATA / "video" / "results"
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


_VS_SIGN = []  # tanda tangan yang terbukti berhasil (V4 untuk akun ini)


class KnownError(RuntimeError):
    """Gagal dengan sebab yang sudah jelas: job langsung ditandai gagal + alasannya, tidak dicoba ulang."""


class Cancelled(RuntimeError):
    pass


def vs_post(path, body):
    """POST ke VSPhone OpenAPI. Coba tanda tangan V2, kalau ditolak pakai V4 (lalu diingat)."""
    raw = json.dumps(body, separators=(",", ":"))
    last = ""
    signs = [x for x in (("V2", _vs_headers_v2), ("V4", _vs_headers_v4)) if not _VS_SIGN or x[0] == _VS_SIGN[0]]
    auth_fail = 0
    for name, make in signs:
        req = urllib.request.Request(VS_HOST + path, data=raw.encode(), method="POST", headers=make(path, raw))
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = f"{name}: HTTP {e.code} {e.read().decode(errors='ignore')[:200]}"
            auth_fail += e.code == 401
            continue
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"{name}: {e}"
            continue
        if res.get("code") == 200:
            if not _VS_SIGN:
                _VS_SIGN.append(name)
                print(f"VSPhone API OK (tanda tangan {name})", flush=True)
            return res.get("data")
        last = f"{name}: code {res.get('code')} {res.get('msg')}"
        if res.get("code") in (2019, 2031, 2032, 2033, 401):
            auth_fail += 1
            continue
        break
    if auth_fail == len(signs):
        raise KnownError("Kunci API VSPhone ditolak. Cek secret VSPHONE_AK / VSPHONE_SK di repo mesin.")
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


def launch_data(job):
    """Ringkas job jadi launchData deeplink Roblox (maks 200 byte). Terlalu panjang -> kirim ID job saja."""
    acc_map = {"random": "r", "blocky": "b", "headless_m": "hm", "headless_f": "hf"}
    parts = []
    for d in job.get("dancers") or []:
        e = d.get("emote") or {}
        em = f"c{int(e['id'])}" if e.get("type") == "catalog" and e.get("id") else f"d{int(e.get('index') or 1)}"
        a = d.get("account")
        if isinstance(a, dict) and a.get("avatar"):
            acc = f"a{int(a['avatar'])}"
        elif isinstance(a, dict) and a.get("username"):
            acc = "u" + re.sub(r"[^A-Za-z0-9_]", "", str(a["username"]))
        else:
            acc = acc_map.get(a, "r")
        g = d.get("gender") if d.get("gender") in ("f", "m") else "any"
        parts.append(f"{em},{int(d.get('pos') or 2)},{g},{acc}")
    flags = "".join("1" if job.get(k, True) is not False else "0" for k in ("change", "brand", "products"))
    s = (f"v1;i={job.get('id', '')};d={int(job.get('duration', 30))};f={flags};"
         f"b={int(job.get('brandPct') or 60)};p={int(job.get('productPct') or 100)};"
         f"s={int(job.get('switchMode') or 2)};l={re.sub(r'[^a-z0-9_]', '', str(job.get('location') or 'ocean'))};D=" + "|".join(parts))
    return s if len(s.encode()) <= 200 else f"j={job.get('id', '')}"


def deeplink(job):
    return f"roblox://placeId={PLACE_ID}&launchData={urllib.parse.quote(launch_data(job), safe='')}"


def phone_cmd(script, wait=90):
    """Jalankan perintah shell di HP lewat API VSPhone (tanpa ADB). Kembalikan teks hasil."""
    data = vs_post("/vsphone/api/padApi/asyncCmd", {"padCodes": [VS_PAD], "scriptContent": script})
    first = (data[0] if isinstance(data, list) and data else data) or {}
    if str(first.get("vmStatus", 1)) == "0":
        raise KnownError(f"HP VSPhone {VS_PAD} sedang mati/offline atau masa sewanya habis. "
                         "Nyalakan / perpanjang HP di VSPhone, lalu klik Coba lagi.")
    tid = first["taskId"]
    for _ in range(max(1, wait // 3)):
        time.sleep(3)
        res = vs_post("/vsphone/api/padApi/padTaskDetail", {"taskIds": [tid]})
        r = res[0] if isinstance(res, list) and res else {}
        st = str(r.get("taskStatus"))
        if st == "3":
            return (r.get("errorMsg") or r.get("taskResult") or "").strip()
        if st in ("-1", "-2", "-3", "-4"):
            raise RuntimeError(f"Perintah HP gagal ({st}): {r.get('errorMsg') or r.get('taskResult')}")
    raise RuntimeError("Perintah HP tidak selesai tepat waktu")


def gh_api(method, url, body=None, headers=None, raw=False):
    tok = os.environ["GH_TOKEN"]
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=300) as r:
        b = r.read()
        return b if raw else (json.loads(b) if b else {})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def download_asset(url):
    """Unduh aset rilis: minta lokasi file ke GitHub, lalu ambil tanpa header Authorization."""
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                                               "Accept": "application/octet-stream"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=300) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            raise
        loc = e.headers["Location"]
    with urllib.request.urlopen(loc, timeout=600) as r:
        return r.read()


def remote_status():
    """Status job terbaru di GitHub (dashboard bisa mengubahnya jadi 'cancel')."""
    try:
        repo = os.environ["GITHUB_REPOSITORY"]
        b = gh_api("GET", f"https://api.github.com/repos/{repo}/contents/video/jobs/{JOB_ID}.json?ref=main",
                   headers={"Accept": "application/vnd.github.raw"}, raw=True)
        return json.loads(b).get("status")
    except Exception:
        return None


def check_cancel():
    if remote_status() in ("cancel", "cancelled"):
        raise Cancelled("Dibatalkan manual dari dashboard.")


def wait_checking(seconds, step=10):
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(min(step, max(0, end - time.time())))
        check_cancel()


def record_via_api(job, duration, raw_path):
    """Rekam tanpa ADB: buka game, screenrecord, HP mengunggah ke rilis draft GitHub, runner mengunduh."""
    repo = os.environ["GITHUB_REPOSITORY"]
    api = f"https://api.github.com/repos/{repo}"
    info = phone_cmd(f"getprop ro.product.model; pm path {ROBLOX_PKG} || echo NO_ROBLOX")
    print("Mode API (tanpa ADB). Info HP:", info.replace("\n", " | "), flush=True)
    if "NO_ROBLOX" in info:
        raise KnownError("Aplikasi Roblox belum terpasang di HP VSPhone. Pasang & login Roblox dulu, lalu Coba lagi.")
    check_cancel()
    # kunci layar HP ke portrait (video story 9:16 penuh, bukan potongan dari layar landscape)
    phone_cmd("settings put system accelerometer_rotation 0; settings put system user_rotation 0; wm size 720x1280")
    phone_cmd(f"am force-stop {ROBLOX_PKG}; input keyevent KEYCODE_WAKEUP; rm -f /sdcard/orna.mp4 /sdcard/orna.done /sdcard/orna.log; "
              f"am start -a android.intent.action.VIEW -d '{deeplink(job)}' {ROBLOX_PKG}")
    print("launchData:", launch_data(job), flush=True)
    print(f"Game dibuka. Menunggu game & avatar siap {LOAD_WAIT} detik...", flush=True)
    wait_checking(LOAD_WAIT)
    focus = phone_cmd("dumpsys window | grep -m1 mCurrentFocus")
    print("Fokus layar:", focus, flush=True)
    rot = phone_cmd("dumpsys input | grep -m1 -i SurfaceOrientation; dumpsys display | grep -m1 -o 'mOverrideDisplayInfo=[^,]*,[^,]*' ")
    print("Orientasi layar:", rot.replace("\n", " | "), flush=True)
    if ROBLOX_PKG not in focus:
        raise KnownError("Roblox tidak terbuka di HP (mungkin minta login ulang / update). "
                         "Buka HP di VSPhone, cek Roblox, lalu Coba lagi.")

    phone_cmd(f"(screenrecord --bit-rate 12000000 --time-limit {duration} /sdcard/orna.mp4 >/sdcard/orna.log 2>&1; "
              f"echo ok > /sdcard/orna.done) >/dev/null 2>&1 < /dev/null &")
    print(f"Merekam {duration} detik...", flush=True)
    try:
        wait_checking(duration + 3)
    except Cancelled:
        phone_cmd("pkill -INT screenrecord; true")
        raise
    out = ""
    for _ in range(20):
        out = phone_cmd("[ -f /sdcard/orna.done ] && echo SELESAI; ls -l /sdcard/orna.mp4 2>&1; cat /sdcard/orna.log 2>/dev/null")
        if "SELESAI" in out:
            break
        time.sleep(3)
    print("File di HP:", out.replace("\n", " | "), flush=True)
    if "No such file" in out or "orna.mp4" not in out:
        raise KnownError("Perekam layar HP tidak menghasilkan video: " + out[:150])

    rel = gh_api("POST", f"{api}/releases", {"tag_name": f"rec-{JOB_ID}-{int(time.time())}",
                                              "name": f"rekaman sementara {JOB_ID}", "draft": True})
    try:
        up = (f"https://uploads.github.com/repos/{repo}/releases/{rel['id']}/assets?name=raw-{JOB_ID}.mp4")
        tok = os.environ["GH_TOKEN"]
        curl = (f"curl -sS -o /sdcard/orna.up -w '%{{http_code}}' -X POST -H 'Authorization: Bearer {tok}' "
                f"-H 'Content-Type: video/mp4' --data-binary @/sdcard/orna.mp4 '{up}'")
        phone_cmd(f"rm -f /sdcard/orna.code; (({curl}) || ({curl.replace('curl -sS', 'curl -sS --capath /system/etc/security/cacerts')})) "
                  f"> /sdcard/orna.code 2>&1 < /dev/null &")
        print("HP mengunggah rekaman...", flush=True)
        code = ""
        for _ in range(60):
            time.sleep(5)
            code = phone_cmd("cat /sdcard/orna.code 2>/dev/null")
            if code:
                break
        print("Hasil unggah dari HP:", code[:200], flush=True)
        assets = gh_api("GET", f"{api}/releases/{rel['id']}/assets")
        if not assets:
            raise RuntimeError(f"HP gagal mengunggah rekaman (kode {code[:120]})")
        data = download_asset(assets[0]["url"])
        raw_path.write_bytes(data)
        print(f"Rekaman diunduh: {len(data)/1e6:.1f} MB", flush=True)
        try:
            wh = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                                 "-of", "csv=p=0", str(raw_path)], capture_output=True, text=True).stdout.strip()
            print("Ukuran rekaman HP:", wh, "(portrait)" if wh and int(wh.split(",")[1]) > int(wh.split(",")[0]) else "(LANDSCAPE!)", flush=True)
        except Exception as e:
            print("cek ukuran gagal:", e, flush=True)
    finally:
        try:
            gh_api("DELETE", f"{api}/releases/{rel['id']}")
        except Exception as e:
            print("Gagal hapus rilis sementara:", e, flush=True)
        phone_cmd(f"am force-stop {ROBLOX_PKG}; rm -f /sdcard/orna.mp4 /sdcard/orna.up /sdcard/orna.code")


def set_status(status, extra=None):
    job = json.loads(JOB_FILE.read_text())
    job["status"] = status
    if status in ("done", "running"):
        job.pop("error", None)
    job.update(extra or {})
    text = json.dumps(job, indent=2)
    JOB_FILE.write_text(text)
    (DATA / "video" / "current.json").write_text(text)


def record_via_adb(job, duration, raw):
    global TARGET
    if VS_AK and VS_SK and VS_PAD:
        TARGET = vsphone_adb_target()
    if not TARGET or not PLACE_ID:
        sys.exit("Isi secret VSPHONE_AK + VSPHONE_SK (atau VMOS_ADB) di repo.")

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
        "-d", deeplink(job), ROBLOX_PKG)
    print(f"Menunggu game & avatar siap {LOAD_WAIT} detik...", flush=True)
    time.sleep(LOAD_WAIT)

    # rekam (screenrecord maksimal 180 detik)
    adb("shell", "screenrecord", "--bit-rate", "16000000", "--time-limit", str(duration),
        "/sdcard/orna.mp4", timeout=duration + 60)
    time.sleep(2)
    adb("pull", "/sdcard/orna.mp4", str(raw), timeout=180)
    adb("shell", "am", "force-stop", ROBLOX_PKG, check=False)



def main():
    global TARGET
    if not PLACE_ID:
        sys.exit("PLACE_ID kosong.")
    job = json.loads(JOB_FILE.read_text())
    duration = max(5, min(170, int(job.get("duration", 30))))
    raw = ROOT / "raw.mp4"
    if VS_AK and VS_SK and VS_PAD and os.environ.get("RECORD_MODE", "api") == "api":
        record_via_api(job, duration, raw)
    else:
        record_via_adb(job, duration, raw)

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
    now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        main()
    except Cancelled as e:
        set_status("cancelled", {"error": str(e), "finished": now()})
        print("DIBATALKAN:", e, flush=True)
    except KnownError as e:
        set_status("failed", {"error": str(e), "known": True, "finished": now()})
        print("GAGAL (sebab jelas):", e, flush=True)
        sys.exit(3)
    except BaseException as e:
        try:
            set_status("failed", {"error": str(e)[:300], "finished": now()})
        except Exception:
            pass
        raise
