"""Rebuild the emote table in README.md from output/*/meta.json (and the Actions job summary)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import OUTPUT_DIR, ROOT  # noqa: E402

START, END = "<!-- DASHBOARD:START -->", "<!-- DASHBOARD:END -->"


def status_of(m: dict) -> str:
    if m.get("status") != "ok":
        return "❌ Gagal"
    checks = m.get("validation", {}).get("checks", {})
    if not all(c.get("ok") for c in checks.values()):
        return "❌ Tidak lolos"
    if any(c.get("warn") for c in checks.values()):
        return "⚠️ Cek dulu"
    return "✅ Siap"


def build_table() -> str:
    metas = []
    for p in sorted(OUTPUT_DIR.glob("*/meta.json")):
        try:
            metas.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    metas.sort(key=lambda m: m.get("created", ""), reverse=True)
    if not metas:
        return "_Belum ada emote. Upload video ke folder `input/` untuk mulai._"
    rows = ["| Preview | Emote | Bagian video | Durasi | Status | File |", "|---|---|---|---|---|---|"]
    for m in metas:
        n = m["name"]; base = f"output/{n}"
        if m.get("status") == "ok":
            seg = m["segment"]; dur = m["validation"]["checks"]["durasi_detik"]["value"]
            prev = f'<img src="{base}/preview.gif" width="160">'
            part = f"{seg['start_s']}–{seg['end_s']} s<br>orang: {m['settings']['orang']}"
            files = (f"[.rbxanim]({base}/ORNA_{n}.rbxanim) · [.blend]({base}/ORNA_{n}.blend)<br>"
                     f"[video]({base}/preview.mp4) · [laporan]({base}/LAPORAN.md)")
            dur = f"{dur} s"
        else:
            prev, part, dur = "–", "–", "–"
            err = m.get("error", "").replace("|", "/").replace("\n", " ")[:140]
            files = f"[laporan]({base}/LAPORAN.md)<br><sub>{err}</sub>"
        rows.append(f"| {prev} | **{n}**<br><sub>{m.get('created', '')}</sub> | {part} | {dur} | {status_of(m)} | {files} |")
    return "\n".join(rows)


def update_readme() -> None:
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit("Penanda DASHBOARD tidak ditemukan di README.md")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    readme.write_text(f"{head}{START}\n{build_table()}\n{END}{tail}", encoding="utf-8")


def write_job_summary(names: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    out = ["# ORNA Emote Maker", ""]
    for n in names:
        rep = OUTPUT_DIR / n / "LAPORAN.md"
        if rep.exists():
            text = rep.read_text(encoding="utf-8")
            out.append("\n".join(l for l in text.splitlines() if not l.startswith("![preview]")))
            out.append("\n---\n")
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(out))


if __name__ == "__main__":
    update_readme()
    write_job_summary(sys.argv[1:])
    print("README dashboard diperbarui")
