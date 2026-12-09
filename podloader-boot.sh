#!/usr/bin/env bash
# Pasang & jalankan PodLoader (port 3300) saat pod start.
# Kode diambil dari repo GitHub (git clone / git pull).
REPO=${PODLOADER_REPO:-https://github.com/fanorama/podloader.git}
BRANCH=${PODLOADER_BRANCH:-main}
DIR=/workspace/podloader
LOG=/workspace/podloader.log
exec >>"$LOG" 2>&1
cd /workspace || exit 1
echo "=== podloader $(date) ==="

# Clone / update kode (tetap pakai versi lokal kalau gagal)
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q origin "$BRANCH" && git -C "$DIR" reset -q --hard "origin/$BRANCH" \
    && echo "update: $(git -C "$DIR" log -1 --format='%h %s')" || echo "git pull gagal, pakai versi lokal"
else
  git clone -q --depth 1 -b "$BRANCH" "$REPO" "$DIR" || { echo "git clone gagal: $REPO"; exit 1; }
fi

# venv terpisah, tidak menyentuh Python ComfyUI
VENV=/workspace/podloader-venv
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV" || { apt-get update -qq && apt-get install -y -qq python3-venv && python3 -m venv "$VENV"; }
fi
"$VENV/bin/pip" install -q -r "$DIR/requirements.txt"

pgrep -f "$DIR/app.py" >/dev/null && { echo "sudah jalan"; exit 0; }

# Tunggu folder ComfyUI ada
for i in $(seq 1 120); do
  [ -f /workspace/runpod-slim/ComfyUI/main.py ] || [ -f /workspace/ComfyUI/main.py ] || [ -n "$COMFY_PATH" ] && break
  sleep 5
done

nohup "$VENV/bin/python" "$DIR/app.py" >> "$LOG" 2>&1 &
echo "PodLoader jalan di port ${PODLOADER_PORT:-3300}"
