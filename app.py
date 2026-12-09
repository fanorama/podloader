"""PodLoader - download model Civitai / HuggingFace langsung ke pod RunPod.

Jalankan:  python app.py   (port 3300, env PODLOADER_PASS wajib)
Env:
  PODLOADER_PASS   password login (wajib)
  PODLOADER_PORT   default 3300
  COMFY_PATH       folder ComfyUI (default: auto-detect)
  CIVITAI_TOKEN    token API Civitai
  HF_TOKEN         token HuggingFace
  PARALLEL         download bersamaan (default 3)
"""
import asyncio, hashlib, hmac, json, os, re, secrets, shutil, sqlite3, time, uuid
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
import uvicorn


# ---------- config ----------
def pod_env(name: str) -> str:
    """Env proses, fallback ke env PID 1 (RunPod Secrets saat dijalankan manual)."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        for kv in Path("/proc/1/environ").read_bytes().split(b"\0"):
            k, _, v = kv.decode(errors="ignore").partition("=")
            if k == name:
                return v
    except OSError:
        pass
    return ""


def find_comfy() -> Path:
    cand = [pod_env("COMFY_PATH"), "/workspace/runpod-slim/ComfyUI", "/workspace/ComfyUI"]
    for c in cand:
        if c and (Path(c) / "main.py").exists():
            return Path(c)
    raise SystemExit("Folder ComfyUI tidak ketemu, set env COMFY_PATH")


PASSWORD = pod_env("PODLOADER_PASS")
PORT = int(pod_env("PODLOADER_PORT") or 3300)
PARALLEL = int(pod_env("PARALLEL") or 3)
DATA = Path(pod_env("PODLOADER_DATA") or "/workspace/podloader-data")
DATA.mkdir(parents=True, exist_ok=True)
SECRET = (DATA / ".secret").read_text() if (DATA / ".secret").exists() else None
if not SECRET:
    SECRET = secrets.token_hex(32)
    (DATA / ".secret").write_text(SECRET)

FOLDERS = [
    "checkpoints", "diffusion_models", "unet", "text_encoders", "clip", "vae", "vae_approx",
    "loras", "embeddings", "hypernetworks", "controlnet", "clip_vision", "ipadapter",
    "style_models", "upscale_models", "photomaker", "gligen", "ultralytics/bbox",
    "ultralytics/segm", "sams", "configs",
]
CIVITAI_TYPE_MAP = {
    "Checkpoint": "checkpoints", "LORA": "loras", "LoCon": "loras", "DoRA": "loras",
    "TextualInversion": "embeddings", "Hypernetwork": "hypernetworks",
    "Controlnet": "controlnet", "Upscaler": "upscale_models", "VAE": "vae",
    "MotionModule": "animatediff_models",
}
MODEL_EXT = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".sft")


# ---------- db ----------
db = sqlite3.connect(DATA / "jobs.db", check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute("""CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, url TEXT, folder TEXT, filename TEXT, status TEXT,
  size INTEGER, done INTEGER, sha256 TEXT, error TEXT, created REAL, finished REAL)""")
db.execute("UPDATE jobs SET status='queued' WHERE status='downloading'")  # lanjutkan setelah restart
db.commit()


def job_set(jid, **kw):
    cols = ", ".join(f"{k}=?" for k in kw)
    db.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), jid))
    db.commit()


# ---------- auth ----------
def make_token() -> str:
    exp = str(int(time.time()) + 7 * 86400)
    sig = hmac.new(SECRET.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def valid_token(tok: str | None) -> bool:
    if not tok or "." not in tok:
        return False
    exp, sig = tok.split(".", 1)
    good = hmac.new(SECRET.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, good) and exp.isdigit() and int(exp) > time.time()


app = FastAPI(title="PodLoader")


@app.middleware("http")
async def auth(request: Request, call_next):
    open_paths = {"/", "/api/login"}
    if request.url.path not in open_paths and not valid_token(request.cookies.get("pl")):
        return JSONResponse({"detail": "login dulu"}, status_code=401)
    return await call_next(request)


@app.post("/api/login")
async def login(request: Request, response: Response):
    body = await request.json()
    if not PASSWORD or not hmac.compare_digest(str(body.get("password", "")), PASSWORD):
        await asyncio.sleep(1)
        raise HTTPException(401, "password salah")
    response.set_cookie("pl", make_token(), httponly=True, samesite="lax", secure=True, max_age=7 * 86400)
    return {"ok": True}


# ---------- resolve URL ----------
def auth_headers(url: str) -> dict:
    host = urlparse(url).hostname or ""
    if "civitai." in host and pod_env("CIVITAI_TOKEN"):
        return {"Authorization": f"Bearer {pod_env('CIVITAI_TOKEN')}"}
    if "huggingface.co" in host and pod_env("HF_TOKEN"):
        return {"Authorization": f"Bearer {pod_env('HF_TOKEN')}"}
    return {}


def guess_folder(name: str, civ_type: str | None = None) -> str:
    n = name.lower()
    if civ_type and civ_type in CIVITAI_TYPE_MAP:
        f = CIVITAI_TYPE_MAP[civ_type]
        # checkpoint int8/fp8 tanpa CLIP/VAE biasanya diffusion-only
        if f == "checkpoints" and re.search(r"int8|convrot|fp8|nf4|gguf|_unet|diffusion", n):
            return "diffusion_models"
        return f
    rules = [
        (r"\.gguf$|int8|convrot|flux.*(dev|schnell)|wan2|qwen.?image|_unet", "diffusion_models"),
        (r"t5xxl|umt5|clip_[lg]|qwen.*(vl|text)|text_encoder", "text_encoders"),
        (r"vae|ae\.safetensors", "vae"),
        (r"lora|lyco", "loras"),
        (r"esrgan|ultrasharp|upscale|\dx[-_]", "upscale_models"),
        (r"controlnet|control_", "controlnet"),
        (r"yolo|face_yolo|hand_yolo", "ultralytics/bbox"),
        (r"sam_v|sam_h|sam2", "sams"),
    ]
    for pat, f in rules:
        if re.search(pat, n):
            return f
    return "checkpoints"


def civitai_files(raw_files: list, ctype: str | None, base: str, vid, want_file: str | None = None) -> list:
    """Ubah daftar file Civitai ke format PodLoader (dipakai resolve & browse)."""
    files = []
    for f in raw_files:
        if want_file and str(f.get("id")) != want_file:
            continue
        meta = f.get("metadata") or {}
        label = " ".join(str(x) for x in [meta.get("fp"), meta.get("size"), meta.get("format")] if x)
        files.append({
            "name": f["name"],
            "size": int((f.get("sizeKB") or 0) * 1024),
            "url": f.get("downloadUrl") or f"{base}/api/download/models/{vid}",
            "folder": guess_folder(f["name"], ctype),
            "sha256": ((f.get("hashes") or {}).get("SHA256") or "").lower(),
            "label": label + (" (primary)" if f.get("primary") else ""),
            "type": f.get("type"),
        })
    # file non-model (training data dll) ke bawah
    files.sort(key=lambda x: x["type"] != "Model")
    return files


async def resolve(url: str) -> dict:
    """Kembalikan {source, title, files:[{name,size,url,folder,sha256,label}]}."""
    url = url.strip()
    u = urlparse(url)
    host = u.hostname or ""
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        # ---- Civitai ----
        if re.fullmatch(r"civitai\.(com|red)", host.replace("www.", "")) or re.fullmatch(r"\d+", url):
            base = f"https://{host.replace('www.', '')}" if host else "https://civitai.com"
            q = parse_qs(u.query)
            vid = None
            if m := re.search(r"/api/download/models/(\d+)", u.path):
                vid = m.group(1)
            elif "modelVersionId" in q:
                vid = q["modelVersionId"][0]
            elif re.fullmatch(r"\d+", url):
                vid = url
            elif m := re.search(r"/models/(\d+)", u.path):
                r = await c.get(f"{base}/api/v1/models/{m.group(1)}", headers=auth_headers(base))
                r.raise_for_status()
                vid = str(r.json()["modelVersions"][0]["id"])
            if not vid:
                raise HTTPException(400, "Link Civitai tidak dikenali")
            r = await c.get(f"{base}/api/v1/model-versions/{vid}", headers=auth_headers(base))
            if r.status_code != 200:
                raise HTTPException(r.status_code, f"Civitai API: {r.text[:200]}")
            v = r.json()
            ctype = (v.get("model") or {}).get("type")
            files = civitai_files(v.get("files", []), ctype, base, vid, q.get("fileId", [None])[0])
            title = f"{(v.get('model') or {}).get('name', '')} — {v.get('name', '')} [{ctype} · {v.get('baseModel', '')}]"
            return {"source": "civitai", "title": title, "files": files}

        # ---- HuggingFace ----
        if host.endswith("huggingface.co"):
            m = re.match(r"/([^/]+/[^/]+)(?:/(?:resolve|blob)/([^/]+)/(.+))?", u.path)
            if not m:
                raise HTTPException(400, "Link HuggingFace tidak dikenali")
            repo, rev, path = m.group(1), m.group(2) or "main", m.group(3)
            if path:
                path = unquote(path)
                dl = f"https://huggingface.co/{repo}/resolve/{rev}/{path}"
                h = await c.head(dl, headers=auth_headers(dl))
                size = int(h.headers.get("x-linked-size") or h.headers.get("content-length") or 0)
                sha = (h.headers.get("x-linked-etag") or "").strip('"')
                name = path.split("/")[-1]
                return {"source": "huggingface", "title": f"{repo}/{path}", "files": [{
                    "name": name, "size": size, "url": dl, "folder": guess_folder(name),
                    "sha256": sha if len(sha) == 64 else "", "label": rev}]}
            # repo: daftar file model
            r = await c.get(f"https://huggingface.co/api/models/{repo}/tree/{rev}?recursive=true",
                            headers=auth_headers("https://huggingface.co"))
            if r.status_code != 200:
                raise HTTPException(r.status_code, f"HF API: {r.text[:200]}")
            files = []
            for f in r.json():
                if f.get("type") == "file" and f["path"].lower().endswith(MODEL_EXT):
                    lfs = f.get("lfs") or {}
                    files.append({
                        "name": f["path"].split("/")[-1], "size": f.get("size", 0),
                        "url": f"https://huggingface.co/{repo}/resolve/{rev}/{f['path']}",
                        "folder": guess_folder(f["path"]), "sha256": lfs.get("oid", ""), "label": f["path"]})
            return {"source": "huggingface", "title": repo, "files": files}

        # ---- URL langsung ----
        name = unquote(u.path.split("/")[-1]) or "download.bin"
        return {"source": "direct", "title": url, "files": [{
            "name": name, "size": 0, "url": url, "folder": guess_folder(name), "sha256": "", "label": "direct"}]}


@app.post("/api/resolve")
async def api_resolve(request: Request):
    body = await request.json()
    try:
        return await resolve(body.get("url", ""))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Gagal ambil metadata: {e}")


# ---------- browse Civitai ----------
BROWSE_TYPES = {"Checkpoint", "LORA", "LoCon", "DoRA", "TextualInversion", "Hypernetwork",
                "Controlnet", "Upscaler", "VAE", "MotionModule", "Poses", "Wildcards", "Other"}
BROWSE_SORTS = {"Highest Rated", "Most Downloaded", "Newest"}
BROWSE_PERIODS = {"AllTime", "Year", "Month", "Week", "Day"}


def thumb_url(img: dict | None) -> dict | None:
    """URL thumbnail kecil dari CDN Civitai (video -> frame diam)."""
    if not img or not img.get("url"):
        return None
    opts = "anim=false,width=450" if img.get("type") == "video" else "width=450"
    url = re.sub(r"/(original=true|width=\d+)/", f"/{opts}/", img["url"], count=1)
    return {"url": url, "nsfw": (img.get("nsfwLevel") or 1) > 2,
            "w": img.get("width"), "h": img.get("height")}


def normalize_models(data: dict, base: str) -> dict:
    """Respons /api/v1/models Civitai -> {items, next} format PodLoader."""
    items = []
    for m in data.get("items", []):
        versions = []
        for v in m.get("modelVersions", []):
            files = civitai_files(v.get("files", []), m.get("type"), base, v["id"])
            if not files:
                continue
            versions.append({
                "id": v["id"], "name": v.get("name", ""), "base": v.get("baseModel", ""),
                "published": v.get("publishedAt"), "early": v.get("availability") == "EarlyAccess",
                "words": (v.get("trainedWords") or [])[:12],
                "thumb": thumb_url((v.get("images") or [None])[0]), "files": files,
            })
        if not versions:
            continue
        st = m.get("stats") or {}
        items.append({
            "id": m["id"], "name": m.get("name", ""), "type": m.get("type"), "nsfw": bool(m.get("nsfw")),
            "creator": (m.get("creator") or {}).get("username", ""),
            "downloads": st.get("downloadCount", 0), "likes": st.get("thumbsUpCount", 0),
            "tags": [t for t in (m.get("tags") or []) if isinstance(t, str)][:20],
            "url": f"{base}/models/{m['id']}", "thumb": versions[0]["thumb"], "versions": versions,
        })
    return {"items": items, "next": (data.get("metadata") or {}).get("nextCursor")}


@app.get("/api/browse")
async def browse(query: str = "", types: str = "", sort: str = "Most Downloaded", period: str = "AllTime",
                 base_model: str = "", nsfw: bool = False, site: str = "com", cursor: str = "", tag: str = ""):
    if site not in ("com", "red"):
        raise HTTPException(400, "site tidak valid")
    base = f"https://civitai.{site}"
    params: dict = {"limit": 24, "sort": sort if sort in BROWSE_SORTS else "Most Downloaded", "nsfw": str(nsfw).lower()}
    query, tag = query.strip(), tag.strip()[:100]
    if tag:
        params["tag"] = tag  # tag tidak bisa digabung dengan pencarian teks (query kosong -> 0 hasil)
        if period in BROWSE_PERIODS:
            params["period"] = period
    elif query:
        params["query"] = query  # pencarian teks tidak mendukung filter period
    elif period in BROWSE_PERIODS:
        params["period"] = period
    if types in BROWSE_TYPES:
        params["types"] = types
    if base_model.strip():
        params["baseModels"] = base_model.strip()
    if cursor:
        params["cursor"] = cursor
    headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0 PodLoader", **auth_headers(base)}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        try:
            r = await c.get(f"{base}/api/v1/models", params=params, headers=headers)
            if r.status_code in (401, 403, 451) and "Authorization" in headers:
                # token ditolak (atau request bertoken diblokir wilayah, 451): browsing publik tidak butuh token
                headers.pop("Authorization")
                r = await c.get(f"{base}/api/v1/models", params=params, headers=headers)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Gagal menghubungi {base}: {type(e).__name__} {e}")
    if r.status_code == 451:
        raise HTTPException(502, f"{base} memblokir akses dari lokasi pod ini (HTTP 451, pembatasan wilayah). "
                                 "Pakai civitai.com, atau deploy pod di region lain.")  # sudah dicoba tanpa token juga
    if r.status_code != 200:
        body = r.text[:200].replace("\n", " ")
        hint = " (kemungkinan diblokir Cloudflare, coba situs lain .com/.red)" if "<html" in body.lower() else ""
        raise HTTPException(502, f"{base} membalas HTTP {r.status_code}{hint}: {body}")
    try:
        data = r.json()
    except ValueError:
        raise HTTPException(502, f"{base} membalas bukan JSON: {r.text[:120]!r}")
    return normalize_models(data, base)


@app.post("/api/browse/normalize")
async def browse_normalize(request: Request):
    """Browser memanggil API Civitai langsung (lolos blokir wilayah pod), server hanya
    mengubah hasilnya ke format PodLoader (tebakan folder dst.)."""
    body = await request.json()
    site = body.get("site")
    if site not in ("com", "red"):
        raise HTTPException(400, "site tidak valid")
    data = body.get("data")
    if not isinstance(data, dict):
        raise HTTPException(400, "data tidak valid")
    try:
        return normalize_models(data, f"https://civitai.{site}")
    except (KeyError, TypeError, AttributeError):
        raise HTTPException(400, "format data Civitai tidak dikenali")


# ---------- queue / worker ----------
COMFY = find_comfy()
MODELS = COMFY / "models"
queue: asyncio.Queue = asyncio.Queue()
cancel_flags: set[str] = set()


def safe_target(folder: str, filename: str) -> Path:
    folder = folder.strip("/")
    if folder not in FOLDERS and not re.fullmatch(r"[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)?", folder):
        raise HTTPException(400, "folder tidak valid")
    filename = os.path.basename(filename).strip()
    if not filename or filename.startswith("."):
        raise HTTPException(400, "nama file tidak valid")
    target = (MODELS / folder / filename).resolve()
    if MODELS.resolve() not in target.parents:
        raise HTTPException(400, "path tidak valid")
    return target


@app.post("/api/jobs")
async def add_jobs(request: Request):
    body = await request.json()
    added = []
    for f in body.get("files", []):
        target = safe_target(f["folder"], f["name"])
        if target.exists():
            added.append({"name": f["name"], "skipped": "sudah ada"})
            continue
        free = shutil.disk_usage(MODELS).free
        if f.get("size") and f["size"] > free - 1_000_000_000:
            raise HTTPException(507, f"Ruang volume tidak cukup untuk {f['name']}")
        jid = uuid.uuid4().hex[:12]
        db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (jid, f["url"], f["folder"], target.name, "queued", f.get("size") or 0, 0,
                    f.get("sha256", ""), None, time.time(), None))
        db.commit()
        await queue.put(jid)
        added.append({"name": f["name"], "id": jid})
    return {"added": added}


@app.get("/api/jobs")
async def list_jobs():
    rows = db.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 100").fetchall()
    return [dict(r) for r in rows]


@app.delete("/api/jobs/{jid}")
async def cancel_job(jid: str):
    row = db.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()
    if not row:
        raise HTTPException(404)
    if row["status"] in ("queued", "downloading"):
        cancel_flags.add(jid)
        job_set(jid, status="cancelled")
    else:
        db.execute("DELETE FROM jobs WHERE id=?", (jid,)); db.commit()
    return {"ok": True}


async def download(jid: str):
    j = dict(db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
    if j["status"] != "queued":
        return
    target = MODELS / j["folder"] / j["filename"]
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    job_set(jid, status="downloading", error=None)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as c:
            for attempt in range(5):
                start = part.stat().st_size if part.exists() else 0
                headers = auth_headers(j["url"])
                if start:
                    headers["Range"] = f"bytes={start}-"
                try:
                    async with c.stream("GET", j["url"], headers=headers) as r:
                        if r.status_code in (401, 403):
                            raise RuntimeError(f"HTTP {r.status_code}: cek token / izin konten")
                        r.raise_for_status()
                        if start and r.status_code != 206:  # server tidak dukung resume
                            start = 0
                        total = start + int(r.headers.get("content-length") or 0)
                        if total:
                            job_set(jid, size=total)
                        done, last = start, 0.0
                        with open(part, "ab" if start else "wb") as fh:
                            async for chunk in r.aiter_bytes(1 << 20):
                                if jid in cancel_flags:
                                    raise asyncio.CancelledError
                                fh.write(chunk)
                                done += len(chunk)
                                if time.time() - last > 1:
                                    job_set(jid, done=done); last = time.time()
                    break
                except (httpx.TransportError, httpx.RemoteProtocolError) as e:
                    if attempt == 4:
                        raise
                    await asyncio.sleep(3 * (attempt + 1))
        job_set(jid, done=part.stat().st_size, status="verifying")
        if j["sha256"]:
            h = hashlib.sha256()
            with open(part, "rb") as fh:
                while b := await asyncio.to_thread(fh.read, 8 << 20):
                    h.update(b)
            if h.hexdigest().lower() != j["sha256"].lower():
                part.unlink(missing_ok=True)
                raise RuntimeError("SHA256 tidak cocok, file dihapus")
        part.rename(target)
        job_set(jid, status="done", finished=time.time())
        await refresh_comfy()
    except asyncio.CancelledError:
        part.unlink(missing_ok=True)
        job_set(jid, status="cancelled")
    except Exception as e:  # noqa
        job_set(jid, status="error", error=str(e)[:300])
    finally:
        cancel_flags.discard(jid)


async def worker():
    while True:
        jid = await queue.get()
        try:
            await download(jid)
        finally:
            queue.task_done()


async def refresh_comfy():
    """Minta ComfyUI memindai ulang daftar model (tanpa restart)."""
    port = None
    try:
        for p in Path("/proc").iterdir():
            if p.name.isdigit():
                cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
                if "main.py" in cmd and (m := re.search(r"--port[= ](\d+)", cmd)):
                    port = m.group(1); break
    except OSError:
        pass
    port = port or "8188"
    async with httpx.AsyncClient(timeout=10) as c:
        for path in ("/api/models/refresh", "/object_info"):  # object_info memicu rescan cache
            try:
                await c.get(f"http://127.0.0.1:{port}{path}")
            except httpx.HTTPError:
                pass


@app.on_event("startup")
async def startup():
    for r in db.execute("SELECT id FROM jobs WHERE status='queued' ORDER BY created"):
        await queue.put(r["id"])
    for _ in range(PARALLEL):
        asyncio.create_task(worker())


# ---------- library ----------
@app.get("/api/library")
async def library():
    items = []
    for folder in sorted({*FOLDERS, *(p.name for p in MODELS.iterdir() if p.is_dir())}):
        d = MODELS / folder
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            if f.is_file() and f.name.lower().endswith(MODEL_EXT):
                items.append({"folder": folder, "name": f.name, "size": f.stat().st_size, "mtime": f.stat().st_mtime})
    du = shutil.disk_usage(MODELS)
    return {"comfy": str(COMFY), "disk": {"total": du.total, "free": du.free}, "items": items}


@app.delete("/api/library")
async def delete_model(folder: str, name: str):
    target = safe_target(folder, name)
    if not target.exists():
        raise HTTPException(404)
    target.unlink()
    await refresh_comfy()
    return {"ok": True}


@app.get("/api/meta")
async def meta():
    return {"folders": FOLDERS, "civitai_token": bool(pod_env("CIVITAI_TOKEN")),
            "hf_token": bool(pod_env("HF_TOKEN")), "parallel": PARALLEL}


@app.get("/")
async def index():
    return FileResponse(Path(__file__).with_name("index.html"))


if __name__ == "__main__":
    if not PASSWORD:
        raise SystemExit("Set env PODLOADER_PASS dulu")
    print(f"PodLoader: ComfyUI={COMFY}, port={PORT}")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
