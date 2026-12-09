# PodLoader

Web app kecil untuk mendownload model dari **Civitai** (`.com` / `.red`) dan **HuggingFace** langsung ke folder ComfyUI di pod RunPod.

- **Browse Civitai**: cari model langsung di app, tanpa buka Civitai dulu (lihat bagian di bawah)
- Varian file (bf16, int8, dst.) dari API Civitai, folder model otomatis (bisa diganti)
- Antrean paralel, resume, retry, verifikasi SHA256, cek sisa ruang volume
- Library model: lihat & hapus
- Login password (cookie)

## Browse Civitai

Tab **Browse Civitai** adalah tab default. Cari model, pilih versi & file, lalu download ke folder ComfyUI.

- **Pencarian**: kata kunci, tipe (Checkpoint, LoRA, ...), base model, urutan, periode, situs `civitai.com` / `civitai.red`, dan opsi **Cari NSFW**. Periode tidak berlaku untuk pencarian teks (batasan API Civitai).
- **Filter tag**: baris kategori yang sama dengan Civitai (All, Character, Style, Concept, Clothing, Base Model, Background, Tool, Poses, Assets, Vehicle, Buildings, Objects, Action, Animal). Tombol **Tag populer** membuka 100 tag teratas Civitai (urutan sama dengan situs), dan kotak **Cari tag** mencari tag apa pun. Tag di dalam modal model juga bisa diklik untuk memfilter. Tag bisa digabung dengan kata kunci, tipe, base model, urutan, dan periode (periode hanya berlaku tanpa kata kunci): memilih tag tidak mengosongkan kata kunci, jadi hasilnya model yang cocok dengan judul **dan** tag.
- **Tampilan**: Grid, List, atau Tabel (tabel tanpa gambar).
- **Download**: klik model, pilih versi dan file, atur folder tujuan, lalu **Download yang dipilih**. File yang sudah ada di library ditandai dan tidak bisa dipilih lagi.
- **Sensor NSFW**: Blur (default), Sembunyikan (gambar tidak dimuat), atau Tampilkan. Judul dan kreator model NSFW ikut di-blur. Tombol 👁 di kartu membuka satu gambar saja.
- **Mode privasi** (tombol atau `Alt+P`): blur semua gambar, judul, kreator, dan nama file (modal, antrean, library).
- **Buka saat hover** (centang, default aktif): yang di-blur menjadi jelas selama kursor di atas kartu/baris/teks, lalu blur lagi saat kursor pergi (efek fokus / unfokus). Matikan centang ini kalau ingin blur tetap, hanya terbuka lewat 👁. Di layar sentuh (tanpa hover), pakai 👁.
- Pilihan tampilan & privasi disimpan di `localStorage` browser.

Cara kerja: pencarian dipanggil **langsung dari browser** ke API Civitai tanpa token, lalu hasilnya dirapikan server (tebakan folder). Karena itu tidak kena blokir wilayah pod (HTTP 451 untuk request bertoken dan `.red` dari beberapa region RunPod). Kalau panggilan langsung gagal, otomatis lewat server (`/api/browse`). Download tetap dari pod memakai `CIVITAI_TOKEN`, dan token tidak pernah dikirim ke browser.

## Pasang di RunPod

1. Env template (pakai RunPod Secrets):
   ```
   PODLOADER_PASS = {{ RUNPOD_SECRET_podloader_pass }}
   CIVITAI_TOKEN  = {{ RUNPOD_SECRET_civitai_token }}
   HF_TOKEN       = {{ RUNPOD_SECRET_hf_token }}   # opsional
   ```
2. Expose HTTP port `3300`.
3. Container Start Command, sebelum start script template:
   ```
   cd /workspace; [ -f podloader-boot.sh ] || wget -q https://raw.githubusercontent.com/fanorama/podloader/main/podloader-boot.sh; (nohup bash podloader-boot.sh >/dev/null 2>&1 &); <start script template>
   ```
4. Buka `https://<POD_ID>-3300.proxy.runpod.net`.

Setiap pod start, kode di-update otomatis dari branch `main`.

## Env

| Env | Default | Keterangan |
|---|---|---|
| `PODLOADER_PASS` | – | Password login (wajib) |
| `PODLOADER_PORT` | `3300` | Port web |
| `COMFY_PATH` | auto | Folder ComfyUI |
| `CIVITAI_TOKEN` / `HF_TOKEN` | – | Token API |
| `PARALLEL` | `3` | Download bersamaan |
| `PODLOADER_REPO` / `PODLOADER_BRANCH` | repo ini / `main` | Sumber kode |

## Jalankan lokal

```bash
pip install -r requirements.txt
PODLOADER_PASS=test COMFY_PATH=/path/ke/ComfyUI python app.py
```
