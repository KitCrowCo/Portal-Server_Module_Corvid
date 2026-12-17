"""collab_view.py - Collab workspace: the entity's one stream (right), projects unified with Muninn (left), and the loaded project's workspace tabs (middle).

Architecture (AI as a User + Single Source of Truth):
- Muninn (`tools/muninn/projects.py`) owns project folders, files, proposals, and per-user collaborator masks (`_project.json`).
- Collab keeps only a lightweight per-user workspace overlay (`data/corvid/projects/<user>/<id>.json`: open tabs, UI folder, extra context notes, autonomy mode, priority, chat reach).
- Creating, renaming, deleting, or changing the collaborator's access level in Collab writes straight through Muninn's standard owner API (`PR.new`, `PR.update_meta`, `PR.set_mask`, `PR.delete_project`) — identical to how any user appoints a human secretary/PA or collaborator in Muninn.
- Memory/knowledge groups are NOT queried synchronously on every chat turn by default: instead the entity is told its memory group name so it can query it asynchronously as a tool (`start_task -> knowledge_ask`) on demand, unless `auto_recall` is enabled."""
import os, re, json, time, uuid
from pathlib import Path
from urllib.parse import quote
from fastapi.responses import FileResponse, HTMLResponse

C = None
AI_USER = os.getenv("AI_USER", "aviary")
REACH = {"none": "", "see": "see", "take part": "use", "organize": "edit"}
ACCESS_MODES = (
    ("present_focused", "only when I am present & focused"),
    ("autonomous_propose", "autonomous in background (submit proposals)"),
    ("autonomous_copy", "autonomous via own-space copy (iterate freely, propose when ready)"),
)
LOADED = {}

def init(c):
    global C
    C = c
    C.IM.scripts.update({
        f"corvid_proj_{n}": [fn] for n, fn in (
            ("new", _h_new), ("create", _h_create), ("load", _h_load),
            ("meta", _h_meta), ("meta_save", _h_meta_save),
            ("add", _h_add), ("untab", _h_untab),
            ("restore", _h_restore), ("purge", _h_purge),
            ("mfile_open", _h_mfile_open), ("mfile_edit", _h_mfile_edit), ("mfile_save", _h_mfile_save),
        )
    })
    C.IM.scripts["corvid_collab_ident"] = [_h_pick_ident]
    C.IM.scripts.update({f"corvid_tpool_{n}": [fn] for n, fn in (("view", _h_tpool_view), ("del", _h_tpool_del), ("clear", _h_tpool_clear))})

def S() -> dict: return C.ENV["services"]["scope"]

def _PR():
    """Live Muninn projects module (ENV tool first, then direct import fallback so Collab always sees the same projects as Muninn)."""
    mn = (C.ENV.get("tools") or {}).get("muninn")
    pr = getattr(mn, "projects", None) if mn else None
    if pr is not None: return pr
    try:
        from tools.muninn import projects as pr_mod
        return pr_mod
    except Exception:
        return None

# --- The stream ---

def is_stream(cid: str) -> bool: return cid.startswith("stream-")
def path(cid: str): return C.DATA / "streams" / f"{cid}.json"
def _ident(iid: str) -> dict: return C.AV.lib.get("identity", iid) if iid and C.AV.lib.has("identity", iid) else {}
def account(iid: str) -> str: return _ident(iid).get("account") or AI_USER
def _spec(face: dict) -> dict: return next((sp for lay in (face.get("views") or [face]) for region in ("right", "main", "left") for sp in lay.get(region, []) if sp["panel"] == "stream"), {})
def window(t: dict, user: str = "") -> dict: return {**_spec(C.AV.lib.get("face", t["face"])), **((t.get("window") or {}).get(user) or {})} if C.AV.lib.has("face", t.get("face", "")) else (t.get("window") or {}).get(user) or {}
def ident_of(t: dict) -> dict: return _ident(window(t).get("identity", "") or t.get("identity", ""))
def may_use(user: str, acct: str) -> tuple: return S()["why"](user, f"ai:{acct}", "use")
def files(user: str) -> list: return [f for f in (C.DATA / "streams").glob("*.json") if may_use(user, f.stem[len("stream-"):])[0]]

def accessible_identities(user: str) -> list:
    """All AI identities that `user` is permitted to talk with (`may_use(user, ai_acct)` - the two-part user + AI scope lens)."""
    out = []
    for ident in C.AV.lib.list("identity"):
        acct = ident.get("account") or AI_USER
        if not user or may_use(user, acct)[0]:
            out.append(ident)
    return sorted(out, key=lambda i: (0 if str(i.get("for_user") or i.get("owner") or "") == user else 1, str(i.get("name") or i["id"]).lower()))

def resolve_identity(face: dict, user: str = "", ident_id: str = "") -> str:
    """Resolves which AI identity a Collab stream uses:
    1. Explicit `ident_id` (if user may use it).
    2. Fixed face spec identity (unless spec uses 'auto').
    3. User's personal identity (for_user/owner/id == user) or first accessible identity."""
    sp = _spec(face)
    spec_id = str(sp.get("identity") or "").strip()
    if ident_id and C.AV.lib.has("identity", ident_id):
        if not user or may_use(user, account(ident_id))[0]:
            return ident_id
    if spec_id and spec_id != "auto" and C.AV.lib.has("identity", spec_id):
        if not user or may_use(user, account(spec_id))[0]:
            return spec_id
    avail = accessible_identities(user)
    if avail:
        own_i = next((i for i in avail if user and (i.get("for_user") == user or i.get("owner") == user or i["id"] == user or i["id"] == f"{user}-ai")), None)
        return (own_i or avail[0])["id"]
    return spec_id if spec_id and spec_id != "auto" else "primary"

def stream_of(face: dict, user: str = "", ident_id: str = ""):
    if not (sp := _spec(face)): return None
    iid = resolve_identity(face, user=user, ident_id=ident_id)
    acct = account(iid)
    cid = f"stream-{acct}"
    if path(cid).exists():
        t = json.loads(path(cid).read_text())
        if iid and t.get("identity") != iid:
            t["identity"] = iid
        return t
    t = {"id": cid, "face": face["id"], "identity": iid, "ai": acct, "title": _ident(iid).get("name") or cid, "messages": [], "pins": {}, "pending": "", "changed": time.time()}
    path(cid).parent.mkdir(parents=True, exist_ok=True)
    C.BI.write_json_atomic(path(cid), t)
    return t

def _all(t: dict, user: str) -> bool: return not is_stream(t["id"]) or S()["admin"](user)

def shown(t: dict, user: str) -> list:
    """Messages shown in the active stream window: respects the current day boundary (`day_after`)."""
    if not is_stream(t["id"]): return t["messages"]
    base = today(t)
    ms = base if _all(t, user) else [m for m in base if m.get("with") == user]
    return ms[-int(window(t, user).get("show_last") or 200):]

def recalled(t: dict, user: str) -> list:
    if not is_stream(t["id"]): return t["messages"]
    ms, last = today(t), int(window(t, user).get("recall_last") or 0)
    return ms[-last:] if last else ms

def today(t: dict) -> list:
    if not t.get("day_after"): return t["messages"]
    i = next((n for n, m in enumerate(t["messages"]) if m.get("id") == t["day_after"]), None)
    return t["messages"][i + 1:] if i is not None else []

async def tags(request, t: dict) -> dict:
    if not is_stream(t["id"]): return {}
    tb = C._tabs(await C.TM._load(request), C._user(request))["tabs"].get(t["face"]) or {}
    return {"with": C._user(request), "project": tb.get("project", ""), "ptab": tb.get("ptab", "")}

def answer_tags(t: dict) -> dict: return {k: v for k, v in next((m for m in reversed(t["messages"]) if m["role"] == "user"), {}).items() if k in ("with", "project")} if is_stream(t["id"]) else {}
def cut_refused(t: dict, i: int, user: str) -> str: return "Someone else has spoken in this stream since then: say it again as a new message instead." if is_stream(t["id"]) and any(m.get("with", user) != user for m in t["messages"][i + 1:]) else ""

def with_project(t: dict, user: str, params: dict, inputs: dict) -> dict:
    """Adds AI account reach, held LoRAs, and STATIC stream/memory framing to `system`.
    IMPORTANT (KV Cache Invariance): Dynamic focused-project state is NEVER placed inside `system` (Token 0);
    it is emitted as a tiny append-only `ctx_note` on the user turn via `project_state_note()` so Slot 1's Core KV cache stays 100% warm across project switches!"""
    if is_stream(t["id"]) and "reach" in params and not inputs.get("reach"): inputs = {**inputs, "reach": t["ai"]}
    if is_stream(t["id"]) and "loras" in params and not inputs.get("loras") and (have := own(t)["loras"]): inputs = {**inputs, "loras": have}
    if not (is_stream(t["id"]) and "system" in params): return inputs
    extra = []
    if (mem := own(t)["memory"]) and not (t.get("inputs") or {}).get("auto_recall"):
        extra.append(f"""Your long-term memory knowledge group is "{mem}". Query it on demand (preferably asynchronously via start_task with tool "knowledge_ask") when past context is actually needed; it is not queried synchronously on every message.""")
    return {**inputs, "system": "\n\n".join(x for x in (inputs.get("system", ""), *extra) if x).strip()} if extra else inputs

# --- Center Collab Temp Staged Pool (in-process large files & artifacts, unconstrained, per-user) ---

def temp_pool_dir(user: str) -> Path:
    return C.DATA / "temp_pool" / Path(str(user or "guest")).name

def temp_pool_files(user: str) -> list:
    """Lists staged files in the user's Center Collab Temp Pool: [{"name", "bytes", "image", "chars", "tok_est", "mtime"}]."""
    d = temp_pool_dir(user)
    if not d.is_dir(): return []
    out = []
    for f in sorted((x for x in d.iterdir() if x.is_file() and not x.name.startswith(".")), key=lambda x: x.stat().st_mtime, reverse=True):
        st = f.stat()
        is_img = f.suffix.lower() in C.MEDIA.IMAGE_EXT
        chars = 0
        if not is_img:
            if st.st_size <= 512 * 1024:
                try: chars = len(C.MEDIA._text_of(f))
                except Exception: chars = st.st_size
            else:
                chars = st.st_size
        out.append({"name": f.name, "bytes": st.st_size, "image": is_img, "chars": chars, "tok_est": max(1, chars // 4) if chars else 0, "mtime": st.st_mtime})
    return out

def _tpool_manifest(user: str) -> tuple:
    """Returns (sig_part, human_note) for compact KV-safe Temp Pool awareness in Slot 1."""
    items = temp_pool_files(user)
    if not items: return "", ""
    sig_p = ",".join(f"""{x["name"]}:{x["bytes"]}""" for x in items[:20])
    desc = ", ".join(f"""{x["name"]} (image, {max(1, x["bytes"] // 1024)}KB)""" if x["image"] else f"""{x["name"]} (~{x["tok_est"] / 1000:.1f}K tok)""" if x["tok_est"] >= 1000 else f"""{x["name"]} (~{x["tok_est"]} tok)""" for x in items[:12])
    more = f" +{len(items) - 12} more" if len(items) > 12 else ""
    return sig_p, f"Center Temp Pool ({len(items)} file(s)): {desc}{more} (on Slot 2+ use temp_pool_list/read/search/see/write)"

def _fmt_size(n: int) -> str:
    if n >= 1024 * 1024: return f"{n / (1024 * 1024):.1f} MB"
    if n >= 1024: return f"{n / 1024:.1f} KB"
    return f"{n} B"

def temp_pool_html(user: str, face_id: str, view_name: str = "", note: str = "") -> str:
    """Compact Center Workspace Temp Staged Pool panel (unconstrained multi-file upload, preview, delete, clear; auto-refreshes via data-tags='temp_pool')."""
    items = temp_pool_files(user)
    up_url = f"{C._P}/temp_pool/upload"
    get_url = f"""{C._P}/temp_pool?face={quote(face_id)}"""
    rows = ""
    for x in items:
        nm = x["name"]
        meta_s = f"""image, {_fmt_size(x["bytes"])}""" if x["image"] else f"""{_fmt_size(x["bytes"])}, ~{x["tok_est"] / 1000:.1f}K tok""" if x["tok_est"] >= 1000 else f"""{_fmt_size(x["bytes"])}, ~{x["tok_est"]} tok"""
        f_url = f"""{C._P}/temp_pool/file/{quote(nm)}"""
        rows += f"""<div class="row" style="gap:.3rem;padding:.15rem 0;border-bottom:1px solid var(--border);align-items:center"><span>{"&#x1F5BC;" if x["image"] else "&#x1F4C4;"}</span><b class="mono grow" style="font-size:.74rem">{C._esc(nm)}</b><span class="cv-dim mono" style="font-size:.66rem">{meta_s}</span>{C._btn("View", "tpool_view", "ui-btn cv-small", face=face_id, name=nm)}<a class="ui-btn cv-small" href="{f_url}" target="_blank" rel="noopener" title="Open/download raw file">&#x2197;</a>{C._btn("&#x2715;", "tpool_del", "ui-btn cv-small cv-danger", face=face_id, name=nm, title="Remove from temp pool")}</div>"""
    prev_h = ""
    if view_name:
        fp = temp_pool_dir(user) / Path(view_name).name
        if fp.is_file():
            f_url = f"""{C._P}/temp_pool/file/{quote(fp.name)}"""
            if fp.suffix.lower() in C.MEDIA.IMAGE_EXT:
                body_p = f"""<a href="{f_url}" target="_blank" rel="noopener"><img src="{f_url}" style="max-width:100%;max-height:20rem;border-radius:.3rem"></a>"""
            else:
                txt = C.MEDIA._text_of(fp)
                trunc_s = (chr(10) + "...[truncated in preview; full file readable by Slot 2+]") if len(txt) > 50000 else ""
                body_p = f"""<textarea class="cm-input mono" rows="10" style="width:100%;font-size:.7rem;white-space:pre-wrap;overflow:auto" readonly>{C._esc(txt[:50000])}{trunc_s}</textarea>"""
            prev_h = f"""<div class="list-row" style="margin-top:.3rem"><div class="row" style="gap:.3rem;margin-bottom:.25rem"><b class="mono grow">{C._esc(fp.name)}</b><span class="cv-dim">{_fmt_size(fp.stat().st_size)}</span>{C._btn("Close", "tpool_view", "ui-btn cv-small", face=face_id, close="1")}</div>{body_p}</div>"""
    clr_btn = C._btn("Clear all", "tpool_clear", "ui-btn cv-small cv-danger", face=face_id, confirm=f"Remove all {len(items)} file(s) from Center Temp Pool?") if items else ""
    up_btn = f"""<label class="ui-btn cv-small" title="Stage large files, PDFs, logs, code, or images here for Slot 2+ tools (no size limit)">+ Add files<input type="file" name="files" multiple hidden hx-post="{up_url}" hx-encoding="multipart/form-data" hx-trigger="change" hx-include="this" hx-vals='{{"face": "{C._esc(face_id)}"}}' hx-target="#cv-temp-pool" hx-swap="outerHTML" hx-on::after-request="this.value=''"></label>"""
    open_attr = " open" if (items or view_name) else ""
    return f"""<div id="cv-temp-pool" data-tags="temp_pool" hx-get="{get_url}" hx-trigger="cv-refresh" hx-swap="outerHTML" style="margin-top:.45rem"><details class="list-row" id="cv-temp-pool-det"{open_attr}><summary class="row" style="gap:.35rem;align-items:center"><b class="grow">Temp Pool (In-Process Files)</b><span class="chip">{len(items)}</span>{up_btn}{clr_btn}</summary>{C._note(note) if note else ""}{C._dim("Drop larger files, PDFs, logs, or screenshots here so Slot 1 stays fast and Slot 2+ branches can read, search, or write working artifacts directly.")}{rows or C._dim("Empty - click + Add files above (or ask Slot 2+ to stage drafts here).")}{prev_h}</details></div>"""

async def temp_pool_upload(request):
    form, user = await request.form(), C._user(request)
    face_id = str(form.get("face") or "tessa")
    d = temp_pool_dir(user)
    d.mkdir(parents=True, exist_ok=True)
    added = []
    for up in form.getlist("files"):
        clean = re.sub(r"[^\w.\- ]", "_", Path(up.filename or "file").name)[:120].strip() or "file"
        name = C.MEDIA._free(d, clean)
        (d / name).write_bytes(await up.read())
        added.append(name)
    note = f"""Staged {len(added)} file(s) in Temp Pool: {", ".join(added[:4])}{"..." if len(added) > 4 else ""}.""" if added else ""
    return HTMLResponse(temp_pool_html(user, face_id, note=note))

async def temp_pool_file(request, name: str):
    f = temp_pool_dir(C._user(request)) / Path(name).name
    if not f.is_file(): return HTMLResponse("not found", status_code=404)
    return FileResponse(f)

async def temp_pool_get(request, face: str = "tessa"):
    return HTMLResponse(temp_pool_html(C._user(request), face))

async def _h_tpool_view(request, payload, imr):
    user, fid = C._user(request), str(payload.get("face") or "tessa")
    nm = "" if payload.get("close") else str(payload.get("name") or "")
    return imr.oob(temp_pool_html(user, fid, view_name=nm), "cv-temp-pool", swap="outerHTML")

async def _h_tpool_del(request, payload, imr):
    user, fid, nm = C._user(request), str(payload.get("face") or "tessa"), Path(str(payload.get("name") or "")).name
    f = temp_pool_dir(user) / nm
    if f.is_file(): f.unlink(missing_ok=True)
    return imr.oob(temp_pool_html(user, fid, note=f"Removed {nm} from Temp Pool."), "cv-temp-pool", swap="outerHTML")

async def _h_tpool_clear(request, payload, imr):
    user, fid = C._user(request), str(payload.get("face") or "tessa")
    d, n = temp_pool_dir(user), 0
    if d.is_dir():
        for f in list(d.iterdir()):
            if f.is_file(): f.unlink(missing_ok=True); n += 1
    return imr.oob(temp_pool_html(user, fid, note=f"Cleared {n} file(s) from Temp Pool."), "cv-temp-pool", swap="outerHTML")

def _open_center_tab(p: dict, ptab: str) -> str:
    """Describes the currently open tab in the Center Workspace pane (e.g. Muninn file path, chat, or panel)."""
    want = [int(x) for x in str(ptab or "").split(".") if x.isdigit()]
    if not want: return ""
    level, node = p.get("tabs") or [], None
    for idx in want:
        if idx < 0 or idx >= len(level): return ""
        node = level[idx]
        level = node.get("tabs") or []
    if not node: return ""
    sh = node.get("show") or {}
    if rel := sh.get("mfile"): return f"Muninn file `{rel}` (read with project_read, edit with project_propose)"
    if cid := sh.get("chat"): return f"chat tab `{node.get('name') or cid}`"
    if rid := sh.get("run"): return f"run `{rid}`"
    if f := sh.get("face"): return f"panel `{f}:{sh.get('view', '')}`"
    return str(node.get("name") or "")

def project_state_note(t: dict, user: str, proj_id: str, ptab: str = "") -> tuple:
    """Returns (state_sig, compact_note) for append-only KV-safe focus + Center Temp Pool tracking. Emits a note ONLY when the focused project, open Center Workspace tab, or Temp Pool files change."""
    if not is_stream(t["id"]): return "", ""
    last_sig = next((m["ctx_sig"] for m in reversed(today(t)) if m.get("ctx_sig") is not None), None)
    tp_sig, tp_note = _tpool_manifest(user)
    if not proj_id:
        sig = f"none|{tp_sig}" if tp_sig else "none"
        if last_sig == sig: return sig, ""
        if not tp_note and not (last_sig and last_sig != "none"): return "none", ""
        parts = []
        if last_sig and not str(last_sig).startswith("none"):
            parts.append("No specific project is focused now.")
        if tp_note:
            parts.append(tp_note)
        return sig, ("[State update: " + " | ".join(parts) + "]") if parts else ""
    p = _proj(user, proj_id, t.get("face", ""))
    if not p:
        if tp_note:
            sig = f"none|{tp_sig}"
            return (sig, "") if last_sig == sig else (sig, f"[State update: {tp_note}]")
        return "", ""
    eff_perm = "focus read-only (changes require owner grant/proposal)" if (p.get("scope") == "user" and (p.get("tessa") or "none") == "none") else (p.get("tessa") or "none")
    center_open = _open_center_tab(p, ptab)
    sig = f"""{p["id"]}|{p.get("muninn_slug") or ""}|{eff_perm}|{p.get("title") or ""}|{center_open}|{tp_sig}"""
    if last_sig == sig: return sig, ""
    parts = [f"""Focused project: {p.get("title") or p["id"]}"""]
    if p.get("muninn_slug"):
        parts.append(f"""Muninn ref: {p["muninn_slug"]} (space: {p.get("scope") or "user"}, your access: {eff_perm})""")
    if center_open:
        parts.append(f"Open in center pane: {center_open}")
    if tp_note:
        parts.append(tp_note)
    if p.get("about"): parts.append(f"""About: {p["about"][:220]}""")
    if p.get("context"): parts.append(f"""Notes: {p["context"][:400]}""")
    seen = "".join(_seen_chat(user, t["ai"], p, cid) for cid in chats_of(p))
    if seen: parts.append(seen.strip()[:800])
    return sig, "[State update: " + " | ".join(parts) + "]"

def _offered(cap: str) -> set: return {x["name"] for o in C._offers_now() for x in o["assets"] if cap in (x.get("capabilities") or [])}

def own(t: dict) -> dict:
    i, lo, kn = ident_of(t), _offered("lora"), _offered("knowledge_query")
    got = {n: next((x for x in (n, f"{n}.gguf") if x in lo), "") for n in i.get("loras") or []}
    mem = str(i.get("memory") or "").strip()
    missing = [f"LoRA {n}: no machine holds it yet (it goes in a machine's loras folder)" for n, x in got.items() if not x] + ([f"memory {mem}: no knowledge group by that name yet (Kimi > Groups)"] if mem and mem not in kn else [])
    return {"loras": [x for x in got.values() if x], "memory": mem if mem in kn else "", "missing": missing}

def pins(t: dict) -> dict:
    if not is_stream(t["id"]): return {}
    i, m = ident_of(t), own(t)["memory"]
    auto_recall = bool((t.get("inputs") or {}).get("auto_recall"))
    return {**({"main": C._cand(i["model"])} if i.get("model") else {}), **({"library": {"asset": m}} if m and auto_recall else {})}

def _seen_chat(user: str, acct: str, p: dict, cid: str) -> str:
    if not ((C._talk_dir(user) / f"{cid}.json").exists() and S()["may"](f"""{acct}/collab-{p["id"]}""", f"conversation:{user}/{cid}", "see")): return ""
    t, n = C._talk(user, cid), int(p.get("tessa_reads") or 6)
    lines = "\n".join(f"""{m["role"]}: {m["content"]}""" for m in t["messages"][-n:] if m["role"] in ("user", "assistant"))
    return f"""\n\nThe project's chat "{t["title"]}", its latest messages:\n{lines}"""

async def _h_pick_ident(request, payload, imr):
    """Switches which permitted AI identity a user is collaborating with inside Athena / Collab."""
    fid, iid = payload["face"], str(payload.get("ident") or "").strip()
    user = C._user(request)
    if iid and C.AV.lib.has("identity", iid):
        ok, how = may_use(user, account(iid))
        if not ok: return imr.oob(C._note(f"Not permitted to collaborate with {iid}: {how}", True), "cv-msg")
    state = C._tabs(await C.TM._load(request), user)
    if fid in state["tabs"]:
        state["tabs"][fid]["identity"] = iid
        await C.TM._save(request, state)
    return await C._refresh(request, imr, fid, C._note(f"""Switched collaborator to {_ident(iid).get("name") or iid}."""))

async def p_stream(c) -> str:
    """Locked full-height Interaction Frame: static top controls + optional collaborator switcher (when user has access to >1 AI identity) + active Slots 2+ strip ABOVE a locked scrollable middle chat."""
    user = C._user(c.request)
    t = stream_of(c.face, user=user, ident_id=c.tab.get("identity", ""))
    ok, how = may_use(user, t["ai"])
    if not ok: return C._note(f"""You may not talk with {t["title"]} here ({how}). Talking with it is the grant use on ai:{t["ai"]}, given in Settings > Users and scopes.""", True)
    avail = accessible_identities(user)
    switcher = ""
    if len(avail) > 1 and (_spec(c.face).get("identity") == "auto" or c.face["id"] == "athena"):
        cur_i = t.get("identity") or ""
        opts = "".join(f"""<option value="{C._esc(i["id"])}"{" selected" if i["id"] == cur_i else ""}>{C._esc(i.get("name") or i["id"])} ({C._esc(i.get("account") or AI_USER)})</option>""" for i in avail)
        switcher = f"""<div class="row" style="gap:.3rem;padding:.15rem .4rem;border-bottom:1px solid var(--border);font-size:.7rem"><span class="cv-dim">Collaborator:</span><select name="ident" class="module-select grow" style="font-size:.7rem;padding:.1rem .25rem" hx-trigger="change" {C._act("collab_ident", face=c.face["id"])}>{opts}</select></div>"""
    left = "".join(f"""<div class="cv-dim">Left out until it exists: {C._esc(x)}.</div>""" for x in own(t)["missing"])
    ctl_html = await C.BESIDE["status_view"].p_tessa_controls(c)
    proj_bar = f"""{switcher}<div class="cv-dim" id="cv-stream-on-{c.face["id"]}" style="font-size:.68rem;padding:.15rem .4rem;border-bottom:1px solid var(--border)">{_on(_proj(user, c.tab.get("project", ""), c.face["id"]))}{left}</div>"""
    spec = C._conv_spec(c.face, c.tab, t)
    sp_cfg = t.get("speech") or {}
    mic_on = bool(sp_cfg.get("hear_on", False))
    spk_on = bool(sp_cfg.get("speak_on", False))
    mic_intent = {"type": "corvid_tessa_audio", "face": c.face["id"], "cid": t["id"], "ch": "mic", "lvl": 1, "branch": C.IM.branch_id}
    spk_intent = {"type": "corvid_tessa_audio", "face": c.face["id"], "cid": t["id"], "ch": "speaker", "lvl": 1, "branch": C.IM.branch_id}
    chat_html = C._cm(c.face["id"]).shell(
        t["id"], C._acted({**t, "messages": shown(t, user)}),
        user=c.request.state.user, viewer_name=user, owns_conversation=C._admin(c.request),
        header_html="", is_working=C._working(t), stop_intent=None,
        think=False, think_toggle=False, stop_enabled=False, show_model=False, show_working=True,
        mic=bool(spec.get("hear") or True), speaker=bool(spec.get("speak") or True),
        mic_on=mic_on, speaker_on=spk_on,
        mic_toggle_intent=mic_intent, speaker_toggle_intent=spk_intent,
        voice_opts=C.MEDIA.voice_opts(spec, t), extra_footer=C.MEDIA.attach_html(t["id"]),
    )
    av_strip = C.AVATAR.render_slot(c.face["id"], t, user, "chat_top") if hasattr(C, "AVATAR") else ""
    return f"""<div class="cv-interaction-frame"><div class="cv-interaction-top">{ctl_html}{proj_bar}</div>{av_strip}<div class="cv-chat cv-interaction-chat">{chat_html}</div></div>"""

def _on(p: dict) -> str:
    if not p: return "no project loaded: nothing in particular is set before it"
    tag = f""" ({p["muninn_slug"]})""" if p.get("muninn_slug") else ""
    return f"""working on: {C._esc(p.get("title") or p["id"])}{C._esc(tag)}"""

# --- Unified Projects (Muninn source of truth + per-user Collab overlay) ---

def _dir(user: str): return C.DATA / "projects" / user
def _aside(user: str): return _dir(user) / "removed"
def _mn_pid(ref: str) -> str: return f"mn-{C._elid(ref)}"
def _acct(face_id: str) -> str:
    if face_id and C.AV.lib.has("face", face_id):
        return (stream_of(C.AV.lib.get("face", face_id)) or {}).get("ai", AI_USER)
    return AI_USER
def _sid(acct: str, pid: str) -> str: return f"{acct}/collab-{pid}"

def _raw_overlays(user: str, where: str = "") -> list:
    d = _dir(user) / where if where else _dir(user)
    if not d.is_dir(): return []
    return sorted((json.loads(f.read_text()) for f in d.glob("*.json")), key=lambda p: p.get("changed", 0), reverse=True)

def _save(user: str, p: dict):
    _dir(user).mkdir(parents=True, exist_ok=True)
    keep = {k: v for k, v in p.items() if k not in ("_live",)}
    C.BI.write_json_atomic(_dir(user) / f"""{p["id"]}.json""", {**keep, "changed": time.time()})

def _merge_muninn(mp: dict, ov: dict, acct: str, user: str) -> dict:
    """Combines live Muninn project metadata + user mask with the user's personal Collab overlay."""
    pr = _PR()
    ref, scope = mp["slug"], mp.get("scope") or "user"
    pid = (ov or {}).get("id") or _mn_pid(ref)
    lvl = pr.mask_level(ref, acct, user) if (pr and hasattr(pr, "mask_level")) else ((ov or {}).get("tessa") or "none")
    if lvl == "owner": lvl = "organize"
    folder = (ov or {}).get("folder") or ""
    if scope == "common" and folder == "Common": folder = ""
    return {
        **(ov or {}),
        "id": pid,
        "muninn_slug": ref,
        "scope": scope,
        "owner": mp.get("owner", ""),
        "title": mp.get("name") or mp.get("leaf") or ref,
        "about": mp.get("about", ""),
        "folder": folder,
        "tessa": lvl,
        "tessa_reads": int((ov or {}).get("tessa_reads") or 6),
        "access_mode": (ov or {}).get("access_mode") or "present_focused",
        "priority": int((ov or {}).get("priority") or 5),
        "tabs": list((ov or {}).get("tabs") or []),
        "changed": (ov or {}).get("changed") or 0.0,
    }

def _projects(user: str, where: str = "", face_id: str = "") -> list:
    """Unified project list: all Muninn projects visible to `user` merged with Collab overlays, plus standalone non-Muninn overlays."""
    if where: return _raw_overlays(user, where)
    overlays = _raw_overlays(user)
    pr, acct = _PR(), _acct(face_id)
    if not pr: return overlays
    by_slug = {o["muninn_slug"]: o for o in overlays if o.get("muninn_slug")}
    by_id = {o["id"]: o for o in overlays}
    out, used_ids = [], set()
    for mp in pr.projects(user):
        ref = mp["slug"]
        pid = _mn_pid(ref)
        ov = by_slug.get(ref) or by_id.get(pid) or by_id.get(f"""mn-{mp.get("leaf", "")}""")
        merged = _merge_muninn(mp, ov, acct, user)
        out.append(merged)
        used_ids.add(merged["id"])
        if ov: used_ids.add(ov["id"])
    # Standalone non-Muninn workspace pointers stay available; orphaned overlays whose Muninn project was deleted drop cleanly
    for o in overlays:
        if o["id"] in used_ids: continue
        if o.get("muninn_slug"): continue
        out.append(o)
    out.sort(key=lambda p: (p.get("priority", 5), -(p.get("changed") or 0), (p.get("title") or "").lower()))
    return out

def _proj(user: str, pid: str, face_id: str = "") -> dict:
    if not pid: return {}
    for p in _projects(user, face_id=face_id):
        if p["id"] == pid or p.get("muninn_slug") == pid: return p
    f = _dir(user) / f"{pid}.json"
    return json.loads(f.read_text()) if f.exists() else {}

def ensure_overlay(user: str, muninn_slug: str, face_id: str = "") -> dict:
    """Ensures a Collab workspace overlay exists for an accepted/new Muninn project without duplicating entries."""
    pr, acct = _PR(), _acct(face_id)
    if not pr: return {}
    ref = pr._canon(muninn_slug, user)
    mp = next((x for x in pr.projects(user) if x["slug"] == ref), None)
    if not mp: return {}
    existing = next((o for o in _raw_overlays(user) if o.get("muninn_slug") == ref or o["id"] == _mn_pid(ref)), None)
    merged = _merge_muninn(mp, existing, acct, user)
    _save(user, merged)
    return merged

def _walk(tabs: list):
    for tb in tabs or []:
        yield tb
        yield from _walk(tb.get("tabs"))

def chats_of(p: dict) -> list: return [tb["show"]["chat"] for tb in _walk(p.get("tabs")) if (tb.get("show") or {}).get("chat")]

def _asks(user: str, p: dict) -> list:
    lvl = p.get("tessa") or "none"
    chat_act = REACH.get(lvl) or ("use" if lvl == "custom" else "")
    return [(f"conversation:{user}/{cid}", chat_act) for cid in chats_of(p) if chat_act] + [(g["on"], g["act"]) for g in p.get("grants") or [] if g.get("on") and g.get("act")]

def load(user: str, face_id: str, p: dict) -> list:
    sc, acct, pr = S(), _acct(face_id), _PR()
    if (old := LOADED.pop((user, face_id), "")) and old in sc["subs"](): sc["end"](acct, old)
    if not p:
        if pr and hasattr(pr, "set_collab_focus"): pr.set_collab_focus(user, face_id, acct, "")
        return []
    if pr and hasattr(pr, "set_collab_focus"):
        pr.set_collab_focus(user, face_id, acct, p.get("muninn_slug") or "")
    sid = sc["spawn"](acct, f"""collab-{p["id"]}""", also=[user], note=f"""project {p.get("title", "")}""")
    LOADED[(user, face_id)] = sid
    refused = []
    for on, act in _asks(user, p):
        try: sc["grant"](user, sid, on, act, note=f"""project {p.get("title", "")}""")
        except PermissionError as e: refused.append((on, act, str(e)))
    return refused

def _ensure(user: str, face_id: str, p: dict):
    if LOADED.get((user, face_id)) != _sid(_acct(face_id), p["id"]) or _sid(_acct(face_id), p["id"]) not in S()["subs"](): load(user, face_id, p)

def _reload(user: str, face_id: str, p: dict):
    if LOADED.get((user, face_id)) == _sid(_acct(face_id), p["id"]): load(user, face_id, p)

async def _open(request, imr, face_id: str, pid: str, at: str = ""):
    face = C.AV.lib.get("face", face_id)
    vid = next((v["id"] for v in face.get("views", []) if any(sp["panel"] == "workspace" for r in ("main", "left", "right") for sp in v.get(r, []))), "")
    return await C.IM.scripts["corvid_open_tab"][0](request, {"id": face_id, "project": pid, "ptab": at, **({"view": vid} if vid else {})}, imr)

async def p_projects(c) -> str:
    user, cur, acct = C._user(c.request), c.tab.get("project", ""), _acct(c.host)
    ps = _projects(user, face_id=c.host)
    personal = [p for p in ps if p.get("muninn_slug") and p.get("scope") == "user" and p.get("owner") == user]
    shared = [p for p in ps if p not in personal]

    def row(p):
        is_loaded = p["id"] == cur
        perm = p.get("tessa") or "none"
        if is_loaded and perm == "none" and p.get("scope") == "user":
            perm_lbl = f"{acct}: focus read"
        else:
            perm_lbl = f"{acct}: {perm}"
        tag = "common" if p.get("scope") == "common" else (f'shared ({p.get("owner")})' if p.get("scope") == "user" and p.get("owner") and p.get("owner") != user else ("legacy" if p.get("scope") == "legacy" else ("personal" if p.get("muninn_slug") else "workspace")))
        info = C._dim(f"""{tag} | {perm_lbl} | {sum(1 for _ in _walk(p.get("tabs")))} tab(s) | prio {p.get("priority", 5)}""")
        return f"""<div class="list-row row cv-talk{" cv-on" if is_loaded else ""}" id="cv-proj-row-{p["id"]}" data-find="{C._esc((p.get("title", "") + " " + p.get("folder", "") + " " + p.get("muninn_slug", "")).lower())}"><span class="grow cv-link" {C._act("proj_load", face=c.host, pid=p["id"])}>{C._esc(p.get("title") or p["id"])}{info}</span>{C._btn("&#x22EF;", "proj_meta", "ui-btn cv-small", title="Rename, collaborator access, folder, notes, delete", face=c.host, pid=p["id"])}</div>"""

    def render_group(title: str, sub: str, items: list, empty_txt: str, gid: str) -> str:
        folders = sorted({p["folder"] for p in items if p.get("folder")}, key=str.lower)
        fold = lambda name: f"""<details class="cv-folder list-row" id="{C._elid(gid + "-" + name)}" {"open" if any(p["id"] == cur and p.get("folder") == name for p in items) else ""}><summary class="row"><b class="grow">&#x1F4C1; {C._esc(name)}</b><span class="cv-dim">{sum(p.get("folder") == name for p in items)}</span></summary>{"".join(row(p) for p in items if p.get("folder") == name)}</details>"""
        body = "".join(fold(n) for n in folders) + "".join(row(p) for p in items if not p.get("folder"))
        return f"""<div style="margin-top:.45rem"><div class="row" style="border-bottom:var(--border-thick) solid var(--border);padding-bottom:.15rem;margin-bottom:.25rem"><b>{C._esc(title)}</b><span class="chip" style="margin-left:.3rem">{len(items)}</span><span class="cv-dim grow" style="text-align:right">{C._esc(sub)}</span></div>{body or C._dim(empty_txt)}</div>"""

    unload = C._btn("Load none", "proj_load", "ui-btn cv-small", title="Clear active project focus", face=c.host, pid="") if cur else ""
    sec_personal = render_group("Personal", f"_users/{user}/projects/", personal, "No personal projects yet. Click New project above.", "cv-pfold-u")
    sec_shared = render_group("Common & Shared", "_common/projects/", shared, "No common or shared projects yet.", "cv-pfold-s")
    return f"""<div class="cv-talks"><div class="row">{C._btn("New project", "proj_new", face=c.host)}{unload}<input class="module-select grow" placeholder="find by title or folder" oninput="cvTalkFind(this)"></div><div id="cv-proj-new-slot"></div>{sec_personal}{sec_shared}{_removed(c, user)}</div>{C._FIND_JS}"""

def _removed(c, user: str) -> str:
    gone = _projects(user, "removed")
    row = lambda p: f"""<div class="list-row row"><span class="grow">{C._esc(p.get("title") or p["id"])}{C._dim(f"removed {C._when(p.get('removed'))}")}</span>{C._btn("Bring back", "proj_restore", "ui-btn cv-small", face=c.host, pid=p["id"])}{C._btn("Delete for good", "proj_purge", "ui-btn cv-small cv-danger", face=c.host, pid=p["id"], confirm="Delete this workspace pointer for good?")}</div>"""
    return f"""<details class="cv-folder list-row"><summary class="row"><span class="grow cv-dim">Removed</span><span class="cv-dim">{len(gone)}</span></summary>{"".join(row(p) for p in gone)}</details>""" if gone else ""

def _label(user: str, show: dict) -> str:
    if show.get("mfile"): return show["mfile"].rsplit("/", 1)[-1]
    if show.get("chat"): return C._talk(user, show["chat"])["title"] if (C._talk_dir(user) / f"""{show["chat"]}.json""").exists() else "Chat"
    if show.get("run"): return (C.AV.director.runs[show["run"]].plan.get("name") or show["run"]) if show["run"] in C.AV.director.runs else "Run"
    f = C.AV.lib.get("face", show["face"]) if C.AV.lib.has("face", show.get("face", "")) else {}
    return " - ".join(x for x in (f.get("name") or show.get("face", ""), next((v.get("name") or v["id"] for v in C._views(f) if v["id"] == show.get("view")), "") if f else "") if x)

def _choices(request, host: str, p: dict = None) -> list:
    user, pr = C._user(request), _PR()
    mfiles = []
    if pr and p and p.get("muninn_slug") and pr.exists(p["muninn_slug"], user):
        mfiles = [(f"mfile:{rel}", f"project file: {rel}") for rel in pr.files(p["muninn_slug"], user) if not rel.startswith("data/") and rel != "_project.json"]
    talks = sorted((json.loads(f.read_text()) for f in C._talk_dir(user).glob("*.json")), key=lambda t: t["changed"], reverse=True)
    fname = lambda fid: (C.AV.lib.get("face", fid).get("name") or fid) if C.AV.lib.has("face", fid) else fid
    runs = sorted((r for r in C.AV.director.runs.values() if not r.meta.get("parent") and (C._admin(request) or r.meta.get("owner") == user)), key=lambda r: r.meta["created"], reverse=True)[:30]
    views = [(f"""face:{f["id"]}:{v["id"]}""", f"""view: {f.get("name") or f["id"]}{" - " + (v.get("name") or v["id"]) if v["id"] else ""}""") for f in C._faces() if f["id"] != host for v in (C._views(f) or [{"id": ""}])]
    return [*mfiles, ("chat_new", "a new chat"), *((f"""chat:{t["id"]}""", f"""chat ({fname(t["face"])}): {t["title"]}""") for t in talks), *((f"run:{r.id}", f"""run: {r.plan.get("name") or r.id} - {C._when(r.meta["created"])} {C._about(r)[:60]}""") for r in runs), *views]

def _quick_files_bar(user: str, face_id: str, p: dict) -> str:
    pr = _PR()
    if not (pr and p.get("muninn_slug") and pr.exists(p["muninn_slug"], user)): return ""
    fs = [f for f in pr.files(p["muninn_slug"], user) if f != "_project.json"]
    if not fs: return C._dim("No files in this Muninn project yet (create them in Muninn, Wiki, FMS, or ask your collaborator to propose them).")
    btns = "".join(C._btn(f, "proj_mfile_open", "ui-btn cv-small mono", face=face_id, pid=p["id"], file=f) for f in fs)
    return f"""<div class="list-row"><div class="cv-dim" style="margin-bottom:.25rem">Project files ({C._esc(p["muninn_slug"])}, {len(fs)} file(s)) - click to open in a tab:</div><div class="row" style="flex-wrap:wrap;gap:.3rem;max-height:11rem;overflow-y:auto">{btns}</div></div>"""

async def p_workspace(c) -> str:
    user = C._user(c.request)
    p = _proj(user, c.tab.get("project", ""), c.host)
    if not p: return f"""<div id="cv-collab-ws">{C._dim("Pick a project on the left, or make one. Your stream (right) is here either way: loading a project tells your collaborator what you are working on.")}{temp_pool_html(user, c.host)}</div>"""
    _ensure(user, c.host, p)
    want, at, level, node, rows = [int(x) for x in str(c.tab.get("ptab", "")).split(".") if x.isdigit()], [], p.get("tabs") or [], None, ""
    for depth in range(len(want) + 1):
        if not level: break
        on = want[depth] if depth < len(want) and want[depth] < len(level) else None
        rows += C._tab_row(f"cv-ptab-{depth}", c.host, [(tb.get("name") or f"Tab {n + 1}", n == on, {"ptab": ".".join(map(str, [*at, n]))}) for n, tb in enumerate(level)])
        if on is None: break
        at, node, level = [*at, on], level[on], level[on].get("tabs") or []
    here = ".".join(map(str, at))
    opts = _choices(c.request, c.host, p)
    default_opt = opts[0][0] if opts else "chat_new"
    add = f"""<form id="cv-proj-add" class="row" onsubmit="return false"><select name="what" class="module-select grow" title="What the new tab shows">{C._options(opts, default_opt)}</select><label title="Inside the tab shown, as a tab of its own row"><input type="checkbox" name="under" value="1"{"" if node else " disabled"}> inside this tab</label>{C._btn("Add a tab", "proj_add", face=c.host, pid=p["id"], at=here, include="#cv-proj-add")}</form>"""
    body = await _content(c, user, p, node, here) if node else (_quick_files_bar(user, c.host, p) or C._dim("No tab is open: pick one above, or add one."))
    acct = _acct(c.host)
    badges = f"""<span class="chip mono">{C._esc(p["muninn_slug"])}</span><span class="chip">{C._esc(acct)}: {C._esc(p.get("tessa") or "none")}</span>""" if p.get("muninn_slug") else ""
    return f"""<div id="cv-collab-ws"><div class="row" style="flex-wrap:wrap;gap:.35rem"><b class="grow">{C._esc(p.get("title") or p["id"])}</b>{badges}</div>{rows}{body}{temp_pool_html(user, c.host)}<details class="list-row" id="cv-proj-more"><summary class="cv-dim">Add a tab, files, and collaborator access</summary>{_quick_files_bar(user, c.host, p) if node else ""}{add}{_reach(user, p, c.host)}</details></div>"""

def _mfile_view(user: str, face_id: str, p: dict, rel: str, here: str, editing: bool = False, note: str = "") -> str:
    pr = _PR()
    slug = p.get("muninn_slug") or ""
    if not (pr and slug and pr.exists(slug, user)): return C._note("This Muninn project is no longer available.", True)
    can_w = pr._may(slug, user, "write", rel)
    try:
        text = pr.read(slug, rel, user)
    except UnicodeDecodeError:
        can_w = False
        fp = pr._path(slug, rel) if hasattr(pr, "_path") else None
        ext_t = C.BI.extract_file_text(fp) if (fp and fp.is_file()) else ""
        if ext_t:
            text = f"[Extracted text preview of {rel} ({fp.stat().st_size:,} bytes):]\n\n" + ext_t[:40000]
        else:
            sz = fp.stat().st_size if (fp and fp.is_file()) else 0
            text = f"[Binary file: {rel} ({sz:,} bytes) - readable by Slot 2+ via excel_read / inspect_image or openable in FMS/Muninn.]"
    except Exception as e:
        return C._note(f"Cannot read {C._esc(rel)}: {C._esc(e)}", True)
    out_btn = C._btn("Close tab", "proj_untab", "ui-btn cv-small", face=face_id, pid=p["id"], at=here)
    edit_btn = C._btn("Edit", "proj_mfile_edit", "ui-btn cv-small", face=face_id, pid=p["id"], file=rel, at=here) if can_w and not editing else ""
    did = f"""cv-mfile-{C._elid(p["id"] + "-" + rel)}"""
    if editing and can_w:
        fid = f"{did}-f"
        body = f"""<form id="{fid}" onsubmit="return false"><textarea name="text" class="cm-input mono" rows="20" style="width:100%">{C._esc(text)}</textarea><div class="row" style="gap:.3rem;margin-top:.3rem">{C._btn("Save", "proj_mfile_save", face=face_id, pid=p["id"], file=rel, at=here, include="#" + fid)}{C._btn("Cancel", "proj_mfile_edit", "ui-btn cv-small", face=face_id, pid=p["id"], file=rel, at=here, cancel="1")}</div></form>"""
    else:
        body = f"""<div class="md-body">{C.BI.md_plus_transpiler(text)}</div>""" if rel.endswith(".md") else f"""<pre class="quote-block mono pre-wrap">{C._esc(text)}</pre>"""
    return f"""<div id="{did}"><div class="row" style="gap:.3rem;margin-bottom:.35rem"><b class="mono grow">{C._esc(rel)}</b>{edit_btn}{out_btn}</div>{C._note(note) if note else ""}{body}</div>"""

async def _content(c, user: str, p: dict, node: dict, here: str) -> str:
    sh = node.get("show") or {}
    if rel := sh.get("mfile"):
        return _mfile_view(user, c.host, p, rel, here)
    out = C._btn("Take this tab out", "proj_untab", "ui-btn cv-small", face=c.host, pid=p["id"], at=here, confirm="Take this tab (and the tabs inside it) out of the project? What it shows stays.")
    if cid := sh.get("chat"):
        if not (C._talk_dir(user) / f"{cid}.json").exists(): return C._note("The chat this tab pointed to is no longer there.", True) + out
        t = C._talk(user, cid)
        head = f"""<b id="cv-talk-title-{t["id"]}">{C._esc(t["title"])}</b> {C._btn("Its settings", "open_tab", "ui-btn cv-small", title="Open it in its own face, with what answers there and its values", id=t["face"], **{C._cid_key(t["face"]): t["id"]})} {out}"""
        return f"""<div class="cv-chat" style="height:70vh">{C._cm(t["face"]).shell(t["id"], C._acted(t), user=c.request.state.user, header_html=head, is_working=C._working(t), stop_intent=C._stop_vals(t["id"]), think=C._think_now(C._conv_spec(C.AV.lib.get("face", t["face"])), t) if C.AV.lib.has("face", t.get("face", "")) else None, extra_footer=C.MEDIA.attach_html(t["id"]))}</div>"""
    if rid := sh.get("run"): return (C._run_view(C._run(c.request, rid), c.request) if rid in C.AV.director.runs else C._note("The run this tab pointed to is no longer kept.", True)) + out
    if not C.AV.lib.has("face", sh.get("face", "")): return C._note(f"""The face "{sh.get("face", "")}" this tab pointed to is no longer there.""", True) + out
    f = C.AV.lib.get("face", sh["face"])
    lay = C._layout(f, {"view": sh.get("view", "")})
    vid = lay["id"] if C._views(f) else ""
    return "".join(C._sec(spec.get("title", ""), C._later(f["id"], vid, "main", n, c.host)) for n, spec in enumerate(lay.get("main", []))) + out

def _reach(user: str, p: dict, host: str) -> str:
    acct, sid, asks = _acct(host), _sid(_acct(host), p["id"]), _asks(user, p)
    mn_note = f"""Muninn mask for {acct} on {p["muninn_slug"]}: {p.get("tessa") or "none"} (owner changes this in &#x22EF; or in Muninn > Who sees what). """ if p.get("muninn_slug") else ""
    if not asks: return C._dim(f"""{mn_note}Acts here as {sid}; chat access is set in &#x22EF;.""")
    return C._dim(f"{mn_note}Acts here as {sid}:") + "".join(C._dim(f"""{C._esc(act)} {C._esc(on)}: {"yes" if ok else "no"} - {C._esc(how)}""") for on, act in asks for ok, how in [S()["why"](sid, on, act)])

# --- Intents ---

async def _h_new(request, payload, imr):
    face_id, acct = payload["face"], _acct(payload["face"])
    fid = "cv-proj-new-f"
    pr = _PR()
    if not pr:
        user, p = C._user(request), {"id": uuid.uuid4().hex[:10], "title": "New project", "tabs": []}
        _save(user, p)
        load(user, face_id, p)
        return await _open(request, imr, face_id, p["id"])
    form = f"""<form id="{fid}" class="cv-form list-row" onsubmit="return false">
        <input name="name" class="module-select" style="width:100%" placeholder="Project name (e.g. World Building)" required>
        <input name="about" class="module-select" style="width:100%" placeholder="One-line description (optional)">
        <div class="row"><span class="cv-dim">Space</span><select name="scope" class="module-select grow"><option value="user" selected>Personal (_users/&lt;you&gt;/projects/)</option><option value="common">Common (_common/projects/)</option></select></div>
        <div class="row"><span class="cv-dim">{C._esc(acct)} access</span><select name="access" class="module-select grow">{C._options([(k, k) for k in REACH], "take part")}</select></div>
        <div class="row">{C._btn("Create project", "proj_create", face=face_id, include="#" + fid)}{C._btn("Cancel", "proj_create", "ui-btn cv-small", face=face_id, cancel="1")}</div>
    </form>"""
    return imr.oob(form, "cv-proj-new-slot")

async def _h_create(request, payload, imr):
    if payload.get("cancel"): return imr.oob("", "cv-proj-new-slot")
    user, face_id, acct, pr = C._user(request), payload["face"], _acct(payload["face"]), _PR()
    name = str(payload.get("name") or "").strip()
    if not name: return imr.oob(C._note("Project name is required.", True), "cv-msg")
    about = str(payload.get("about") or "").strip()
    scope = "common" if payload.get("scope") == "common" else "user"
    level = payload.get("access") if payload.get("access") in REACH else "take part"
    masks = {acct: dict(pr.MASK_PRESETS[level])} if pr.MASK_PRESETS.get(level) else {}
    try:
        ref = pr.new(name, name, about, user, masks=masks, scope=scope)
    except Exception as e:
        return imr.oob(C._note(f"Could not create project: {e}", True), "cv-msg")
    p = ensure_overlay(user, ref, face_id)
    load(user, face_id, p)
    return await _open(request, imr, face_id, p["id"])

async def _h_load(request, payload, imr):
    """Switches focused project cleanly WITHOUT redrawing the right Interaction Toolbar or clearing unsent chat input!"""
    user, face_id, pid = C._user(request), payload["face"], payload.get("pid", "")
    p = _proj(user, pid, face_id)
    refused = load(user, face_id, p)
    state = C._tabs(await C.TM._load(request), user)
    tab = state["tabs"].get(face_id)
    if tab is not None and state.get("active") == face_id and (tab.get("view") in ("", "collab")):
        tab["project"] = pid
        tab["ptab"] = ""
        await C.TM._save(request, state)
        face = C.AV.lib.get("face", face_id)
        ws_html = await p_workspace(C.SimpleNamespace(request=request, face=face, spec={"panel": "workspace"}, key="collab:main.0", tab=tab, host=face_id))
        imr.oob(ws_html, "cv-collab-ws", swap="outerHTML")
        t = stream_of(face, user=user, ident_id=tab.get("identity", ""))
        left = "".join(f"""<div class="cv-dim">Left out until it exists: {C._esc(x)}.</div>""" for x in own(t)["missing"])
        imr.oob(f"{_on(p)}{left}", f"cv-stream-on-{face_id}")
        C._changed(imr, "projects")
    else:
        imr = await _open(request, imr, face_id, pid)
    return imr.oob(C._note("; ".join(f"{act} {on}: {why}" for on, act, why in refused), True), "cv-msg") if refused else imr

async def _h_meta(request, payload, imr):
    user, face_id, acct = C._user(request), payload["face"], _acct(payload["face"])
    p, fid = _proj(user, payload["pid"], face_id), f"""cv-pm-{payload["pid"]}"""
    if not p: return imr
    is_mn = bool(p.get("muninn_slug"))
    pr = _PR()
    is_owner = (not is_mn) or (pr._is_governor(p["muninn_slug"], pr._meta(p["muninn_slug"], user), user) if pr else (not p.get("owner") or p.get("owner") == user))
    folders = C._option("", "(no folder)", p.get("folder", "")) + "".join(C._option(f, f, p.get("folder", "")) for f in sorted({x["folder"] for x in _projects(user, face_id=face_id) if x.get("folder")}, key=str.lower))
    lvl_opts = [(k, k) for k in REACH] + ([("custom", "custom (keep _project.json globs)")] if p.get("tessa") == "custom" else [])
    del_lbl = "Delete project" if (is_mn and is_owner) else "Remove"
    del_cfm = f"""Permanently delete Muninn project {p.get("title") or p["id"]} ({p["muninn_slug"]}) and all of its files?""" if (is_mn and is_owner) else "Remove this project from Collab?"
    title_inp = f"""<input name="title" class="module-select" style="width:100%" value="{C._esc(p.get("title", ""))}" title="Project title"{" readonly" if not is_owner else ""}>"""
    about_inp = f"""<input name="about" class="module-select" style="width:100%" value="{C._esc(p.get("about", ""))}" placeholder="One-line description (stored in Muninn _project.json)"{" readonly" if not is_owner else ""}>""" if is_mn else ""
    form = f"""<form id="{fid}" class="cv-form" style="width:100%" onsubmit="return false">{title_inp}{about_inp}<div class="row"><select name="folder" class="module-select grow" title="Collab sidebar folder">{folders}</select><input name="new_folder" class="module-select grow" placeholder="or a new folder"></div><textarea name="context" class="cm-input" rows="3" style="width:100%" placeholder="Extra notes for {C._esc(acct)} while this project is loaded">{C._esc(p.get("context", ""))}</textarea><div class="row"><span title="Updates BOTH the Muninn user mask (if owner) and Collab chat scope">{C._esc(acct)} access</span><select name="tessa" class="module-select grow">{C._options(lvl_opts, p.get("tessa") or "none")}</select><input name="tessa_reads" type="number" min="1" style="width:5em" value="{C._esc(p.get("tessa_reads") or 6)}" title="Latest chat messages included"></div><div class="row"><span title="When and how {C._esc(acct)} may work on this project">Autonomy</span><select name="access_mode" class="module-select grow">{C._options(ACCESS_MODES, p.get("access_mode") or "present_focused")}</select><span title="Project priority (1 = highest, 10 = lowest)">Prio</span><input name="priority" type="number" min="1" max="10" style="width:4em" value="{C._esc(p.get("priority") or 5)}"></div><div class="row">{C._btn("Save", "proj_meta_save", face=face_id, pid=p["id"], include="#" + fid)}<span class="grow"></span>{C._btn(del_lbl, "proj_meta_save", "ui-btn cv-small cv-danger", face=face_id, pid=p["id"], drop="1", confirm=del_cfm)}{C._btn("Cancel", "proj_meta_save", "ui-btn cv-small", face=face_id, pid=p["id"], cancel="1")}</div></form>"""
    return imr.oob(form, f"""cv-proj-row-{p["id"]}""")

async def _h_meta_save(request, payload, imr):
    user, face_id, acct, pr = C._user(request), payload["face"], _acct(payload["face"]), _PR()
    p = _proj(user, payload["pid"], face_id)
    if not p: return imr
    slug = p.get("muninn_slug") or ""
    is_owner = (not slug) or (pr._is_governor(slug, pr._meta(slug, user), user) if pr else (not p.get("owner") or p.get("owner") == user))
    if payload.get("drop"):
        if LOADED.get((user, face_id)) == _sid(acct, p["id"]): load(user, face_id, {})
        if slug and pr and is_owner and pr.exists(slug, user):
            pr.delete_project(slug, user)
            (_dir(user) / f"""{p["id"]}.json""").unlink(missing_ok=True)
        elif not slug:
            _aside(user).mkdir(parents=True, exist_ok=True)
            C.BI.write_json_atomic(_aside(user) / f"""{p["id"]}.json""", {**p, "removed": time.time()})
            (_dir(user) / f"""{p["id"]}.json""").unlink(missing_ok=True)
        else:
            (_dir(user) / f"""{p["id"]}.json""").unlink(missing_ok=True)
        return await _open(request, imr, face_id, "")
    if not payload.get("cancel"):
        new_title = (payload.get("title") or "").strip() or p.get("title", "")
        new_about = payload.get("about") if "about" in payload else p.get("about", "")
        new_lvl = payload.get("tessa") if (payload.get("tessa") in REACH or payload.get("tessa") == "custom") else "none"
        if slug and pr and is_owner and pr.exists(slug, user):
            pr.update_meta(slug, user, name=new_title, about=new_about)
            if new_lvl != "custom": pr.set_mask(slug, acct, new_lvl, user)
        updated = {
            **p,
            "title": new_title,
            "about": new_about,
            "folder": (payload.get("new_folder") or "").strip() or payload.get("folder") or "",
            "context": payload.get("context", ""),
            "tessa": new_lvl,
            "tessa_reads": int(payload.get("tessa_reads") or 6),
            "access_mode": payload.get("access_mode") or "present_focused",
            "priority": int(payload.get("priority") or 5),
        }
        _save(user, updated)
        _reload(user, face_id, updated)
        if LOADED.get((user, face_id)) == _sid(acct, updated["id"]): imr.oob(_on(updated), f"cv-stream-on-{face_id}")
    return await C._refresh(request, imr, face_id, regions=("left", "main"))

async def _h_restore(request, payload, imr):
    user, f = C._user(request), _aside(C._user(request)) / f"""{payload["pid"]}.json"""
    _save(user, {k: v for k, v in json.loads(f.read_text()).items() if k != "removed"})
    f.unlink()
    return await C._refresh(request, imr, payload["face"], regions=("left", "main"))

async def _h_purge(request, payload, imr):
    (_aside(C._user(request)) / f"""{payload["pid"]}.json""").unlink()
    return await C._refresh(request, imr, payload["face"], regions=("left", "main"))

async def _h_add(request, payload, imr):
    user, face_id = C._user(request), payload["face"]
    p = _proj(user, payload["pid"], face_id)
    kind, _, ref = payload.get("what", "chat_new").partition(":")
    if kind == "chat_new": kind, ref = "chat", C._talk_new(user, "chat")["id"]
    if kind == "mfile": show = {"mfile": ref}
    elif kind == "chat": show = {"chat": ref}
    elif kind == "run": show = {"run": ref}
    else: show = {"face": ref.partition(":")[0], "view": ref.partition(":")[2]}
    at = [int(x) for x in str(payload.get("at", "")).split(".") if x.isdigit()]
    base, level = at if payload.get("under") else at[:-1], p.setdefault("tabs", [])
    for n in base: level = level[n].setdefault("tabs", [])
    level.append({"name": _label(user, show), "show": show})
    _save(user, p)
    _reload(user, face_id, p)
    return await _open(request, imr, face_id, p["id"], ".".join(map(str, [*base, len(level) - 1])))

async def _h_mfile_open(request, payload, imr):
    """Opens a Muninn project file as a tab (reusing existing tab if already open)."""
    user, face_id, rel = C._user(request), payload["face"], payload["file"]
    p = _proj(user, payload["pid"], face_id)
    tabs = p.setdefault("tabs", [])
    idx = next((i for i, tb in enumerate(tabs) if (tb.get("show") or {}).get("mfile") == rel), None)
    if idx is None:
        tabs.append({"name": rel.rsplit("/", 1)[-1], "show": {"mfile": rel}})
        idx = len(tabs) - 1
        _save(user, p)
    return await _open(request, imr, face_id, p["id"], str(idx))

async def _h_mfile_edit(request, payload, imr):
    user, face_id, rel = C._user(request), payload["face"], payload["file"]
    p = _proj(user, payload["pid"], face_id)
    did = f"""cv-mfile-{C._elid(p["id"] + "-" + rel)}"""
    return imr.oob(_mfile_view(user, face_id, p, rel, payload.get("at", ""), editing=not payload.get("cancel")), did, swap="outerHTML")

async def _h_mfile_save(request, payload, imr):
    user, face_id, rel = C._user(request), payload["face"], payload["file"]
    p, pr = _proj(user, payload["pid"], face_id), _PR()
    res = pr.save(p["muninn_slug"], rel, str(payload.get("text") or "").replace("\r\n", "\n"), user)
    note = "Saved." if res.get("done") == "written" else "Proposed for owner approval."
    did = f"""cv-mfile-{C._elid(p["id"] + "-" + rel)}"""
    return imr.oob(_mfile_view(user, face_id, p, rel, payload.get("at", ""), editing=False, note=note), did, swap="outerHTML")

async def _h_untab(request, payload, imr):
    user, face_id = C._user(request), payload["face"]
    p = _proj(user, payload["pid"], face_id)
    at = [int(x) for x in str(payload.get("at", "")).split(".") if x.isdigit()]
    level = p.get("tabs") or []
    for n in at[:-1]: level = level[n].get("tabs") or []
    if at and at[-1] < len(level): level.pop(at[-1])
    _save(user, p)
    _reload(user, face_id, p)
    return await _open(request, imr, face_id, p["id"], ".".join(map(str, at[:-1])))
