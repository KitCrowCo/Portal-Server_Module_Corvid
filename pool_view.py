"""pool_view.py - the Temp Pool: one person's scratch files shared with their AI (<data>/temp_pool/<person>/), in folders, no size limit.
A file is named by its path inside the pool ("drafts/plan.md"). Ticked files are moved between folders, saved to a file space or a project, or deleted.
Saving a file whose name is free at a place the person may write moves it there. Where the name is taken by another content, or the place is not theirs, it becomes a proposal under Review (shown there with its changes marked) and the pool keeps its copy: nothing saved is ever overwritten from here."""
import re
from pathlib import Path
from urllib.parse import quote
from fastapi.responses import FileResponse, HTMLResponse

C = None
def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_tpool_{n}": [fn] for n, fn in (("view", _h_view), ("act", _h_act), ("clear", _h_clear))})

# --- Files ---

def dir_of(user: str) -> Path: return C.DATA / "temp_pool" / Path(str(user or "guest")).name

def clean(rel: str) -> str:
    """A path inside the pool made safe: no leading slash, no hidden or upward part, plain characters."""
    parts = [re.sub(r"[^\w.\- ()]", "_", p).strip()[:120] for p in str(rel or "").replace("\\", "/").split("/")]
    return "/".join(p for p in parts if p and not p.startswith("."))

def paths(user: str) -> list:
    """Every file of the pool, newest first, without hidden ones."""
    d = dir_of(user)
    return sorted((x for x in d.rglob("*") if x.is_file() and not any(p.startswith(".") for p in x.relative_to(d).parts)), key=lambda x: x.stat().st_mtime, reverse=True) if d.is_dir() else []

def files(user: str) -> list:
    """[{"name": its path in the pool, "bytes", "image", "tok_est", "mtime"}], newest first."""
    out, d = [], dir_of(user)
    for f in paths(user):
        st, img = f.stat(), f.suffix.lower() in C.MEDIA.IMAGE_EXT
        try: chars = 0 if img else len(C.MEDIA._text_of(f)) if st.st_size <= 512 * 1024 else st.st_size
        except Exception: chars = st.st_size   # a file whose text cannot be taken out still counts by its size
        out.append({"name": f.relative_to(d).as_posix(), "bytes": st.st_size, "image": img, "tok_est": max(1, chars // 4) if chars else 0, "mtime": st.st_mtime})
    return out

def manifest(user: str) -> tuple:
    """(part of the context's signature, one line for the AI) about what is in the pool."""
    if not (items := files(user)): return "", ""
    size = lambda x: f"""image, {max(1, x["bytes"] // 1024)}KB""" if x["image"] else f"""{x["tok_est"] / 1000:.1f}K tok""" if x["tok_est"] >= 1000 else f"""{x["tok_est"]} tok"""
    return ",".join(f"""{x["name"]}:{x["bytes"]}""" for x in items[:20]), f"""Center Temp Pool ({len(items)} file(s)): {", ".join(f"{x['name']} ({size(x)})" for x in items[:12])}{f" +{len(items) - 12} more" if len(items) > 12 else ""} (on Slot 2+: the `temp_pool_*` tools)"""

def _prune(d: Path):
    """Folders of the pool that hold nothing any more go."""
    for x in sorted((x for x in d.rglob("*") if x.is_dir()), key=lambda x: len(x.parts), reverse=True):
        if not any(x.iterdir()): x.rmdir()

def _size(n: int) -> str: return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.1f} KB" if n >= 1024 else f"{n} B"

# --- Saving out of the pool ---

def places(user: str, admin: bool) -> list:
    """[(value, label)] of where a pool file can be saved: the person's own files first, the other spaces, then the projects they see."""
    sp = [(f"""space:{s["id"]}""", s.get("name") or s["id"], "{owner}" in s["root"]) for s in C.AV.lib.list("space") if s["id"] != "skills"]
    PR = C.BESIDE["collab_view"]._PR()
    return [(v, l + ("" if own or admin else " (proposed)")) for v, l, own in sorted(sp, key=lambda x: not x[2])] + [(f"""project:{p["slug"]}""", f"""Project: {p.get("name") or p["slug"]}""") for p in (PR.projects(user) if PR else [])]

def save_to(user: str, admin: bool, rel: str, place: str, folder: str) -> tuple:
    """Saves one pool file at a place: (whether it left the pool, what happened to it)."""
    f = dir_of(user) / clean(rel)
    kind, _, where = place.partition(":")
    data, to = f.read_bytes(), "/".join(x for x in (clean(folder), f.name) if x)
    try: text = data.decode("utf-8")
    except UnicodeDecodeError: text = None
    if kind == "project":
        if text is None: return False, f"{to}: a project holds text files only"
        PR = C.BESIDE["collab_view"]._PR()
        if to in PR.files(where, user) and PR.read(where, to, user) != text: return False, f"{to}: the project has another file of this name - give a folder, or change it in the project"
        done = PR.save(where, to, text, user, "saved from the Temp Pool")["done"]
        if done == "written": f.unlink()
        return done == "written", f"{to}: {done}"
    fm, shadow = C.AV.space(where, user)
    target, own = fm.resolve(to), "{owner}" in C.AV.lib.get("space", where)["root"]
    if target.is_file() and target.read_bytes() == data:
        f.unlink()
        return True, f"{to}: it was there already, the same"
    if target.exists() or not (own or admin):
        shadow.stage(to, text, author=user) if text is not None else shadow.stage_binary(to, data, author=user)
        return False, f"""{to}: {"a different file has this name, so it" if target.exists() else "it"} waits under Review; the pool keeps its copy"""
    fm.write_bytes(to, data)
    f.unlink()
    return True, f"{to}: saved"

# --- Panel ---

def _row(x: dict, fid: str) -> str:
    size = _size(x["bytes"]) + ("" if x["image"] else f""" ~{x["tok_est"] / 1000:.1f}K tok""" if x["tok_est"] >= 1000 else f""" ~{x["tok_est"]} tok""")
    warm = """ style="color:#ffaa44" title="More than 5K tokens: it is searched or read in parts, not taken in whole" """ if x["tok_est"] > 5000 else ""
    return f"""<div class="tp-row"><input type="checkbox" name="pick" value="{C._esc(x["name"])}"><a class="mono grow" title="Look at it here" {C._act("tpool_view", face=fid, name=x["name"])}>{C._esc(x["name"].rpartition("/")[2])}</a><span class="cv-dim mono"{warm}>{size}</span><a href="{C._P}/temp_pool/file/{quote(x["name"])}" target="_blank" rel="noopener" title="Open or download the file itself">&#x2197;</a></div>"""

def _look(user: str, rel: str, fid: str) -> str:
    f = dir_of(user) / clean(rel)
    if not f.is_file(): return ""
    url = f"{C._P}/temp_pool/file/{quote(clean(rel))}"
    if f.suffix.lower() in C.MEDIA.IMAGE_EXT: body = f"""<a href="{url}" target="_blank" rel="noopener"><img src="{url}" style="max-width:100%;max-height:20rem;border-radius:.3rem"></a>"""
    else: body = f"""<div class="scroll-pane mono pre-wrap" style="max-height:50dvh;font-size:.72rem">{C._esc((t := C.MEDIA._text_of(f))[:50000])}{" [...] only the first 50,000 characters are shown here" if len(t) > 50000 else ""}</div>"""
    return f"""<div class="tp-look"><div class="row"><b class="mono grow">{C._esc(clean(rel))}</b>{C._btn("Close", "tpool_view", "ui-btn cv-small", face=fid)}</div>{body}</div>"""

CSS = """<style>.tp-row{display:flex;align-items:center;gap:.35rem;font-size:.74rem;padding:.1rem 0}.tp-row a{cursor:pointer;color:inherit;text-decoration:none;min-width:0;overflow-wrap:anywhere}.tp-row input{margin:0}.tp-f>summary{font-size:.74rem}.tp-f>.tp-row{padding-left:.8rem}.tp-bar{display:flex;flex-wrap:wrap;gap:.25rem .4rem;align-items:center;font-size:.74rem;margin-top:.25rem}.tp-bar .module-select{margin:0;padding:.12rem .3rem;font-size:.74rem;width:auto;max-width:12rem}.tp-look{border-top:1px solid var(--border);margin-top:.3rem;padding-top:.25rem}</style>"""

def pool_html(user: str, fid: str, look: str = "", note: str = "", admin: bool = False, bad: bool = False) -> str:
    """The pool: its files by folder, what to do with the ticked ones, and one file looked at."""
    items, by = files(user), {}
    for x in items: by.setdefault(x["name"].rpartition("/")[0], []).append(x)
    rows = "".join(_row(x, fid) for x in by.pop("", [])) + "".join(f"""<details class="tp-f" open><summary><b>{C._esc(d)}/</b> <span class="cv-dim">{len(xs)}, {_size(sum(x["bytes"] for x in xs))}</span></summary>{"".join(_row(x, fid) for x in xs)}</details>""" for d, xs in sorted(by.items()))
    act = lambda label, what, cls="ui-btn cv-small", **kw: C._btn(label, "tpool_act", cls, face=fid, do=what, include="#cv-tp-f", **kw)
    to = "".join(f"""<option value="{C._esc(v)}">{C._esc(l)}</option>""" for v, l in places(user, admin)) if items else ""
    bar = f"""<div class="tp-bar"><span class="cv-dim">ticked:</span><input name="folder" list="cv-tp-dirs" class="module-select" placeholder="folder" title="A folder of the pool to move to, or the folder at the place it is saved to"><datalist id="cv-tp-dirs">{"".join(f'<option value="{C._esc(d)}">' for d in sorted(by))}</datalist>{act("Move", "move", title="Into this folder of the pool; no folder: out of its folder")}<span class="grow"></span><select name="place" class="module-select">{to}</select>{act("Save there", "save", title="Moves the file out of the pool to its lasting place. A taken name becomes a proposal, nothing is overwritten")}{act("Delete", "del", "ui-btn cv-small cv-danger", confirm="Delete the ticked files from the Temp Pool for good?")}</div>""" if items else ""
    up = f"""<label class="ui-btn cv-small" title="Files of any size for the AI's background work: into the folder named below, or the top">+ Add<input type="file" name="files" multiple hidden hx-post="{C._P}/temp_pool/upload" hx-encoding="multipart/form-data" hx-trigger="change" hx-include="this, #cv-tp-f [name=folder]" hx-vals='{{"face": "{C._esc(fid)}"}}' hx-target="#cv-temp-pool" hx-swap="outerHTML"></label>"""
    clear = C._btn("Clear all", "tpool_clear", "ui-btn cv-small cv-danger", face=fid, confirm=f"Delete all {len(items)} file(s) of the Temp Pool for good? Files worth keeping: tick them and Save first.") if items else ""
    return f"""<div id="cv-temp-pool" data-tags="temp_pool" hx-get="{C._P}/temp_pool?face={quote(fid)}" hx-trigger="cv-refresh" hx-swap="outerHTML" style="margin-top:.45rem">{CSS}<details class="list-row" id="cv-temp-pool-det"{" open" if items or look else ""}><summary class="row"><b class="grow" title="Scratch files you and the AI share. The live chat stays fast: its background work reads, searches and writes them here">Temp Pool</b><span class="cv-dim">{len(items)} file(s)</span>{up}{clear}</summary>{C._note(note, bad) if note else ""}<form id="cv-tp-f" onsubmit="return false">{rows or C._dim("Empty. Add files here, or let the AI put drafts here.")}{bar}</form>{_look(user, look, fid) if look else ""}</details></div>"""

# --- Routes ---

async def upload(request):
    form, user = await request.form(), C._user(request)
    d, added = dir_of(user) / clean(form.get("folder")), []
    d.mkdir(parents=True, exist_ok=True)
    for up in form.getlist("files"):
        name = C.MEDIA._free(d, clean(Path(up.filename or "file").name) or "file")
        (d / name).write_bytes(await up.read())
        added.append(name)
    return HTMLResponse(pool_html(user, str(form.get("face") or "tessa"), note=f"""{len(added)} added: {", ".join(added[:4])}{"..." if len(added) > 4 else ""}""" if added else "", admin=C._admin(request)))

async def file(request, name: str): return FileResponse(f) if clean(name) and (f := dir_of(C._user(request)) / clean(name)).is_file() else HTMLResponse("not found", status_code=404)
async def get(request, face: str = "tessa"): return HTMLResponse(pool_html(C._user(request), face, admin=C._admin(request)))

# --- Intents ---

def _out(request, payload, imr, **kw): return imr.oob(pool_html(C._user(request), str(payload.get("face") or "tessa"), admin=C._admin(request), **kw), "cv-temp-pool", swap="outerHTML")
async def _h_view(request, payload, imr): return _out(request, payload, imr, look=str(payload.get("name") or ""))

async def _h_act(request, payload, imr):
    user, do, folder, d = C._user(request), payload["do"], clean(payload.get("folder")), dir_of(C._user(request))
    picked = [p for p in (payload.get("pick") if isinstance(payload.get("pick"), list) else [payload.get("pick")]) if p and (d / clean(p)).is_file()]
    if not picked: return _out(request, payload, imr, note="Tick the files first.", bad=True)
    said, bad = [], False
    for p in map(clean, picked):
        f = d / p
        if do == "del": f.unlink(); said.append(f"{p}: deleted")
        elif do == "move":
            (d / folder).mkdir(parents=True, exist_ok=True)
            if f.parent != d / folder: f.rename(d / folder / (n := C.MEDIA._free(d / folder, f.name))); said.append(f"""{p}: now {"/".join(x for x in (folder, n) if x)}""")
        else:
            try: said.append(save_to(user, C._admin(request), p, str(payload.get("place") or ""), folder)[1])
            except Exception as e: bad = True; said.append(f"{p}: not saved ({getattr(e, 'detail', None) or e})")
    _prune(d)
    C._changed(imr, "review", "approvals", "projects")
    return _out(request, payload, imr, note=". ".join(said) or "They are in that folder already.", bad=bad)

async def _h_clear(request, payload, imr):
    d, gone = dir_of(C._user(request)), paths(C._user(request))
    for f in gone: f.unlink()
    if d.is_dir(): _prune(d)
    return _out(request, payload, imr, note=f"{len(gone)} file(s) deleted.")
