# Laporan emote: belajar_putar_3

**Status: SIAP UPLOAD ✅**

![preview](preview.gif)

## Bagian video

- Diambil dari detik **45.83 – 54.67** (otomatis (bagian paling aktif))
- Panjang emote: **8.8 detik** (265 frame, 30 fps)
- Orang yang diambil: **terbesar**
- Sumber: https://www.tiktok.com/@l.michelle.ai/video/7529923637646822670
- Orang terlacak di 100% frame video

## Putaran yang diperbaiki otomatis

- Detik 45.8–46.57: belokan cepat (-268°)
- Detik 47.8–48.5: belokan cepat (-274°)
- Detik 50.17–55.57: putaran penuh (-2541°)

## Validasi emote Roblox

| Cek | Nilai | Batas | Hasil |
|---|---|---|---|
| Durasi (detik) | 8.8 | < 10 | ✅ |
| Gerak tercepat (stud/frame) | 0.992 | < 1.0 | ⚠️ |
| Geser badan maks (stud) | 0.969 | sekecil mungkin (< 1.0) | ⚠️ |
| Sambungan loop (°) | 0.0 | kecil = loop mulus | ✅ |
| Kaki meluncur (stud/detik) | 3.52 | kecil (telapak menapak diam) | ⚠️ |
| Tembus (mesh asli patung, % frame) | 32.5 | 0 (mesh asli patung: lengan/kaki masuk badan) | ⚠️ |
| Tembus badan (% frame, badan blocky + manusia tinggi) | 0.0 | 0 (siku/lengan/tangan masuk badan) | ✅ |
| Lengan/kaki terpelintir (% frame) | 0.0 | 0 (lengan/kaki berputar di porosnya) | ✅ |
| Siku/lutut salah arah (% frame) | 1.1 | 0 (menekuk ke arah salah) | ✅ |
| Gerak patah/kedutan (% frame) | 0.0 | 0 (berputar > 35° per frame) | ✅ |
| Total frame bermasalah (%) | 1.1 | kecil (dicek di badan blocky + manusia tinggi) | ✅ |
| Gerak beda dengan video (% frame, arah/depan-belakang lengan & kaki) | 54.2 | kecil (dibanding gerak di video) | ⚠️ |

**Detik yang paling beda dengan video:** 7-8 (100%), 5-6 (90%), 6-7 (87%) – bisa diperbaiki dengan **Revisi sebagian** di dashboard.

## File

- [`ORNA_belajar_putar_3.rbxanim`](ORNA_belajar_putar_3.rbxanim) – impor di Roblox Studio
- [`ORNA_belajar_putar_3.blend`](ORNA_belajar_putar_3.blend) – opsional, untuk diedit di Blender
- [`preview.mp4`](preview.mp4) – video perbandingan

## Langkah di Roblox Studio

1. Masukkan rig: **Avatar → Karakter → R15 → Block Avatar**.
2. Plugin **RBXMonkey** → klik Rig → **Import Animation from File(s)** → pilih file `.rbxanim`.
3. **Avatar → Editor Klip** → ikon **Editor Kurva** di samping waktu → **Konfirmasi**.
4. **⋯ → Publikasikan di Roblox** → nyalakan **Buat Objek Animasi di Workspace** → **Tipe Animasi: Emote** → **Simpan**.
5. Klik kanan objek **Animation** baru di Workspace → **Simpan ke Roblox** → **Item Avatar / Emote** → pastikan tanpa eror → bayar 80 Robux.

_Dibuat 2026-12-10 02:48 WIB · Blender 5.2.1 LTS_
