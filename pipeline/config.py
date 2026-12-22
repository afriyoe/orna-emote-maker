"""Shared settings loading and constants for the ORNA Emote Maker pipeline."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RIG_PATH = ROOT / "rig" / "ORNA_R15_Rig.blend"
# Body rigs to animate on. Joint rotations are what an emote stores, so the rig's proportions decide how
# the emote looks on players: pick the body type most of your buyers use.
RIGS = {
    "blocky": {"file": ROOT / "rig" / "ORNA_R15_Rig.blend", "label": "R15 Blocky (klasik)", "torso_len": 1.76},
    "rthro": {"file": ROOT / "rig" / "ORNA_Rthro_Normal.blend", "label": "Rthro Normal (manusia)", "torso_len": 1.65},
    "rthro_slender": {"file": ROOT / "rig" / "ORNA_Rthro_Slender.blend", "label": "Rthro Slender (ramping)", "torso_len": 1.33},
}
RIG_ALIASES = {"r15": "blocky", "block": "blocky", "klasik": "blocky", "classic": "blocky", "rthro_normal": "rthro",
               "normal": "rthro", "manusia": "rthro", "slender": "rthro_slender", "ramping": "rthro_slender"}
OUTPUT_DIR = ROOT / "output"
INPUT_DIR = ROOT / "input"
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
LINK_EXTS = {".url", ".link"}          # text file containing a TikTok (or other) video link

FPS = 30                 # output animation fps (Roblox-friendly)
MAX_DURATION = 9.9       # Roblox emotes must be < 10 s
MIN_DURATION = 1.0
ARMATURE_NAME = "ORNA_R15"

PERSON_CHOICES = {"kanan", "kiri", "tengah", "terbesar"}


class SettingsError(ValueError):
    pass


@dataclass
class Settings:
    orang: str = "terbesar"
    mulai: str | float = "auto"
    durasi: float = 9.5
    loop: bool = True
    geser_badan: float = 0.6
    kedalaman: float = 0.55
    rig: str = "rthro"

    def validated(self) -> "Settings":
        s = Settings(**asdict(self))
        s.orang = str(s.orang).strip().lower()
        aliases = {"right": "kanan", "left": "kiri", "center": "tengah", "largest": "terbesar",
                   "besar": "terbesar"}
        s.orang = aliases.get(s.orang, s.orang)
        try:                       # "0.57" = the person standing at 57% of the picture width
            posisi = 0.0 < float(s.orang.replace(",", ".")) < 1.0
            s.orang = s.orang.replace(",", ".")
        except ValueError:
            posisi = False
        if not posisi and s.orang not in PERSON_CHOICES:
            raise SettingsError(f"'orang' harus salah satu dari {sorted(PERSON_CHOICES)} atau posisi 0-1 (contoh 0.57), bukan '{self.orang}'")
        if isinstance(s.mulai, str) and s.mulai.strip().lower() in ("", "auto", "otomatis"):
            s.mulai = "auto"
        else:
            try:
                s.mulai = max(0.0, float(str(s.mulai).replace(",", ".")))
            except ValueError as e:
                raise SettingsError(f"'mulai' harus 'auto' atau angka detik, bukan '{self.mulai}'") from e
        try:
            s.durasi = float(str(s.durasi).replace(",", "."))
        except ValueError as e:
            raise SettingsError(f"'durasi' harus angka, bukan '{self.durasi}'") from e
        s.durasi = min(MAX_DURATION, max(MIN_DURATION, s.durasi))
        if isinstance(s.loop, str):
            s.loop = s.loop.strip().lower() in ("true", "ya", "yes", "1", "on")
        s.loop = bool(s.loop)
        s.rig = str(s.rig or "rthro").strip().lower().replace(" ", "_").replace("-", "_")
        s.rig = RIG_ALIASES.get(s.rig, s.rig)
        if s.rig not in RIGS:
            raise SettingsError(f"'rig' harus salah satu dari {sorted(RIGS)}, bukan '{self.rig}'")
        for key in ("geser_badan", "kedalaman"):
            try:
                v = float(str(getattr(s, key)).replace(",", "."))
            except ValueError as e:
                raise SettingsError(f"'{key}' harus angka 0 sampai 1") from e
            setattr(s, key, min(1.0, max(0.0, v)))
        return s


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SettingsError(f"File pengaturan {path.name} tidak valid: {e}") from e
    if not isinstance(data, dict):
        raise SettingsError(f"File pengaturan {path.name} harus berisi pasangan 'nama: nilai'")
    return data


def load_settings(video: Path, overrides: dict | None = None) -> Settings:
    """settings.yml  <  input/<video>.yml  <  overrides (workflow inputs)."""
    merged: dict = {}
    merged.update(_read_yaml(ROOT / "settings.yml"))
    merged.update(_read_yaml(video.with_suffix(".yml")))
    merged.update(_read_yaml(video.with_suffix(".yaml")))
    for k, v in (overrides or {}).items():
        if v is not None and str(v).strip() != "":
            merged[k] = v
    known = set(Settings.__dataclass_fields__)
    unknown = set(merged) - known
    if unknown:
        raise SettingsError(f"Pengaturan tidak dikenal: {', '.join(sorted(unknown))}")
    return Settings(**merged).validated()


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    return s[:60] or "emote"


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
