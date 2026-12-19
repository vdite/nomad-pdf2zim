"""nomad-pdf2zim: web UI around openZIM nautilus for Project NOMAD.

Upload PDFs, enter a title, build. The finished .zim lands in NOMAD's zim
folder, then NOMAD rescans its Kiwix library and the collection shows up in Kiwix.

User-visible texts are bilingual at the call site: tr("Deutsch", "English"),
switched for the whole app with LANGUAGE=de|en.
"""

import datetime
import html
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
import zipfile
from collections import deque
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_from_directory
from waitress import serve

__version__ = "1.0.1"

ZIM_DIR = Path(os.environ.get("ZIM_DIR", "/zim"))
WORK_DIR = Path(os.environ.get("WORK_DIR", "/work"))
NOMAD_URL = os.environ.get("NOMAD_URL", "http://host.docker.internal:8080").strip().rstrip("/")
KIWIX_PORT = os.environ.get("KIWIX_PORT", "8090")
MAX_UPLOAD_GB = float(os.environ.get("MAX_UPLOAD_GB", "20"))
PUBLISHER = os.environ.get("ZIM_PUBLISHER", "Project NOMAD")
PORT = int(os.environ.get("PORT", "8000"))

MAX_TITLE = 30  # ZIM standard: Title <= 30 characters
MAX_DESCRIPTION = 80  # ZIM standard: Description <= 80 characters
ZIM_PREFIX = "pdf_"
OWN_ZIM = re.compile(r"^pdf_[a-z]+_[a-z0-9-]+_\d{4}-\d{2}\.zim$")
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


# --- language ------------------------------------------------------------------

UI_LANGUAGES = ("de", "en")
_lang = "en"


def parse_language(value: str) -> str:
    """'de', 'DE', 'de_DE.UTF-8', 'de:en' -> 'de'. Anything else -> 'en'."""
    code = (value or "").strip().lower().split(":")[0].split("_")[0].split("-")[0].split(".")[0]
    return code if code in UI_LANGUAGES else "en"


def set_language(value: str) -> None:
    global _lang
    _lang = parse_language(value)


def tr(de: str, en: str) -> str:
    return de if _lang == "de" else en


set_language(os.environ.get("LANGUAGE", "en"))


def content_languages() -> dict[str, tuple[str, str]]:
    """ISO-639-3 code(s) for nautilus -> (label, short code in the ZIM name). UI language first."""
    langs = {
        "deu": (tr("Deutsch", "German"), "de"),
        "eng": (tr("Englisch", "English"), "en"),
        "deu,eng": (tr("Deutsch + Englisch", "German + English"), "mul"),
        "fra": (tr("Französisch", "French"), "fr"),
        "spa": (tr("Spanisch", "Spanish"), "es"),
        "ita": (tr("Italienisch", "Italian"), "it"),
        "nld": (tr("Niederländisch", "Dutch"), "nl"),
    }
    first = "deu" if _lang == "de" else "eng"
    return {first: langs[first], **{k: v for k, v in langs.items() if k != first}}


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(MAX_UPLOAD_GB * 1024**3)
app.config["MAX_FORM_PARTS"] = 20000
app.jinja_env.globals["tr"] = tr

jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
reserved: set[str] = set()  # ZIM file names of uploads still being received (guarded by jobs_lock)
job_queue: "queue.Queue[str]" = queue.Queue()


# --- helpers -----------------------------------------------------------------

def to_ascii(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(UMLAUTS))
    return text.encode("ascii", "ignore").decode()


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", to_ascii(text).lower()).strip("-")
    return slug[:40].strip("-") or tr("sammlung", "collection")


def safe_filename(name: str, index: int) -> str:
    name = Path(name.replace("\\", "/")).name
    stem, ext = os.path.splitext(name)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", to_ascii(stem)).strip("._-")[:120]
    ext = re.sub(r"[^a-z0-9]", "", ext.lower())[:8]
    return f"{stem or f'document-{index + 1}'}{'.' + ext if ext else ''}"


def unique_name(name: str, used: set[str]) -> str:
    candidate, stem, ext, n = name, *os.path.splitext(name), 2
    while candidate.lower() in used:
        candidate = f"{stem}-{n}{ext}"
        n += 1
    used.add(candidate.lower())
    return candidate


def title_from_filename(name: str) -> str:
    stem = os.path.splitext(Path(name.replace("\\", "/")).name)[0]
    return re.sub(r"\s+", " ", re.sub(r"_+", " ", stem)).strip() or tr("Dokument", "Document")


def log(job: dict, line: str) -> None:
    with jobs_lock:
        job["log"].append(line)


def set_status(job: dict, status: str, message: str = "") -> None:
    with jobs_lock:
        job["status"] = status
        job["message"] = message
        if status in ("done", "error"):
            job["finished"] = time.time()


def public_job(job: dict) -> dict:
    return {k: (list(v) if k == "log" else v) for k, v in job.items() if k != "args"}


def error(message: str, code: int = 400):
    return jsonify({"error": message}), code


# --- build -------------------------------------------------------------------

def nomad_rescan() -> dict:
    req = urllib.request.Request(
        f"{NOMAD_URL}/api/zim/rescan-library",
        data=b"{}",
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read() or b"{}")


def build(job: dict) -> None:
    jdir = WORK_DIR / "jobs" / job["id"]
    out_dir = jdir / "out"
    a = job["args"]
    about = jdir / "about.html"
    about.write_text(f"<p>{html.escape(a['description'])}</p>", encoding="utf-8")
    cmd = [
        "nautiluszim",
        "--archive", str(jdir / "content.zip"),
        "--about", str(about),
        "--name", a["name"],
        "--title", job["title"],
        "--description", a["description"],
        "--language", a["language"],
        "--creator", a["creator"],
        "--publisher", PUBLISHER,
        "--tags", "pdf",
        "--output", str(out_dir),
        "--zim-file", job["zim_file"],
        "--pagination", "20",
        "--no-random",
    ]
    # GNU gettext reads LANGUAGE too; the ZIM's labels must follow the content language, not the UI
    env = {k: v for k, v in os.environ.items() if k != "LANGUAGE"}
    set_status(job, "running", tr("nautilus baut die ZIM …", "nautilus is building the ZIM …"))
    log(job, "$ nautiluszim … --zim-file " + job["zim_file"])
    proc = subprocess.Popen(
        cmd, cwd=jdir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    )
    for line in proc.stdout:
        log(job, line.rstrip())
    if proc.wait() != 0:
        raise RuntimeError(tr("nautilus ist mit einem Fehler abgebrochen, Details im Log.",
                              "nautilus failed, see the log for details."))

    built = out_dir / job["zim_file"]
    target = ZIM_DIR / job["zim_file"]
    part = ZIM_DIR / f".{job['zim_file']}.part"
    if target.exists() and not a["replace"]:
        raise RuntimeError(tr(f"{target.name} gibt es inzwischen schon und wurde nicht überschrieben.",
                              f"{target.name} exists by now and was not overwritten."))
    set_status(job, "running", tr("Kopiere die ZIM in die Kiwix-Bibliothek …",
                                  "Copying the ZIM into the Kiwix library …"))
    shutil.copyfile(built, part)
    os.replace(part, target)  # atomic: Kiwix never sees a half-written file
    job["size"] = target.stat().st_size
    log(job, tr("ZIM gespeichert", "ZIM saved") + f": {target.name} ({job['size'] / 1024**2:.1f} MB)")

    if not NOMAD_URL:
        set_status(job, "done", tr("ZIM gespeichert. Kein NOMAD_URL gesetzt, also bitte selbst in die Kiwix-Bibliothek aufnehmen.",
                                   "ZIM saved. NOMAD_URL is not set, so add it to your Kiwix library yourself."))
        return
    set_status(job, "running", tr("NOMAD scannt die Kiwix-Bibliothek neu …",
                                  "NOMAD is rescanning the Kiwix library …"))
    try:
        result = nomad_rescan()
        log(job, tr("NOMAD-Rescan: {n} ZIMs in der Bibliothek",
                    "NOMAD rescan: {n} ZIMs in the library").format(n=result.get("after", "?")))
        set_status(job, "done", tr("Fertig, die Sammlung ist in Kiwix.", "Done, the collection is in Kiwix."))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log(job, tr("NOMAD-Rescan fehlgeschlagen", "NOMAD rescan failed") + f": {exc}")
        set_status(job, "done", tr(
            "ZIM ist fertig, aber NOMAD war nicht erreichbar. Bitte in NOMAD unter "
            "Settings → Content Manager auf „Rescan Library“ klicken.",
            "The ZIM is ready, but NOMAD could not be reached. In NOMAD, go to "
            "Settings → Content Manager and click “Rescan Library”.",
        ))


def worker() -> None:
    while True:
        job_id = job_queue.get()
        job = jobs.get(job_id)
        if job is None:
            continue
        try:
            build(job)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            log(job, tr("FEHLER", "ERROR") + f": {exc}")
            set_status(job, "error", str(exc))
        finally:
            shutil.rmtree(WORK_DIR / "jobs" / job_id, ignore_errors=True)
            (ZIM_DIR / f".{job['zim_file']}.part").unlink(missing_ok=True)


def prune_jobs() -> None:
    with jobs_lock:
        finished = sorted(
            (j for j in jobs.values() if j["status"] in ("done", "error")),
            key=lambda j: j["created"],
        )
        for job in finished[:-20]:
            jobs.pop(job["id"], None)


# --- routes ------------------------------------------------------------------

@app.get("/")
def index():
    return render_template(
        "index.html",
        ui_lang=_lang,
        languages=content_languages(),
        kiwix_port=KIWIX_PORT,
        max_title=MAX_TITLE,
        max_description=MAX_DESCRIPTION,
        max_upload_gb=MAX_UPLOAD_GB,
        version=__version__,
    )


@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/api/jobs")
def list_jobs():
    with jobs_lock:
        data = [public_job(j) for j in sorted(jobs.values(), key=lambda j: -j["created"])]
    return jsonify(data)


@app.get("/api/zims")
def list_zims():
    zims = []
    for path in ZIM_DIR.glob(f"{ZIM_PREFIX}*.zim"):
        if OWN_ZIM.match(path.name):
            st = path.stat()
            zims.append({"file": path.name, "size": st.st_size, "mtime": st.st_mtime})
    return jsonify(sorted(zims, key=lambda z: -z["mtime"]))


@app.get("/download/<name>")
def download(name: str):
    if not OWN_ZIM.match(name) or not (ZIM_DIR / name).is_file():
        abort(404)
    return send_from_directory(ZIM_DIR, name, as_attachment=True)


@app.post("/api/jobs")
def create_job():
    try:
        meta = json.loads(request.form.get("meta") or "{}")
    except ValueError:
        return error(tr("Ungültige Formulardaten.", "Invalid form data."))
    uploads = [f for f in request.files.getlist("files") if f and f.filename]
    if not uploads:
        return error(tr("Bitte mindestens eine Datei auswählen.", "Please select at least one file."))

    title = str(meta.get("title") or "").strip()
    if not title:
        return error(tr("Bitte einen Titel für die Sammlung eingeben.", "Please enter a title for the collection."))
    if len(title) > MAX_TITLE:
        return error(tr(f"Der Titel darf höchstens {MAX_TITLE} Zeichen lang sein.",
                        f"The title can be at most {MAX_TITLE} characters long."))
    description = str(meta.get("description") or "").strip() or tr(
        f"Sammlung mit {len(uploads)} Dokumenten", f"Collection of {len(uploads)} documents")
    if len(description) > MAX_DESCRIPTION:
        return error(tr(f"Die Beschreibung darf höchstens {MAX_DESCRIPTION} Zeichen lang sein.",
                        f"The description can be at most {MAX_DESCRIPTION} characters long."))
    languages = content_languages()
    language = str(meta.get("language") or next(iter(languages)))
    if language not in languages:
        return error(tr("Unbekannte Sprache.", "Unknown language."))
    creator = str(meta.get("creator") or "").strip()[:100] or tr("Unbekannt", "Unknown")
    replace = bool(meta.get("replace"))

    name = f"{ZIM_PREFIX}{languages[language][1]}_{slugify(title)}"
    zim_file = f"{name}_{datetime.date.today():%Y-%m}.zim"
    # Check and reserve the file name in one step, so two uploads with the same title can't both pass
    with jobs_lock:
        busy = zim_file in reserved or any(
            j["zim_file"] == zim_file and j["status"] in ("queued", "running") for j in jobs.values()
        )
        exists = (ZIM_DIR / zim_file).exists()
        if not busy and (replace or not exists):
            reserved.add(zim_file)
    if busy:
        return error(tr(f"{zim_file} wird gerade schon hochgeladen oder gebaut.",
                        f"{zim_file} is already being uploaded or built."), 409)
    if exists and not replace:
        return error(tr(
            f"{zim_file} gibt es schon. Anderen Titel wählen oder „Vorhandene ZIM ersetzen“ anhaken.",
            f"{zim_file} already exists. Choose another title or tick “Replace existing ZIM”.",
        ), 409)

    job_id = uuid.uuid4().hex[:12]
    jdir = WORK_DIR / "jobs" / job_id
    items = meta.get("items") if isinstance(meta.get("items"), list) else []
    used = {"collection.json", "about.html"}
    collection = []
    try:
        jdir.mkdir(parents=True)
        with zipfile.ZipFile(jdir / "content.zip", "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
            for i, upload in enumerate(uploads):
                info = items[i] if i < len(items) and isinstance(items[i], dict) else {}
                fname = unique_name(safe_filename(upload.filename, i), used)
                with zf.open(fname, "w", force_zip64=True) as dst:
                    shutil.copyfileobj(upload.stream, dst, 1024 * 1024)
                collection.append({
                    "title": (str(info.get("title") or "").strip() or title_from_filename(upload.filename))[:200],
                    "authors": str(info.get("author") or "").strip()[:200],
                    "description": "",
                    "files": [fname],
                })
            collection.sort(key=lambda e: e["title"].casefold())
            zf.writestr("collection.json", json.dumps(collection, ensure_ascii=False, indent=1))
    except Exception:
        shutil.rmtree(jdir, ignore_errors=True)
        with jobs_lock:
            reserved.discard(zim_file)
        raise

    job = {
        "id": job_id,
        "title": title,
        "zim_file": zim_file,
        "files": len(collection),
        "status": "queued",
        "message": tr("Wartet auf den Start …", "Waiting to start …"),
        "created": time.time(),
        "finished": None,
        "size": None,
        "log": deque(maxlen=300),
        "args": {"name": name, "description": description, "language": language, "creator": creator,
                 "replace": replace},
    }
    with jobs_lock:
        jobs[job_id] = job  # from here on the job itself blocks the name
        reserved.discard(zim_file)
    prune_jobs()
    job_queue.put(job_id)
    return jsonify(public_job(job)), 201


@app.errorhandler(413)
def too_large(_exc):
    return error(tr(f"Upload zu groß (Limit {MAX_UPLOAD_GB:g} GB, einstellbar über MAX_UPLOAD_GB).",
                    f"Upload too large (limit {MAX_UPLOAD_GB:g} GB, set MAX_UPLOAD_GB to change it)."), 413)


def main() -> None:
    ZIM_DIR.mkdir(parents=True, exist_ok=True)
    for sub in ("jobs", "tmp"):  # leftovers from a crash or restart
        shutil.rmtree(WORK_DIR / sub, ignore_errors=True)
        (WORK_DIR / sub).mkdir(parents=True, exist_ok=True)
    for part in ZIM_DIR.glob(f".{ZIM_PREFIX}*.part"):
        part.unlink(missing_ok=True)
    tempfile.tempdir = str(WORK_DIR / "tmp")  # big uploads are buffered here, not in the container layer

    threading.Thread(target=worker, daemon=True).start()
    print(f"nomad-pdf2zim {__version__} on port {PORT} (LANGUAGE={_lang}, ZIM_DIR={ZIM_DIR}, "
          f"NOMAD_URL={NOMAD_URL or '-'})", flush=True)
    serve(
        app,
        host="0.0.0.0",
        port=PORT,
        threads=8,
        max_request_body_size=int(MAX_UPLOAD_GB * 1024**3),
        channel_timeout=600,
    )


if __name__ == "__main__":
    main()
