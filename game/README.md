# Game Roblox "ORNA Dance Viral" (place 80381610028330)

Sumber game yang dipakai perekam video otomatis (`scripts/record_video.py` membuka game ini lewat deeplink + launchData).

## Isi
- `ORNA KUY Dance Showcase.rbxmx` — paket siap pasang: ServerScriptService → klik kanan → **Insert from File**.
- `src/` — kode sumber (Server, Client, Config, Locations). Paket dibuat ulang dengan `tools/package.py`.
- `assets/` — model untuk **File → Import 3D** di Studio:
  - `GarageWorld.fbx` — bangunan Garasi Malam bertekstur (dinding beton, grafiti, pilar, plafon, aspal, latar kota).
  - `GarageCars.fbx` — 2 mobil (cat bodi rata) / `GarageCars tekstur asli.fbx` — tekstur Tripo asli. Pakai salah satu.
  - `GrandPiano.fbx`, `SakuraTree.fbx` — dunia Lautan Piano.
- `tools/` — skrip Blender/Python pembuat tekstur & model.

## Lokasi
Dipilih di menu game atau dashboard (job `location`): `ocean` = Lautan Piano, `garage` = Garasi Malam.
Lokasi yang tidak dipilih tidak dibangun/ditampilkan (ringan).

## Setelah mengubah game
Pasang paket + impor aset di Studio, lalu **Publish to Roblox**. Perekam selalu memakai versi yang sudah di-publish.
