# Laporan emote: orna_emote_viral_03

**Status: SIAP UPLOAD ✅**

![preview](preview.gif)

## Bagian video

- Diambil dari detik **3.47 – 12.9** (otomatis (bagian paling aktif))
- Panjang emote: **9.4 detik** (283 frame, 30 fps)
- Orang yang diambil: **terbesar**
- Orang terlacak di 100% frame video

## Validasi emote Roblox

| Cek | Nilai | Batas | Hasil |
|---|---|---|---|
| Durasi (detik) | 9.4 | < 10 | ✅ |
| Gerak tercepat (stud/frame) | 0.824 | < 1.0 | ✅ |
| Geser badan maks (stud) | 0.405 | sekecil mungkin (< 1.0) | ✅ |
| Sambungan loop (°) | 0.0 | kecil = loop mulus | ✅ |
| Kaki meluncur (stud/detik) | 1.57 | kecil (telapak menapak diam) | ⚠️ |
| Tembus (mesh asli patung, % frame) | 0.0 | 0 (mesh asli patung: lengan/kaki masuk badan) | ✅ |
| Tembus badan (% frame, badan blocky + manusia tinggi) | 0.0 | 0 (siku/lengan/tangan masuk badan) | ✅ |
| Lengan/kaki terpelintir (% frame) | 0.0 | 0 (lengan/kaki berputar di porosnya) | ✅ |
| Siku/lutut salah arah (% frame) | 0.0 | 0 (menekuk ke arah salah) | ✅ |
| Gerak patah/kedutan (% frame) | 0.7 | 0 (berputar > 35° per frame) | ✅ |
| Total frame bermasalah (%) | 0.7 | kecil (dicek di badan blocky + manusia tinggi) | ✅ |
| Gerak beda dengan video (% frame, arah/depan-belakang lengan & kaki) | 21.6 | kecil (dibanding gerak di video) | ✅ |

**Detik yang paling beda dengan video:** 4-5 (40%), 0-1 (37%), 8-9 (37%) – bisa diperbaiki dengan **Revisi sebagian** di dashboard.

## File

- [`ORNA_orna_emote_viral_03.rbxanim`](ORNA_orna_emote_viral_03.rbxanim) – impor di Roblox Studio
- [`ORNA_orna_emote_viral_03.blend`](ORNA_orna_emote_viral_03.blend) – opsional, untuk diedit di Blender
- [`preview.mp4`](preview.mp4) – video perbandingan

## Langkah di Roblox Studio

1. Masukkan rig: **Avatar → Karakter → R15 → Block Avatar**.
2. Plugin **RBXMonkey** → klik Rig → **Import Animation from File(s)** → pilih file `.rbxanim`.
3. **Avatar → Editor Klip** → ikon **Editor Kurva** di samping waktu → **Konfirmasi**.
4. **⋯ → Publikasikan di Roblox** → nyalakan **Buat Objek Animasi di Workspace** → **Tipe Animasi: Emote** → **Simpan**.
5. Klik kanan objek **Animation** baru di Workspace → **Simpan ke Roblox** → **Item Avatar / Emote** → pastikan tanpa eror → bayar 80 Robux.

_Dibuat 2026-12-09 12:42 WIB · Blender 5.2.1 LTS_
