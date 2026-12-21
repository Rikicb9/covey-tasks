#!/usr/bin/env python3
"""Covey weekly backup: exports Notas + Covey Tasks from Supabase into a folder that can be
(a) restored into the app with restaurar.py and (b) opened in Word or Google Docs (.docx / .html).

Runs in GitHub Actions (.github/workflows/backup.yml). Python 3 standard library only; needs
`pandoc` (for .docx) and `7z` (encryption) on the machine.

Environment:
  SUPABASE_URL, SUPABASE_ANON_KEY         project + public key (read from index.html if unset)
  SUPABASE_BACKUP_EMAIL / _PASSWORD       the read-only backup account (see setup.sql)
  BACKUP_ARCHIVE_PASSWORD                 password of the encrypted .7z (keep it in your password manager)
  BACKUP_UPLOAD_URL, BACKUP_UPLOAD_TOKEN  Apps Script web app that saves the .7z in Google Drive (optional)
Usage: python3 backup.py <output-dir>     → <output-dir>/covey-backup-YYYY-MM-DD.7z
"""
import base64, datetime as dt, html, json, os, re, shutil, subprocess, sys, unicodedata, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORMAT = 1
BUCKET = "note-images"
TABLES = ["folders", "notes", "note_versions", "covey_state"]


def log(*a):
    print(*a, flush=True)


def die(msg):
    print("ERROR: " + msg, file=sys.stderr, flush=True)
    sys.exit(1)


def app_config():
    """SB_URL / SB_ANON from the environment, else from index.html (the public anon key the app already ships)."""
    url, anon = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_ANON_KEY")
    if url and anon:
        return url.rstrip("/"), anon
    src = (HERE.parent.parent / "index.html").read_text(encoding="utf-8")
    u = re.search(r"SB_URL\s*=\s*['\"]([^'\"]+)['\"]", src)
    k = re.search(r"SB_ANON\s*=\s*['\"]([^'\"]+)['\"]", src)
    if not (u and k):
        die("SUPABASE_URL / SUPABASE_ANON_KEY not set and not found in index.html")
    return (url or u.group(1)).rstrip("/"), anon or k.group(1)


class Supa:
    def __init__(self, url, anon):
        self.url, self.anon, self.token = url, anon, None

    def req(self, method, path, body=None, headers=None, raw=False):
        h = {"apikey": self.anon, "Authorization": "Bearer " + (self.token or self.anon)}
        h.update(headers or {})
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        r = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                out = resp.read()
                return out if raw else (json.loads(out) if out else None)
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            raise RuntimeError(f"{method} {path.split('?')[0]} → HTTP {e.code}: {msg}") from None

    def sign_in(self, email, password):
        j = self.req("POST", "/auth/v1/token?grant_type=password", {"email": email, "password": password})
        self.token = j["access_token"]
        return j["user"]["id"]

    def rows(self, table):
        out, step = [], 500
        while True:
            q = f"/rest/v1/{table}?select=*&order=user_id&limit={step}&offset={len(out)}"
            page = self.req("GET", q)
            out += page
            if len(page) < step:
                return out

    def list_images(self, prefix=""):
        """All object paths under prefix (folders are listed recursively)."""
        paths, offset = [], 0
        while True:
            items = self.req("POST", f"/storage/v1/object/list/{BUCKET}",
                             {"prefix": prefix, "limit": 1000, "offset": offset, "sortBy": {"column": "name", "order": "asc"}})
            for it in items:
                p = (prefix + "/" if prefix else "") + it["name"]
                if it.get("id") is None:  # a folder
                    paths += self.list_images(p)
                else:
                    paths.append(p)
            if len(items) < 1000:
                return paths
            offset += 1000

    def image(self, path):
        return self.req("GET", f"/storage/v1/object/authenticated/{BUCKET}/{urllib.parse.quote(path)}", raw=True)


# ---------- readable copies (.html / .docx) ----------
MIME = {"webp": "image/webp", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif"}


def safe_name(s, fallback):
    s = unicodedata.normalize("NFC", (s or "").strip()) or fallback
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", s).strip(" .")
    return (s or fallback)[:80]


def note_title(n):
    if (n.get("title") or "").strip():
        return n["title"].strip()
    text = re.sub(r"<[^>]+>", " ", n.get("body") or "")
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text[:60] or "Sin título"


def readable_body(body, img_src):
    """The app's HTML → plain portable HTML: images inline, ticks for checklists, indents as margins."""
    b = body or ""

    def img(m):
        tag = m.group(0)
        p = re.search(r'data-img="([^"]+)"', tag)
        src = img_src(html.unescape(p.group(1))) if p else None
        return f'<img src="{src}" alt="" style="max-width:100%">' if src else "<p>[imagen no disponible]</p>"
    b = re.sub(r"<img\b[^>]*>", img, b)
    b = re.sub(r'<li([^>]*)data-done="true"([^>]*)>', r"<li\1\2>☑ ", b)
    b = re.sub(r'<li([^>]*)data-done="false"([^>]*)>', r"<li\1\2>☐ ", b)
    b = re.sub(r'(<(p|h1|h2|h3|ul|ol)\b[^>]*?)\sdata-indent="(\d)"', lambda m: f'{m.group(1)} style="margin-left:{int(m.group(3)) * 2}em"', b)
    b = re.sub(r'\sdata-(x|y|w|h|ui|up|img)="[^"]*"', "", b)
    return b


PAGE = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font:15px/1.55 Calibri,Arial,sans-serif;max-width:820px;margin:32px auto;padding:0 16px;color:#1c1917}}
h1.nt{{font-size:24px;margin:0 0 4px}}.meta{{color:#78716c;font-size:12px;margin-bottom:18px}}
img{{max-width:100%;height:auto}}hr.nb{{border:0;border-top:1px solid #ddd;margin:32px 0}}
.float{{border:1px solid #e7e5e4;border-radius:8px;padding:8px 12px;margin:10px 0}}</style></head><body>
{content}</body></html>"""


def note_html(n, folder_path, img_src):
    meta = " · ".join(x for x in [
        folder_path or "Inbox",
        ("Etiquetas: " + ", ".join(n.get("tags") or [])) if n.get("tags") else "",
        "Editada " + (n.get("updated_at") or "")[:16].replace("T", " "),
    ] if x)
    return (f'<h1 class="nt">{html.escape(note_title(n))}</h1><div class="meta">{html.escape(meta)}</div>'
            + readable_body(n.get("body"), img_src))


def tasks_html(state):
    data = (state or {}).get("data") or {}
    out = ['<h1 class="nt">Tareas (Covey Tasks)</h1>',
           f'<div class="meta">Copia del {html.escape((state or {}).get("updated_at", "")[:16].replace("T", " "))}</div>']
    Q = {1: "Q1 urgente e importante", 2: "Q2 importante", 3: "Q3 urgente", 4: "Q4 ni urgente ni importante"}
    for lst in data.get("lists") or []:
        out.append(f"<h2>{html.escape(str(lst.get('icon') or ''))} {html.escape(str(lst.get('name') or 'Lista'))}</h2><ul>")
        for t in lst.get("tasks") or []:
            extra = [Q.get(t.get("q"), "")] if t.get("q") else []
            if t.get("star"):
                extra.append("★")
            line = f"{'☑' if t.get('done') else '☐'} {html.escape(str(t.get('text') or ''))}"
            if extra:
                line += f' <span style="color:#78716c">({html.escape(" · ".join(x for x in extra if x))})</span>'
            subs = "".join(f"<li>{'☑' if s.get('done') else '☐'} {html.escape(str(s.get('text') or ''))}</li>" for s in t.get("subs") or [])
            notes = f'<div style="color:#57534e">{html.escape(str(t.get("notes")))}</div>' if t.get("notes") else ""
            out.append(f"<li>{line}{notes}{'<ul>' + subs + '</ul>' if subs else ''}</li>")
        out.append("</ul>")
    return "".join(out)


def to_docx(html_file, docx_file, resource_dir):
    if not shutil.which("pandoc"):
        return False
    r = subprocess.run(["pandoc", str(html_file), "-f", "html", "-t", "docx", "-o", str(docx_file),
                        "--resource-path", str(resource_dir)], capture_output=True, text=True)
    if r.returncode:
        log(f"  pandoc failed for {html_file.name}: {r.stderr[:200]}")
    return r.returncode == 0


def build(out, data, images, source=None):
    """Write the backup folder. data = {table: rows}, images = {path: bytes}."""
    if out.exists():
        shutil.rmtree(out)
    (out / "datos").mkdir(parents=True)
    for t, rows in data.items():
        (out / "datos" / f"{t}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for p, b in images.items():
        f = out / "imagenes" / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b)

    def data_uri(p):
        b = images.get(p)
        if b is None:
            return None
        return f"data:{MIME.get(p.rsplit('.', 1)[-1].lower(), 'image/webp')};base64,{base64.b64encode(b).decode()}"

    def file_uri(p):  # for pandoc (.docx): local files; pandoc can't read WebP into Word, so convert when possible
        return "imagenes/" + p if p in images else None

    folders = {f["id"]: f for f in data.get("folders", [])}

    def fpath(fid):
        parts, seen = [], set()
        while fid and fid in folders and fid not in seen:
            seen.add(fid)
            parts.insert(0, safe_name(folders[fid].get("name"), "Carpeta"))
            fid = folders[fid].get("parent_id")
        return "/".join(parts)

    notes = sorted(data.get("notes", []), key=lambda n: (fpath(n.get("folder_id")), note_title(n).lower()))
    used, all_parts = set(), []
    for n in notes:
        fp = fpath(n.get("folder_id"))
        d = out / "notas" / (fp or "Inbox")
        d.mkdir(parents=True, exist_ok=True)
        base = safe_name(note_title(n), "Nota")
        name, k = base, 2
        while (d / name).as_posix().lower() in used:
            name, k = f"{base} ({k})", k + 1
        used.add((d / name).as_posix().lower())
        (d / f"{name}.html").write_text(PAGE.format(title=html.escape(note_title(n)), content=note_html(n, fp, data_uri)), encoding="utf-8")
        all_parts.append(note_html(n, fp, file_uri))
    tasks = (data.get("covey_state") or [None])[0]
    (out / "tareas").mkdir(exist_ok=True)
    (out / "tareas" / "Tareas Covey.html").write_text(PAGE.format(title="Tareas Covey", content=tasks_html(tasks)), encoding="utf-8")

    # One document with every note, for Word / Google Docs
    webp = [p for p in images if p.lower().endswith(".webp")]
    if webp and shutil.which("dwebp") is None and shutil.which("convert") is None:
        log("  note: no WebP converter, images in the .docx may be missing (the .html files have them)")
    conv = {}
    for p in webp:  # Word doesn't show WebP: give pandoc PNG copies
        src, dst = out / "imagenes" / p, out / "_docx_img" / (p + ".png")
        dst.parent.mkdir(parents=True, exist_ok=True)
        tool = ["dwebp", str(src), "-o", str(dst)] if shutil.which("dwebp") else ["convert", str(src), str(dst)] if shutil.which("convert") else None
        if tool and subprocess.run(tool, capture_output=True).returncode == 0:
            conv[p] = "_docx_img/" + p + ".png"
    joined = '<hr class="nb">'.join(all_parts)
    for p, png in conv.items():
        joined = joined.replace(f'src="imagenes/{p}"', f'src="{png}"')
    allf = out / "Todas las notas.html"
    allf.write_text(PAGE.format(title="Todas las notas", content=joined), encoding="utf-8")
    ok1 = to_docx(allf, out / "Todas las notas.docx", out)
    ok2 = to_docx(out / "tareas" / "Tareas Covey.html", out / "tareas" / "Tareas Covey.docx", out)
    # the combined .html points at image files; make it self-contained too
    allf.write_text(PAGE.format(title="Todas las notas", content='<hr class="nb">'.join(
        note_html(n, fpath(n.get("folder_id")), data_uri) for n in notes)), encoding="utf-8")
    shutil.rmtree(out / "_docx_img", ignore_errors=True)

    manifest = {"format": FORMAT, "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "owner_user_id": (data.get("notes") or data.get("folders") or data.get("covey_state") or [{}])[0].get("user_id"),
                "counts": {t: len(r) for t, r in data.items()} | {"images": len(images)},
                "docx": ok1 and ok2} | (source or {})
    (out / "datos" / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    shutil.copy(HERE / "restaurar.py", out / "restaurar.py")
    shutil.copy(HERE / "LEEME.txt", out / "LEEME.txt")
    return manifest


def export(supa):
    data = {}
    for t in TABLES:
        rows = supa.rows(t)
        for r in rows:
            r.pop("search", None)  # generated column
        data[t] = rows
        log(f"  {t}: {len(rows)}")
    owners = {r["user_id"] for t in ("notes", "folders") for r in data[t]}
    if len(owners) > 1:
        die(f"rows from {len(owners)} different users: check the backup policies (setup.sql)")
    paths = set()
    for o in owners:
        paths |= set(supa.list_images(o))
    for n in data["notes"]:
        paths |= set(html.unescape(m) for m in re.findall(r'data-img="([^"]+)"', n.get("body") or ""))
    images, missing = {}, []
    for p in sorted(paths):
        try:
            images[p] = supa.image(p)
        except RuntimeError as e:
            missing.append(p)
            log(f"  image not downloaded: {e}")
    log(f"  images: {len(images)} (missing {len(missing)})")
    return data, images


def encrypt(folder, archive, password):
    if archive.exists():
        archive.unlink()
    r = subprocess.run(["7z", "a", "-t7z", "-mhe=on", "-mx=7", f"-p{password}", str(archive), "."],
                       cwd=folder, capture_output=True, text=True)
    if r.returncode:
        die("7z failed: " + r.stderr[:300])


def upload(archive, url, token):
    if archive.stat().st_size > 35 * 1024 * 1024:
        die(f"{archive.name} is over 35 MB, too big for the Drive upload (Apps Script limit). Time to move images out of the backup or split it.")
    body = json.dumps({"action": "backup", "token": token, "name": archive.name,
                       "data": base64.b64encode(archive.read_bytes()).decode()}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "text/plain"})
    with urllib.request.urlopen(req, timeout=300) as r:  # Apps Script answers with a redirect to the result
        j = json.loads(r.read() or b"{}")
    if not j.get("ok"):
        die(f"upload to Drive refused: {j.get('error')}")
    log(f"  saved in Google Drive: {j.get('name')} (kept {j.get('kept')} backups)")


def main():
    if len(sys.argv) != 2:
        die("usage: backup.py <output-dir>")
    outdir = Path(sys.argv[1]).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    pw = os.environ.get("BACKUP_ARCHIVE_PASSWORD") or die("BACKUP_ARCHIVE_PASSWORD is not set")
    if len(pw) < 16:
        die("BACKUP_ARCHIVE_PASSWORD must be at least 16 characters")
    url, anon = app_config()
    supa = Supa(url, anon)
    try:
        supa.sign_in(os.environ["SUPABASE_BACKUP_EMAIL"], os.environ["SUPABASE_BACKUP_PASSWORD"])
    except KeyError:
        die("SUPABASE_BACKUP_EMAIL / SUPABASE_BACKUP_PASSWORD are not set")
    except RuntimeError as e:
        die(f"sign-in failed (is the project paused?): {e}")
    log("Exporting…")
    try:
        data, images = export(supa)
    except RuntimeError as e:
        die(str(e))
    if not data["notes"] and not data["covey_state"]:
        die("nothing to back up: 0 notes and no tasks. Check the backup policies (setup.sql) before trusting this backup.")
    day = dt.date.today().isoformat()
    folder = outdir / f"covey-backup-{day}"
    m = build(folder, data, images, {"supabase_url": url, "anon_key": anon})
    log(f"Built {folder.name}: {m['counts']}")
    archive = outdir / f"covey-backup-{day}.7z"
    encrypt(folder, archive, pw)
    shutil.rmtree(folder)  # never leave the plain copy behind
    log(f"Encrypted: {archive.name} ({archive.stat().st_size // 1024} KB)")
    if os.environ.get("BACKUP_UPLOAD_URL"):
        upload(archive, os.environ["BACKUP_UPLOAD_URL"], os.environ.get("BACKUP_UPLOAD_TOKEN") or die("BACKUP_UPLOAD_TOKEN is not set"))


if __name__ == "__main__":
    main()
