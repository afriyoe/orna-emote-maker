"""Download a reference video from a link file (input/<name>.url) with yt-dlp.

A link file is a small text file whose first non-empty line is the URL, e.g.
    https://www.tiktok.com/@user/video/7716538953716862229
The video is saved next to it as input/<name>.mp4 so it can be re-processed later.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

MAX_MB = 90
URL_RE = re.compile(r"https?://\S+", re.I)


class DownloadError(RuntimeError):
    pass


def read_link(link_file: Path) -> str:
    try:
        text = link_file.read_text(encoding="utf-8", errors="ignore")
    except OSError as e:
        raise DownloadError(f"File link tidak bisa dibaca: {e}") from e
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("URL="):          # Windows .url shortcut format
            line = line[4:]
        m = URL_RE.search(line)
        if m:
            return m.group(0).rstrip(").,")
    raise DownloadError("Tidak ada link (https://...) di dalam file link.")


def download(link_file: Path) -> tuple[Path, str]:
    url = read_link(link_file)
    out_base = link_file.with_suffix("")
    target = out_base.with_suffix(".mp4")
    if target.exists() and target.stat().st_size > 0:
        return target, url
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "--restrict-filenames",
           "--retries", "5", "--fragment-retries", "5", "--max-filesize", f"{MAX_MB}M",
           "-f", "bv*[ext=mp4][height<=1280]+ba[ext=m4a]/b[ext=mp4][height<=1280]/bv*+ba/b",
           "--merge-output-format", "mp4", "--remux-video", "mp4",
           "-o", f"{out_base}.%(ext)s", url]
    last = ""
    for attempt in range(3):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        last = (r.stderr or r.stdout or "").strip()
        if r.returncode == 0 and target.exists() and target.stat().st_size > 0:
            return target, url
        # try the impersonation variant once (TikTok sometimes blocks plain requests)
        if attempt == 0 and "--impersonate" not in cmd:
            cmd[3:3] = ["--impersonate", "chrome"]
    hint = ""
    low = last.lower()
    if "file is larger" in low:
        hint = f" Video lebih besar dari {MAX_MB} MB."
    elif "private" in low or "login" in low:
        hint = " Video private atau perlu login."
    elif "403" in low or "blocked" in low or "unable to extract" in low:
        hint = " TikTok kemungkinan memblokir server GitHub untuk sementara."
    tail = last.splitlines()[-1][:200] if last else "tidak ada pesan"
    raise DownloadError(f"Gagal download dari link.{hint} Coba lagi nanti, atau upload file videonya langsung. "
                        f"(detail: {tail})")


if __name__ == "__main__":
    p, u = download(Path(sys.argv[1]))
    print(p, u)
