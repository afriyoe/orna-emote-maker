# Laporan emote: belajar_putar_1

**Status: SIAP UPLOAD ✅**

![preview](preview.gif)

## Bagian video

- Diambil dari detik **97.07 – 106.1** (otomatis (bagian paling aktif))
- Panjang emote: **9.0 detik** (271 frame, 30 fps)
- Orang yang diambil: **terbesar**
- Sumber: https://www.tiktok.com/@passion4dancing_/video/7516580524039736589
- Orang terlacak di 96% frame video

## Putaran yang diperbaiki otomatis

- Detik 97.07–97.87: putaran penuh (306°)
- Detik 99.8–100.8: putaran penuh (-331°)
- Detik 102.47–103.57: putaran penuh (340°)
- Detik 105.23–106.2: putaran penuh (-332°)

## Validasi emote Roblox

| Cek | Nilai | Batas | Hasil |
|---|---|---|---|
| Durasi (detik) | 9.0 | < 10 | ✅ |
| Gerak tercepat (stud/frame) | 0.845 | < 1.0 | ✅ |
| Geser badan maks (stud) | 0.469 | sekecil mungkin (< 1.0) | ✅ |
| Sambungan loop (°) | 0.0 | kecil = loop mulus | ✅ |
| Kaki meluncur (stud/detik) | 5.05 | kecil (telapak menapak diam) | ⚠️ |
| Tembus (mesh asli patung, % frame) | 0.0 | 0 (mesh asli patung: lengan/kaki masuk badan) | ✅ |
| Tembus badan (% frame, badan blocky + manusia tinggi) | 0.0 | 0 (siku/lengan/tangan masuk badan) | ✅ |
| Lengan/kaki terpelintir (% frame) | 0.0 | 0 (lengan/kaki berputar di porosnya) | ✅ |
| Siku/lutut salah arah (% frame) | 0.4 | 0 (menekuk ke arah salah) | ✅ |
| Gerak patah/kedutan (% frame) | 0.4 | 0 (berputar > 35° per frame) | ✅ |
| Total frame bermasalah (%) | 0.7 | kecil (dicek di badan blocky + manusia tinggi) | ✅ |
| Gerak beda dengan video (% frame, arah/depan-belakang lengan & kaki) | 39.3 | kecil (dibanding gerak di video) | ⚠️ |

**Detik yang paling beda dengan video:** 3-4 (80%), 0-1 (60%), 6-7 (53%) – bisa diperbaiki dengan **Revisi sebagian** di dashboard.

## File

- [`ORNA_belajar_putar_1.rbxanim`](ORNA_belajar_putar_1.rbxanim) – impor di Roblox Studio
- [`ORNA_belajar_putar_1.blend`](ORNA_belajar_putar_1.blend) – opsional, untuk diedit di Blender
- [`preview.mp4`](preview.mp4) – video perbandingan

## Langkah di Roblox Studio

1. Masukkan rig: **Avatar → Karakter → R15 → Block Avatar**.
2. Plugin **RBXMonkey** → klik Rig → **Import Animation from File(s)** → pilih file `.rbxanim`.
3. **Avatar → Editor Klip** → ikon **Editor Kurva** di samping waktu → **Konfirmasi**.
4. **⋯ → Publikasikan di Roblox** → nyalakan **Buat Objek Animasi di Workspace** → **Tipe Animasi: Emote** → **Simpan**.
5. Klik kanan objek **Animation** baru di Workspace → **Simpan ke Roblox** → **Item Avatar / Emote** → pastikan tanpa eror → bayar 80 Robux.

_Dibuat 2026-12-10 02:48 WIB · Blender 5.2.1 LTS_
