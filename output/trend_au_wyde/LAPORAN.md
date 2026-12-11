# Laporan emote: trend_au_wyde

**Status: SIAP UPLOAD ✅**

![preview](preview.gif)

## Bagian video

- Diambil dari detik **0.57 – 9.93** (otomatis (bagian paling aktif))
- Panjang emote: **9.33 detik** (281 frame, 30 fps)
- Orang yang diambil: **terbesar**
- Sumber: https://www.tiktok.com/@au.wyde/video/7717184169255865607
- Orang terlacak di 89% frame video

## Validasi emote Roblox

| Cek | Nilai | Batas | Hasil |
|---|---|---|---|
| Durasi (detik) | 9.33 | < 10 | ✅ |
| Gerak tercepat (stud/frame) | 0.707 | < 1.0 | ✅ |
| Geser badan maks (stud) | 0.844 | sekecil mungkin (< 1.0) | ⚠️ |
| Sambungan loop (°) | 0.0 | kecil = loop mulus | ✅ |
| Kaki meluncur (stud/detik) | 1.44 | kecil (telapak menapak diam) | ✅ |
| Tembus (mesh asli patung, % frame) | 0.4 | 0 (mesh asli patung: lengan/kaki masuk badan) | ✅ |
| Tembus badan (% frame, badan blocky + manusia tinggi) | 0.0 | 0 (siku/lengan/tangan masuk badan) | ✅ |
| Lengan/kaki terpelintir (% frame) | 0.0 | 0 (lengan/kaki berputar di porosnya) | ✅ |
| Siku/lutut salah arah (% frame) | 0.0 | 0 (menekuk ke arah salah) | ✅ |
| Gerak patah/kedutan (% frame) | 0.0 | 0 (berputar > 35° per frame) | ✅ |
| Total frame bermasalah (%) | 0.0 | kecil (dicek di badan blocky + manusia tinggi) | ✅ |
| Gerak beda dengan video (% frame, arah/depan-belakang lengan & kaki) | 10.9 | kecil (dibanding gerak di video) | ✅ |

**Detik yang paling beda dengan video:** 2-3 (30%), 8-9 (30%) – bisa diperbaiki dengan **Revisi sebagian** di dashboard.

## File

- [`ORNA_trend_au_wyde.rbxanim`](ORNA_trend_au_wyde.rbxanim) – impor di Roblox Studio
- [`ORNA_trend_au_wyde.blend`](ORNA_trend_au_wyde.blend) – opsional, untuk diedit di Blender
- [`preview.mp4`](preview.mp4) – video perbandingan

## Langkah di Roblox Studio

1. Masukkan rig: **Avatar → Karakter → R15 → Block Avatar**.
2. Plugin **RBXMonkey** → klik Rig → **Import Animation from File(s)** → pilih file `.rbxanim`.
3. **Avatar → Editor Klip** → ikon **Editor Kurva** di samping waktu → **Konfirmasi**.
4. **⋯ → Publikasikan di Roblox** → nyalakan **Buat Objek Animasi di Workspace** → **Tipe Animasi: Emote** → **Simpan**.
5. Klik kanan objek **Animation** baru di Workspace → **Simpan ke Roblox** → **Item Avatar / Emote** → pastikan tanpa eror → bayar 80 Robux.

_Dibuat 2026-12-12 01:03 WIB · Blender 5.2.1 LTS_
