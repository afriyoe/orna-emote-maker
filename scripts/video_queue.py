"""Antrian video: rekam semua job berstatus "pending" satu per satu (yang paling lama dulu).

Dipanggil workflow video.yml. Job baru yang masuk saat sedang merekam tidak membatalkan yang lama:
statusnya "pending" di repo, dan diambil setelah job sebelumnya selesai.
Kalau HP bermasalah dengan sebab yang jelas (mati, kunci API salah), sisa antrian langsung
ditandai gagal dengan alasan yang sama supaya tidak menunggu sia-sia; bisa diklik "Coba lagi".
"""
import json, os, pathlib, subprocess, sys, time

CODE = pathlib.Path(__file__).resolve().parents[1]
# data video (job & hasil) selalu di branch main, di folder kerja terpisah -> kode bisa dites dari branch lain
ROOT = pathlib.Path(os.environ.get("VIDEO_DATA_ROOT") or "/tmp/orna-data")
JOBS = ROOT / "video" / "jobs"
PHONE_PROBLEMS = ("HP VSPhone", "Kunci API VSPhone")


def git(*args, check=True, cwd=None):
    r = subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)} gagal: {r.stderr.strip()[:300]}")
    return r


def setup_data():
    if not (ROOT / ".git").exists():
        git("fetch", "-q", "origin", "main", cwd=CODE)
        git("worktree", "add", "-f", "--detach", str(ROOT), "FETCH_HEAD", cwd=CODE)
    git("config", "user.name", "orna-bot")
    git("config", "user.email", "orna-bot@users.noreply.github.com")


def sync():
    git("fetch", "-q", "origin", "main")
    git("reset", "-q", "--hard", "origin/main")


def push(message, paths=None):
    git("add", "-A", "--", "video")
    if not git("diff", "--cached", "--quiet", check=False).returncode:
        return
    git("commit", "-qm", message)
    for i in range(5):
        # "-X theirs" saat rebase = perubahan robot ini yang dipakai bila bentrok dengan dashboard
        r = git("pull", "--rebase", "-q", "-X", "theirs", "origin", "main", check=False)
        if r.returncode:
            git("rebase", "--abort", check=False)
        if not git("push", "-q", "origin", "HEAD:main", check=False).returncode:
            return
        time.sleep(3 + 3 * i)
    raise RuntimeError("Gagal menyimpan ke repo setelah 5 kali coba")


def load(path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def write(job_id, job):
    text = json.dumps(job, indent=2)
    (JOBS / f"{job_id}.json").write_text(text)
    (ROOT / "video" / "current.json").write_text(text)


def pending():
    out = []
    for p in sorted(JOBS.glob("*.json")):
        if load(p).get("status") in ("pending", "queued"):
            out.append(p.stem)
    return out


def main():
    setup_data()
    run_url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}" \
              f"/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    done_ids = set()
    while True:
        sync()
        queue = [j for j in pending() if j not in done_ids]
        if not queue:
            print("Antrian kosong.", flush=True)
            return
        job_id = queue[0]
        done_ids.add(job_id)
        print(f"\n===== Job {job_id} (sisa antrian {len(queue) - 1}) =====", flush=True)
        job = load(JOBS / f"{job_id}.json")
        job.update(status="running", started=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), run=run_url)
        job.pop("error", None); job.pop("known", None)
        write(job_id, job)
        push(f"video: mulai {job_id}", ["video/jobs", "video/current.json"])

        env = dict(os.environ, JOB_ID=job_id, VIDEO_DATA_ROOT=str(ROOT))
        code = subprocess.run([sys.executable, str(CODE / "scripts" / "record_video.py")], env=env, cwd=CODE).returncode
        result = load(JOBS / f"{job_id}.json")
        if result.get("status") == "running":   # skrip berhenti mendadak tanpa sempat menulis status
            result.update(status="failed", error=f"Perekam berhenti tak terduga (kode {code}). Lihat log Actions.")
            write(job_id, result)
        push(f"video: hasil {job_id}", ["video/jobs", "video/results", "video/current.json"])

        # HP bermasalah: sisa antrian pasti gagal juga -> langsung tandai gagal dengan alasan yang sama
        reason = result.get("error") or ""
        if result.get("known") and reason.startswith(PHONE_PROBLEMS):
            sync()
            rest = pending()
            for other in rest:
                j = load(JOBS / f"{other}.json")
                j.update(status="failed", known=True, error=reason)
                write(other, j)
            if rest:
                push(f"video: antrian dihentikan ({len(rest)} job)", ["video/jobs", "video/current.json"])
            print("HP bermasalah, antrian dihentikan:", reason, flush=True)
            return


if __name__ == "__main__":
    main()
