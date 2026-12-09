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
- **Tampilan**: Grid, List, atau Tabel (tabel tanpa gambar).
- **Download**: klik model, pilih versi dan file, atur folder tujuan, lalu **Download yang dipilih**. File yang sudah ada di library ditandai dan tidak bisa dipilih lagi.
- **Sensor NSFW**: Blur (default), Sembunyikan (gambar tidak dimuat), atau Tampilkan. Judul dan kreator model NSFW ikut disensor. Tombol 👁 di kartu membuka satu gambar saja.
- **Mode privasi** (tombol atau `Alt+P`): menyensor semua gambar, judul, kreator, dan nama file (modal, antrean, library).
- **Cara menyensor**: bukan sekadar blur CSS. Teks yang disensor diganti titik (`•••`), jadi aslinya tidak ada di tampilan dan tidak bisa terbuka lewat hover. Gambar yang disensor diperkecil jadi ±12 piksel di browser (dari versi terkecil CDN), dan hanya versi mini itu yang dipasang di halaman. Gambar asli baru dimuat kalau kartunya dibuka dengan 👁.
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
