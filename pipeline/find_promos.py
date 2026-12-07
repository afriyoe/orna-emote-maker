"""Decide which promo videos to (re)build. Writes .work/promos.txt and GITHUB_OUTPUT count/names."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import OUTPUT_DIR, ROOT  # noqa: E402

ZERO = "0" * 40


def main() -> int:
    event = os.environ.get("EVENT_NAME", "")
    names: list[str] = []
    if event == "workflow_dispatch":
        n = os.environ.get("INPUT_NAMA", "").strip()
        if n:
            names = [n]
        else:  # all emotes that have a promo folder
            names = sorted(p.name for p in (ROOT / "promo").glob("*") if p.is_dir())
    else:
        before, after = os.environ.get("BEFORE_SHA", ""), os.environ.get("AFTER_SHA", "HEAD")
        if before and before != ZERO:
            r = subprocess.run(["git", "diff", "--name-only", "--diff-filter=AMR", before, after, "--", "promo/"],
                               capture_output=True, text=True, cwd=ROOT)
            for line in r.stdout.splitlines():
                parts = line.strip().split("/")
                if len(parts) >= 3 and parts[0] == "promo" and parts[1] not in names:
                    names.append(parts[1])
    names = [n for n in names if (ROOT / "promo" / n).is_dir() or (OUTPUT_DIR / n / "meta.json").exists()]
    work = ROOT / ".work"; work.mkdir(exist_ok=True)
    (work / "promos.txt").write_text("\n".join(names), encoding="utf-8")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"count={len(names)}\nnames={' '.join(names)}\n")
    print(f"{len(names)} video promo akan dibuat: {', '.join(names) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
