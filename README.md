# PodLoader

Web app kecil untuk mendownload model dari **Civitai** (`.com` / `.red`) dan **HuggingFace** langsung ke folder ComfyUI di pod RunPod.

- **Browse Civitai**: cari model langsung di app (filter tipe, base model, urutan, periode, `.com`/`.red`, NSFW), pilih versi & file, lalu download. Pencarian dipanggil langsung dari browser ke Civitai (tanpa token, jadi tidak kena blokir wilayah pod seperti HTTP 451 di `.red`); kalau gagal, otomatis lewat server. Download tetap dari pod memakai `CIVITAI_TOKEN`, token tidak pernah sampai ke browser
- Varian file (bf16, int8, dst.) dari API Civitai, folder model otomatis (bisa diganti)
- Antrean paralel, resume, retry, verifikasi SHA256, cek sisa ruang volume
- Library model: lihat & hapus
- Login password (cookie)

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
