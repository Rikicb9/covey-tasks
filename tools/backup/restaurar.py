#!/usr/bin/env python3
"""Restaura una copia de Covey (notas, carpetas, imágenes y tareas) en la app.

Uso (con Python 3 instalado; no necesita nada más):
  1. Descomprime el .7z con 7-Zip (Windows) o Keka (Mac) usando la contraseña de las copias.
  2. En la carpeta descomprimida:   python3 restaurar.py
     Pide el email y la contraseña con los que entras en la app.

Por defecto restaura en el mismo proyecto de Supabase que usa la app. Para un proyecto nuevo:
  python3 restaurar.py --url https://<nuevo>.supabase.co --anon <clave anon del proyecto nuevo>
  (antes, en el proyecto nuevo, ejecuta las migraciones de la app: tablas, políticas y el bucket note-images).

Solo AÑADE lo que falta: no sobrescribe ni borra nada que ya exista en la app.
--simular enseña lo que haría sin cambiar nada.
"""
import argparse, getpass, json, mimetypes, re, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

SB_URL = "https://erosmwvmalyogiptuywm.supabase.co"
SB_ANON = ""  # se rellena desde la copia (datos/manifest.json) o con --anon
BUCKET = "note-images"
NOTE_COLS = ["id", "user_id", "title", "body", "version", "created_at", "updated_at", "folder_id", "tags", "title_sep", "pinned"]
FOLDER_COLS = ["id", "user_id", "parent_id", "name", "sort_order", "created_at", "icon", "color"]


class Supa:
    def __init__(self, url, anon):
        self.url, self.anon, self.token = url.rstrip("/"), anon, None

    def req(self, method, path, body=None, headers=None):
        h = {"apikey": self.anon, "Authorization": "Bearer " + (self.token or self.anon)}
        h.update(headers or {})
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        if body is not None and not isinstance(body, bytes):
            h.setdefault("Content-Type", "application/json")
        r = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=120) as resp:
                out = resp.read()
                return json.loads(out) if out and resp.headers.get_content_type() == "application/json" else out
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code} en {path.split('?')[0]}: {e.read().decode(errors='replace')[:300]}") from None

    def sign_in(self, email, password):
        j = self.req("POST", "/auth/v1/token?grant_type=password", {"email": email, "password": password})
        self.token = j["access_token"]
        return j["user"]["id"]

    def ids(self, table):
        out, step = set(), 1000
        while True:
            page = self.req("GET", f"/rest/v1/{table}?select=id&limit={step}&offset={len(out)}")
            out |= {r["id"] for r in page}
            if len(page) < step:
                return out


def main():
    ap = argparse.ArgumentParser(description="Restaura una copia de Covey en la app (solo añade lo que falta).")
    ap.add_argument("carpeta", nargs="?", default=str(Path(__file__).resolve().parent), help="carpeta descomprimida de la copia")
    ap.add_argument("--url", default=SB_URL, help="URL del proyecto de Supabase")
    ap.add_argument("--anon", default=None, help="clave anon (pública) del proyecto")
    ap.add_argument("--email")
    ap.add_argument("--simular", action="store_true", help="no cambia nada; solo cuenta lo que restauraría")
    a = ap.parse_args()

    root = Path(a.carpeta)
    d = root / "datos"
    if not (d / "manifest.json").exists():
        sys.exit("No encuentro datos/manifest.json: indica la carpeta descomprimida de la copia.")
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    load = lambda t: json.loads((d / f"{t}.json").read_text(encoding="utf-8")) if (d / f"{t}.json").exists() else []
    folders, notes, state = load("folders"), load("notes"), load("covey_state")
    anon = a.anon or man.get("anon_key") or SB_ANON
    if not anon:
        sys.exit("Falta la clave anon del proyecto: pásala con --anon (está en index.html, SB_ANON).")

    print(f"Copia del {man.get('created_at', '?')}: {len(notes)} notas, {len(folders)} carpetas, "
          f"{man.get('counts', {}).get('images', 0)} imágenes, {'con' if state else 'sin'} tareas.")
    supa = Supa(a.url, anon)
    email = a.email or input("Email con el que entras en la app: ").strip()
    uid = supa.sign_in(email, getpass.getpass("Contraseña: "))
    old = man.get("owner_user_id")
    remap = (lambda s: s.replace(old + "/", uid + "/")) if old and old != uid else (lambda s: s)
    if old and old != uid:
        print("La cuenta es distinta de la de la copia: las notas pasarán a esta cuenta.")

    have_f, have_n = supa.ids("folders"), supa.ids("notes")
    new_f = [f for f in folders if f["id"] not in have_f]
    new_n = [n for n in notes if n["id"] not in have_n]
    # parents before children
    order, placed = [], set(have_f)
    while new_f:
        ready = [f for f in new_f if not f.get("parent_id") or f["parent_id"] in placed or f["parent_id"] not in {x["id"] for x in folders}]
        if not ready:
            ready = new_f[:1]
        for f in ready:
            order.append(f); placed.add(f["id"]); new_f.remove(f)
    imgs = []
    for n in new_n:
        imgs += [m for m in re.findall(r'data-img="([^"]+)"', n.get("body") or "")]
    print(f"Faltan en la app: {len(order)} carpetas, {len(new_n)} notas ({len(set(imgs))} imágenes).")
    tasks_missing = False
    if state:
        cur = supa.req("GET", f"/rest/v1/covey_state?user_id=eq.{uid}&select=user_id")
        tasks_missing = not cur
        print("Tareas: " + ("se restaurarán (la app no tiene ninguna)." if tasks_missing else "la app ya tiene tareas; no se tocan."))
    if a.simular:
        print("Simulación: no se ha cambiado nada.")
        return

    for f in order:
        row = {k: f.get(k) for k in FOLDER_COLS if k in f}
        row["user_id"] = uid
        if row.get("parent_id") and row["parent_id"] not in placed:
            row["parent_id"] = None
        supa.req("POST", "/rest/v1/folders", row, {"Prefer": "return=minimal"})
    sent = set()
    for p in imgs:
        q = remap(p)
        if q in sent:
            continue
        f = root / "imagenes" / p
        if not f.exists():
            print(f"  imagen no incluida en la copia: {p}"); continue
        typ = mimetypes.guess_type(f.name)[0] or "image/webp"
        supa.req("POST", f"/storage/v1/object/{BUCKET}/{urllib.parse.quote(q)}", f.read_bytes(),
                 {"Content-Type": typ, "x-upsert": "true"})
        sent.add(q)
    for n in new_n:
        row = {k: n.get(k) for k in NOTE_COLS if k in n}
        row["user_id"] = uid
        row["body"] = remap(row.get("body") or "")
        if row.get("folder_id") and row["folder_id"] not in placed:
            row["folder_id"] = None
        supa.req("POST", "/rest/v1/notes", row, {"Prefer": "return=minimal"})
    if state and tasks_missing:
        supa.req("POST", "/rest/v1/covey_state", {"user_id": uid, "data": state[0]["data"], "updated_at": state[0].get("updated_at")},
                 {"Prefer": "return=minimal"})
    print(f"Hecho: {len(order)} carpetas, {len(new_n)} notas, {len(sent)} imágenes"
          + (", tareas" if state and tasks_missing else "") + " restauradas. Abre la app y recarga.")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit("No se pudo completar: " + str(e))
    except KeyboardInterrupt:
        sys.exit("\nCancelado.")
