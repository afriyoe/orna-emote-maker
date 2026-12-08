"""Decide which videos in input/ the workflow should process. Writes .work/videos.txt."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import INPUT_DIR, LINK_EXTS, OUTPUT_DIR, ROOT, VIDEO_EXTS, slugify  # noqa: E402

ZERO = "0" * 40


def all_videos() -> list[Path]:
    """Every source in input/: video files, plus link files that have no downloaded video yet."""
    vids = [p for p in INPUT_DIR.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS]
    stems = {v.stem for v in vids}
    links = [p for p in INPUT_DIR.iterdir() if p.is_file() and p.suffix.lower() in LINK_EXTS and p.stem not in stems]
    return sorted(vids + links)


def video_for(path: Path) -> Path | None:
    suf = path.suffix.lower()
    if suf in VIDEO_EXTS or suf in LINK_EXTS:
        return path if path.exists() else None
    if suf in (".yml", ".yaml"):
        for ext in sorted(VIDEO_EXTS) + sorted(LINK_EXTS):
            for cand in (path.with_suffix(ext), path.with_suffix(ext.upper())):
                if cand.exists():
                    return cand
    return None


def changed_in_push(before: str, after: str) -> list[Path]:
    if not before or before == ZERO:
        return [v for v in all_videos() if not (OUTPUT_DIR / slugify(v.stem) / "meta.json").exists()]
    r = subprocess.run(["git", "diff", "--name-only", "--diff-filter=AMR", before, after, "--", "input/"],
                       capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        print("git diff gagal, proses video yang belum punya hasil:", r.stderr)
        return [v for v in all_videos() if not (OUTPUT_DIR / slugify(v.stem) / "meta.json").exists()]
    vids = []
    for line in r.stdout.splitlines():
        v = video_for(ROOT / line.strip())
        if v and v not in vids:
            vids.append(v)
    return vids


SKIP_FILE = ROOT / "antrean_dikeluarkan.txt"


def skipped() -> set[str]:
    """Videos taken out of the queue from the dashboard (one name per line): never processed
    automatically; only when that exact video is started by hand."""
    if not SKIP_FILE.exists():
        return set()
    out = set()
    for line in SKIP_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(slugify(Path(line).stem if "." in line else line))
    return out


def main() -> int:
    event = os.environ.get("EVENT_NAME", "")
    vids: list[Path]
    if event == "workflow_dispatch":
        name = os.environ.get("INPUT_VIDEO", "").strip()
        if os.environ.get("INPUT_ULANG_SEMUA", "false") == "true":
            vids = all_videos()
        elif name:
            p = INPUT_DIR / Path(name).name
            if not p.exists():
                matches = [v for v in all_videos() if v.stem == Path(name).stem]
                if not matches:
                    print(f"::error::Video '{name}' tidak ditemukan di folder input/")
                    return 1
                p = matches[0]
            vids = [p]
        else:
            vids = [v for v in all_videos() if not (OUTPUT_DIR / slugify(v.stem) / "meta.json").exists()]
    else:
        vids = changed_in_push(os.environ.get("BEFORE_SHA", ""), os.environ.get("AFTER_SHA", "HEAD"))
    # Queue: GitHub keeps only ONE waiting run per concurrency group and cancels older waiting runs.
    # So every run also picks up videos that still have no emote (from a cancelled waiting run).
    if not (event == "workflow_dispatch" and os.environ.get("INPUT_ULANG_SEMUA", "false") == "true"):
        for v in all_videos():
            if v not in vids and not (OUTPUT_DIR / slugify(v.stem) / "meta.json").exists():
                vids.append(v)
    skip = skipped()
    by_hand = event == "workflow_dispatch" and os.environ.get("INPUT_VIDEO", "").strip() \
        and os.environ.get("INPUT_ULANG_SEMUA", "false") != "true"
    if skip and not by_hand:
        left_out = [v for v in vids if slugify(v.stem) in skip]
        vids = [v for v in vids if slugify(v.stem) not in skip]
        if left_out:
            print("Dikeluarkan dari antrean (dilewati):", " ".join(slugify(v.stem) for v in left_out))
    work = ROOT / ".work"; work.mkdir(exist_ok=True)
    (work / "videos.txt").write_text("\n".join(str(v) for v in vids), encoding="utf-8")
    names = " ".join(slugify(v.stem) for v in vids)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"count={len(vids)}\nnames={names}\n")
            # one parallel job per video (GitHub Actions matrix)
            items = [{"file": str(v.relative_to(ROOT)) if v.is_absolute() else str(v), "name": slugify(v.stem)} for v in vids]
            f.write(f"matrix={json.dumps({'include': items})}\n")
    print(f"{len(vids)} video akan diproses: {', '.join(v.name for v in vids) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
