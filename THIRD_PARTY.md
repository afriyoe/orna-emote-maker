# Komponen pihak ketiga

| Komponen | Dipakai untuk | Lisensi | Catatan |
|---|---|---|---|
| Rig "Roblox Blocky R15 Rig" v1.2 oleh MrXen0 (https://mrxen0.gumroad.com/l/xrdqsb) | Dasar `rig/ORNA_R15_Rig.blend` | Bebas dipakai komersial & non-komersial; **rig dan versi modifikasinya tidak boleh dijual/dibagikan** | Script UI bawaan sudah dihapus. Animasi/emote yang dibuat dengan rig ini boleh dijual. Simpan repo ini **private**. |
| RBXMonkey (Blender-Animations-Plugin) oleh Cautioned (https://github.com/Cautioned/Blender-Animations-Plugin) | Bake file `.rbxanim` | GPL-3.0 | Tidak disimpan di repo; di-download saat workflow berjalan (versi terkunci). |
| MediaPipe Pose Landmarker (Google) | Melacak pose dari video | Apache-2.0 | Model di-download saat workflow berjalan. |
| Blender `bpy` 5.2.1 | Retarget, render, simpan `.blend` | GPL-2.0-or-later | Diinstal dari PyPI. |
| FFmpeg | Olah video & preview | LGPL/GPL | Diinstal dari Ubuntu. |
| yt-dlp | Download video dari link TikTok | Unlicense | Diinstal dari PyPI saat workflow berjalan. |
| Font Alfa Slab One & Inter (Google Fonts) | Teks video promo | SIL Open Font License 1.1 | File di `assets/fonts/` beserta lisensinya. |

## Rig Rthro (rig/ORNA_Rthro_Normal.blend, rig/ORNA_Rthro_Slender.blend)

Dibuat dengan `tools/make_rthro_rig.py` dari rig ORNA (tulang & kontrol tetap) dan file resmi Roblox dari
https://create.roblox.com/docs/avatar/resources :
- **Rthro Normal**: badan + posisi sendi dari *Mannequin (advanced R15)* (`Mannequin-HigherFidelity.zip`).
- **Rthro Slender**: badan dari *Rthro Slender Mannequin* (`RthroSlenderMannequin.fbx`); posisi sendi dihitung dari
  bagian badan yang saling bertumpuk (dicek mendekati rig R15 Rthro resmi di github.com/Roblox/avatar).
Aset Roblox ini dipakai untuk membuat konten di platform Roblox sesuai lisensi/ketentuan Roblox; repo tetap private.
