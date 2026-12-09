# Laporan emote: trend

**Status: SIAP UPLOAD ✅**

![preview](preview.gif)

## Bagian video

- Diambil dari detik **0.0 – 8.87** (seluruh video (lebih pendek dari durasi))
- Panjang emote: **8.83 detik** (266 frame, 30 fps)
- Orang yang diambil: **terbesar**
- Orang terlacak di 74% frame video

## Validasi emote Roblox

| Cek | Nilai | Batas | Hasil |
|---|---|---|---|
| Durasi (detik) | 8.83 | < 10 | ✅ |
| Gerak tercepat (stud/frame) | 0.841 | < 1.0 | ✅ |
| Geser badan maks (stud) | 0.379 | sekecil mungkin (< 1.0) | ✅ |
| Sambungan loop (°) | 0.0 | kecil = loop mulus | ✅ |
| Kaki meluncur (stud/detik) | 0.88 | kecil (telapak menapak diam) | ✅ |
| Tembus (mesh asli patung, % frame) | 0.8 | 0 (mesh asli patung: lengan/kaki masuk badan) | ✅ |
| Tembus badan (% frame, badan blocky + manusia tinggi) | 0.0 | 0 (siku/lengan/tangan masuk badan) | ✅ |
| Lengan/kaki terpelintir (% frame) | 0.0 | 0 (lengan/kaki berputar di porosnya) | ✅ |
| Siku/lutut salah arah (% frame) | 0.0 | 0 (menekuk ke arah salah) | ✅ |
| Gerak patah/kedutan (% frame) | 0.0 | 0 (berputar > 35° per frame) | ✅ |
| Total frame bermasalah (%) | 0.0 | kecil (dicek di badan blocky + manusia tinggi) | ✅ |
| Gerak beda dengan video (% frame, arah/depan-belakang lengan & kaki) | 31.3 | kecil (dibanding gerak di video) | ⚠️ |

**Detik yang paling beda dengan video:** 1-2 (47%), 0-1 (43%), 6-7 (43%) – bisa diperbaiki dengan **Revisi sebagian** di dashboard.

## File

- [`ORNA_trend.rbxanim`](ORNA_trend.rbxanim) – impor di Roblox Studio
- [`ORNA_trend.blend`](ORNA_trend.blend) – opsional, untuk diedit di Blender
- [`preview.mp4`](preview.mp4) – video perbandingan

## Langkah di Roblox Studio

1. Masukkan rig: **Avatar → Karakter → R15 → Block Avatar**.
2. Plugin **RBXMonkey** → klik Rig → **Import Animation from File(s)** → pilih file `.rbxanim`.
3. **Avatar → Editor Klip** → ikon **Editor Kurva** di samping waktu → **Konfirmasi**.
4. **⋯ → Publikasikan di Roblox** → nyalakan **Buat Objek Animasi di Workspace** → **Tipe Animasi: Emote** → **Simpan**.
5. Klik kanan objek **Animation** baru di Workspace → **Simpan ke Roblox** → **Item Avatar / Emote** → pastikan tanpa eror → bayar 80 Robux.

_Dibuat 2026-12-09 17:47 WIB · Blender 5.2.1 LTS_
