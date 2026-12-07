"""collab_view.py - Tessa's Collab: the AI account's one stream (right), the collab projects set before it (left) and the loaded project's workspace (middle).
Memory/knowledge groups are NOT queried synchronously on every chat turn by default (which stalls replies when a knowledge group is slow or empty): instead the AI is told its memory group name so it can query it asynchronously as a tool (start_task -> knowledge_ask) on demand, unless the conversation explicitly enables auto_recall."""
import os, json, time, uuid

C = None
AI_USER = os.getenv("AI_USER", "aviary")
REACH = {"none": "", "see": "see", "take part": "use", "organize": "edit"}
ACCESS_MODES = (("present_focused", "only when I am present & focused"), ("autonomous_propose", "autonomous in background (submit proposals)"), ("autonomous_copy", "autonomous via own-space copy (iterate freely, propose when ready)"))
LOADED = {}

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_proj_{n}": [fn] for n, fn in (("new", _h_new), ("load", _h_load), ("meta", _h_meta), ("meta_save", _h_meta_save), ("add", _h_add), ("untab", _h_untab), ("restore", _h_restore), ("purge", _h_purge))})

def S() -> dict: return C.ENV["services"]["scope"]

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

def stream_of(face: dict):
    if not (sp := _spec(face)): return None
    cid = f"""stream-{account(sp.get("identity", ""))}"""
    if path(cid).exists(): return json.loads(path(cid).read_text())
    t = {"id": cid, "face": face["id"], "identity": sp.get("identity", ""), "ai": account(sp.get("identity", "")), "title": _ident(sp.get("identity", "")).get("name") or cid, "messages": [], "pins": {}, "pending": "", "changed": time.time()}
    path(cid).parent.mkdir(parents=True, exist_ok=True)
    C.BI.write_json_atomic(path(cid), t)
    return t

def _all(t: dict, user: str) -> bool: return not is_stream(t["id"]) or S()["admin"](user)

def shown(t: dict, user: str) -> list:
    """Messages shown in the active stream window: respects the current day boundary (`day_after` set by Start a new day) so previous days clear off screen while remaining archived in the stream file."""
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
    return {"with": C._user(request), "project": (C._tabs(await C.TM._load(request))["tabs"].get(t["face"]) or {}).get("project", "")}

def answer_tags(t: dict) -> dict: return {k: v for k, v in next((m for m in reversed(t["messages"]) if m["role"] == "user"), {}).items() if k in ("with", "project")} if is_stream(t["id"]) else {}
def cut_refused(t: dict, i: int, user: str) -> str: return "Someone else has spoken in this stream since then: say it again as a new message instead." if is_stream(t["id"]) and any(m.get("with", user) != user for m in t["messages"][i + 1:]) else ""

def with_project(t: dict, user: str, params: dict, inputs: dict) -> dict:
    """Adds AI account reach, held LoRAs, on-demand memory group hint (so knowledge is queried asynchronously as a tool instead of blocking every turn), and loaded collab project context."""
    if is_stream(t["id"]) and "reach" in params and not inputs.get("reach"): inputs = {**inputs, "reach": t["ai"]}
    if is_stream(t["id"]) and "loras" in params and not inputs.get("loras") and (have := own(t)["loras"]): inputs = {**inputs, "loras": have}
    if not (is_stream(t["id"]) and "system" in params): return inputs
    extra = ["This is the live interactive main stream (capped at a few quick rounds so conversation is never blocked). Never run multi-step coding, file-editing, or deep-research loops inline here: hand them to `delegate` (runs in background by default; you may pass a specialized `profile`, `skills`, `instructions`, or `model`/`~pool|...`) and reply immediately."]
    if (mem := own(t)["memory"]) and not (t.get("inputs") or {}).get("auto_recall"):
        extra.append(f"""Your long-term memory knowledge group is "{mem}". Query it on demand (preferably asynchronously via start_task with tool "knowledge_ask") when past context is actually needed; it is not queried synchronously on every message.""")
    if (p := _proj(user, answer_tags(t).get("project", ""))):
        seen = "".join(_seen_chat(user, t["ai"], p, cid) for cid in chats_of(p))
        extra.append(f"""What we are working on now: {p.get("title", "")}\n{p.get("context", "")}{seen}""")
    return {**inputs, "system": "\n\n".join(x for x in (inputs.get("system", ""), *extra) if x).strip()} if extra else inputs

def _offered(cap: str) -> set: return {x["name"] for o in C._offers_now() for x in o["assets"] if cap in (x.get("capabilities") or [])}

def own(t: dict) -> dict:
    i, lo, kn = ident_of(t), _offered("lora"), _offered("knowledge_query")
    got = {n: next((x for x in (n, f"{n}.gguf") if x in lo), "") for n in i.get("loras") or []}
    mem = str(i.get("memory") or "").strip()
    missing = [f"LoRA {n}: no machine holds it yet (it goes in a machine's loras folder)" for n, x in got.items() if not x] + ([f"memory {mem}: no knowledge group by that name yet (Kimi > Groups)"] if mem and mem not in kn else [])
    return {"loras": [x for x in got.values() if x], "memory": mem if mem in kn else "", "missing": missing}

def pins(t: dict) -> dict:
    """Stream identity pins: its model (or pool) for main. Memory (`library`) is only pinned onto the synchronous chat_turn recall step when `auto_recall` is explicitly enabled; otherwise knowledge is used asynchronously as a tool."""
    if not is_stream(t["id"]): return {}
    i, m = ident_of(t), own(t)["memory"]
    auto_recall = bool((t.get("inputs") or {}).get("auto_recall"))
    return {**({"main": C._cand(i["model"])} if i.get("model") else {}), **({"library": {"asset": m}} if m and auto_recall else {})}

def _seen_chat(user: str, acct: str, p: dict, cid: str) -> str:
    if not ((C._talk_dir(user) / f"{cid}.json").exists() and S()["may"](f"""{acct}/collab-{p["id"]}""", f"conversation:{user}/{cid}", "see")): return ""
    t, n = C._talk(user, cid), int(p.get("tessa_reads") or 6)
    lines = "\n".join(f"""{m["role"]}: {m["content"]}""" for m in t["messages"][-n:] if m["role"] in ("user", "assistant"))
    return f"""\n\nThe project's chat "{t["title"]}", its latest messages:\n{lines}"""

async def p_stream(c) -> str:
    t, user = stream_of(c.face), C._user(c.request)
    ok, how = may_use(user, t["ai"])
    if not ok: return C._note(f"""You may not talk with {t["title"]} here ({how}). Talking with it is the grant use on ai:{t["ai"]}, given in Settings > Users and scopes.""", True)
    left = "".join(f"""<div class="cv-dim">Left out until it exists: {C._esc(x)}.</div>""" for x in own(t)["missing"])
    lc = C.AV.executive.lifecycle() if hasattr(C.AV, "executive") else "background"
    head = f"""<div class="row"><b>{C._esc(ident_of(t).get("name") or t["title"])}</b> <span class="chip">{C._esc(lc)}</span><span class="grow"></span><button type="button" class="ui-btn cv-small cv-mob-toggle" onclick="UI_toggleToolbar('cv-rightbar')" title="Hide interaction panel">&#x2715;</button></div><div class="cv-dim" id="cv-stream-on-{c.face["id"]}">{_on(_proj(user, c.tab.get("project", "")))}</div>{left}"""
    spec = C._conv_spec(c.face)
    return f"""<div class="cv-chat" style="height:80vh">{C._cm(c.face["id"]).shell(t["id"], C._acted({**t, "messages": shown(t, user)}), user=c.request.state.user, header_html=head, is_working=C._working(t), stop_intent=None, think=False, think_toggle=False, stop_enabled=False, show_model=False, show_working=False, voice=bool(spec.get("hear") or spec.get("speak")), voice_opts=C.MEDIA.voice_opts(spec, t), extra_footer=C.MEDIA.attach_html(t["id"]))}</div>"""

def _on(p: dict) -> str: return f"""working on: {C._esc(p.get("title") or p["id"])}""" if p else "no project loaded: nothing in particular is set before it"

# --- Projects (files of pointers) ---

def _dir(user: str): return C.DATA / "projects" / user
def _proj(user: str, pid: str) -> dict: return json.loads(f.read_text()) if pid and (f := _dir(user) / f"{pid}.json").exists() else {}
def _save(user: str, p: dict): C.BI.write_json_atomic(_dir(user) / f"""{p["id"]}.json""", {**p, "changed": time.time()})
def _projects(user: str, where: str = "") -> list: return sorted((json.loads(f.read_text()) for f in (_dir(user) / where).glob("*.json")), key=lambda p: p.get("changed", 0), reverse=True)
def _aside(user: str): return _dir(user) / "removed"
def _walk(tabs: list):
    for tb in tabs or []:
        yield tb
        yield from _walk(tb.get("tabs"))
def chats_of(p: dict) -> list: return [tb["show"]["chat"] for tb in _walk(p.get("tabs")) if (tb.get("show") or {}).get("chat")]
def _asks(user: str, p: dict) -> list: return [(f"conversation:{user}/{cid}", REACH[p.get("tessa") or "none"]) for cid in chats_of(p) if REACH.get(p.get("tessa") or "none")] + [(g["on"], g["act"]) for g in p.get("grants") or [] if g.get("on") and g.get("act")]
def _acct(face_id: str) -> str: return (stream_of(C.AV.lib.get("face", face_id)) or {}).get("ai", AI_USER)
def _sid(acct: str, pid: str) -> str: return f"{acct}/collab-{pid}"

def load(user: str, face_id: str, p: dict) -> list:
    sc, acct = S(), _acct(face_id)
    if (old := LOADED.pop((user, face_id), "")) and old in sc["subs"](): sc["end"](acct, old)
    if not p: return []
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
    user, cur = C._user(c.request), c.tab.get("project", "")
    ps = _projects(user)
    def row(p):
        info = C._dim(f"""{sum(1 for _ in _walk(p.get("tabs")))} tab(s) - Tessa: {p.get("tessa") or "none"} | {p.get("access_mode") or "present_focused"} | prio {p.get("priority", 5)}""")
        return f"""<div class="list-row row cv-talk{" cv-on" if p["id"] == cur else ""}" id="cv-proj-row-{p["id"]}" data-find="{C._esc((p.get("title", "") + " " + p.get("folder", "")).lower())}"><span class="grow cv-link" {C._act("proj_load", face=c.host, pid=p["id"])}>{C._esc(p.get("title") or p["id"])}{info}</span>{C._btn("&#x22EF;", "proj_meta", "ui-btn cv-small", title="Rename, put in a folder, what Tessa is told and may reach, remove", face=c.host, pid=p["id"])}</div>"""
    folders = sorted({p["folder"] for p in ps if p.get("folder")}, key=str.lower)
    fold = lambda name: f"""<details class="cv-folder list-row" id="{C._elid("cv-pfold-" + name)}" {"open" if any(p["id"] == cur and p.get("folder") == name for p in ps) else ""}><summary class="row"><b class="grow">&#x1F4C1; {C._esc(name)}</b><span class="cv-dim">{sum(p.get("folder") == name for p in ps)}</span></summary>{"".join(row(p) for p in ps if p.get("folder") == name)}</details>"""
    unload = C._btn("Load none", "proj_load", "ui-btn cv-small", title="Nothing in particular set before Tessa", face=c.host, pid="") if cur else ""
    return f"""<div class="cv-talks"><div class="row">{C._btn("New project", "proj_new", face=c.host)}{unload}<input class="module-select grow" placeholder="find by title or folder" oninput="cvTalkFind(this)"></div>{"".join(fold(n) for n in folders)}{"".join(row(p) for p in ps if not p.get("folder"))}{C._dim("A project holds pointers to chats, runs and views and its own notes for Tessa, not copies: removing one leaves what it pointed to.") if not ps else ""}{_removed(c, user)}</div>{C._FIND_JS}"""

def _removed(c, user: str) -> str:
    gone = _projects(user, "removed")
    row = lambda p: f"""<div class="list-row row"><span class="grow">{C._esc(p.get("title") or p["id"])}{C._dim(f"removed {C._when(p.get('removed'))}")}</span>{C._btn("Bring back", "proj_restore", "ui-btn cv-small", face=c.host, pid=p["id"])}{C._btn("Delete for good", "proj_purge", "ui-btn cv-small cv-danger", face=c.host, pid=p["id"], confirm="Delete this project for good? Its pointers and its own notes for Tessa end here and cannot be brought back. The chats, runs and views it pointed to stay.")}</div>"""
    return f"""<details class="cv-folder list-row"><summary class="row"><span class="grow cv-dim">Removed</span><span class="cv-dim">{len(gone)}</span></summary>{"".join(row(p) for p in gone)}</details>""" if gone else ""

def _label(user: str, show: dict) -> str:
    if show.get("chat"): return C._talk(user, show["chat"])["title"] if (C._talk_dir(user) / f"""{show["chat"]}.json""").exists() else "Chat"
    if show.get("run"): return (C.AV.director.runs[show["run"]].plan.get("name") or show["run"]) if show["run"] in C.AV.director.runs else "Run"
    f = C.AV.lib.get("face", show["face"]) if C.AV.lib.has("face", show.get("face", "")) else {}
    return " - ".join(x for x in (f.get("name") or show.get("face", ""), next((v.get("name") or v["id"] for v in C._views(f) if v["id"] == show.get("view")), "") if f else "") if x)

def _choices(request, host: str) -> list:
    user = C._user(request)
    talks = sorted((json.loads(f.read_text()) for f in C._talk_dir(user).glob("*.json")), key=lambda t: t["changed"], reverse=True)
    fname = lambda fid: (C.AV.lib.get("face", fid).get("name") or fid) if C.AV.lib.has("face", fid) else fid
    runs = sorted((r for r in C.AV.director.runs.values() if not r.meta.get("parent") and (C._admin(request) or r.meta.get("owner") == user)), key=lambda r: r.meta["created"], reverse=True)[:30]
    views = [(f"""face:{f["id"]}:{v["id"]}""", f"""view: {f.get("name") or f["id"]}{" - " + (v.get("name") or v["id"]) if v["id"] else ""}""") for f in C._faces() if f["id"] != host for v in (C._views(f) or [{"id": ""}])]
    return [("chat_new", "a new chat"), *((f"""chat:{t["id"]}""", f"""chat ({fname(t["face"])}): {t["title"]}""") for t in talks), *((f"run:{r.id}", f"""run: {r.plan.get("name") or r.id} - {C._when(r.meta["created"])} {C._about(r)[:60]}""") for r in runs), *views]

async def p_workspace(c) -> str:
    user, p = C._user(c.request), _proj(C._user(c.request), c.tab.get("project", ""))
    if not p: return C._dim("Pick a project on the left, or make one. Tessa (right) is here either way: the project loaded here is what it is told you are working on.")
    _ensure(user, c.host, p)
    want, at, level, node, rows = [int(x) for x in str(c.tab.get("ptab", "")).split(".") if x.isdigit()], [], p.get("tabs") or [], None, ""
    for depth in range(len(want) + 1):
        if not level: break
        on = want[depth] if depth < len(want) and want[depth] < len(level) else None
        rows += C._tab_row(f"cv-ptab-{depth}", c.host, [(tb.get("name") or f"Tab {n + 1}", n == on, {"ptab": ".".join(map(str, [*at, n]))}) for n, tb in enumerate(level)])
        if on is None: break
        at, node, level = [*at, on], level[on], level[on].get("tabs") or []
    here = ".".join(map(str, at))
    add = f"""<form id="cv-proj-add" class="row" onsubmit="return false"><select name="what" class="module-select grow" title="What the new tab shows">{C._options(_choices(c.request, c.host), "chat_new")}</select><label title="Inside the tab shown, as a tab of its own row"><input type="checkbox" name="under" value="1"{"" if node else " disabled"}> inside this tab</label>{C._btn("Add a tab", "proj_add", face=c.host, pid=p["id"], at=here, include="#cv-proj-add")}</form>"""
    body = await _content(c, user, p, node, here) if node else C._dim("No tab is open: pick one above, or add one.")
    return f"""<div class="row"><b class="grow">{C._esc(p.get("title") or p["id"])}</b></div>{rows}{body}<details class="list-row" id="cv-proj-more"><summary class="cv-dim">Add a tab, and how far Tessa reaches here</summary>{add}{_reach(user, p, c.host)}</details>"""

async def _content(c, user: str, p: dict, node: dict, here: str) -> str:
    sh, out = node.get("show") or {}, C._btn("Take this tab out", "proj_untab", "ui-btn cv-small", face=c.host, pid=p["id"], at=here, confirm="Take this tab (and the tabs inside it) out of the project? What it shows stays.")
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
    sid, asks = _sid(_acct(host), p["id"]), _asks(user, p)
    if not asks: return C._dim(f"""Tessa is told what this project is (its title and what to tell it) and may not reach its chats. It acts here as {sid}. How far it may reach is in the project's &#x22EF;.""")
    return C._dim(f"Tessa acts here as {sid}:") + "".join(C._dim(f"""{C._esc(act)} {C._esc(on)}: {"yes" if ok else "no"} - {C._esc(how)}""") for on, act in asks for ok, how in [S()["why"](sid, on, act)])

# --- Intents ---

async def _h_new(request, payload, imr):
    user, p = C._user(request), {"id": uuid.uuid4().hex[:10], "title": "New project", "tabs": []}
    _dir(user).mkdir(parents=True, exist_ok=True)
    _save(user, p)
    load(user, payload["face"], p)
    return await _open(request, imr, payload["face"], p["id"])

async def _h_load(request, payload, imr):
    user = C._user(request)
    refused = load(user, payload["face"], _proj(user, payload.get("pid", "")))
    imr = await _open(request, imr, payload["face"], payload.get("pid", ""))
    return imr.oob(C._note("; ".join(f"{act} {on}: {why}" for on, act, why in refused), True), "cv-msg") if refused else imr

async def _h_meta(request, payload, imr):
    user = C._user(request)
    p, fid = _proj(user, payload["pid"]), f"""cv-pm-{payload["pid"]}"""
    folders = C._option("", "(no folder)", p.get("folder", "")) + "".join(C._option(f, f, p.get("folder", "")) for f in sorted({x["folder"] for x in _projects(user) if x.get("folder")}, key=str.lower))
    form = f"""<form id="{fid}" class="cv-form" style="width:100%" onsubmit="return false"><input name="title" class="module-select" style="width:100%" value="{C._esc(p.get("title", ""))}" title="Its title"><div class="row"><select name="folder" class="module-select grow" title="The folder it is in">{folders}</select><input name="new_folder" class="module-select grow" placeholder="or a new folder"></div><textarea name="context" class="cm-input" rows="4" style="width:100%" placeholder="What Tessa is told about this project while it is loaded (with its title)">{C._esc(p.get("context", ""))}</textarea><div class="row"><span title="How far Tessa may reach this project's chats">Tessa and its chats</span><select name="tessa" class="module-select grow">{C._options([(k, k) for k in REACH], p.get("tessa") or "none")}</select><input name="tessa_reads" type="number" min="1" style="width:5em" value="{C._esc(p.get("tessa_reads") or 6)}" title="How many of each chat's latest messages Tessa is given"></div><div class="row"><span title="When and how Tessa may work on this project">Autonomy</span><select name="access_mode" class="module-select grow">{C._options(ACCESS_MODES, p.get("access_mode") or "present_focused")}</select><span title="Project priority (1 = highest, 10 = lowest)">Prio</span><input name="priority" type="number" min="1" max="10" style="width:4em" value="{C._esc(p.get("priority") or 5)}"></div><div class="row">{C._btn("Save", "proj_meta_save", face=payload["face"], pid=p["id"], include="#" + fid)}<span class="grow"></span>{C._btn("Remove", "proj_meta_save", "ui-btn cv-small cv-danger", face=payload["face"], pid=p["id"], drop="1", confirm="Remove this project?")}{C._btn("Cancel", "proj_meta_save", "ui-btn cv-small", face=payload["face"], pid=p["id"], cancel="1")}</div></form>"""
    return imr.oob(form, f"""cv-proj-row-{p["id"]}""")

async def _h_meta_save(request, payload, imr):
    user, face_id = C._user(request), payload["face"]
    p = _proj(user, payload["pid"])
    if payload.get("drop"):
        if LOADED.get((user, face_id)) == _sid(_acct(face_id), p["id"]): load(user, face_id, {})
        _aside(user).mkdir(exist_ok=True)
        C.BI.write_json_atomic(_aside(user) / f"""{p["id"]}.json""", {**p, "removed": time.time()})
        (_dir(user) / f"""{p["id"]}.json""").unlink()
        return await _open(request, imr, face_id, "")
    if not payload.get("cancel"):
        _save(user, p := {**p, "title": (payload.get("title") or "").strip() or p.get("title", ""), "folder": (payload.get("new_folder") or "").strip() or payload.get("folder") or "", "context": payload.get("context", ""), "tessa": payload.get("tessa") if payload.get("tessa") in REACH else "none", "tessa_reads": int(payload.get("tessa_reads") or 6), "access_mode": payload.get("access_mode") or "present_focused", "priority": int(payload.get("priority") or 5)})
        _reload(user, face_id, p)
        if LOADED.get((user, face_id)) == _sid(_acct(face_id), p["id"]): imr.oob(_on(p), f"cv-stream-on-{face_id}")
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
    p, (kind, _, ref) = _proj(user, payload["pid"]), payload.get("what", "chat_new").partition(":")
    if kind == "chat_new": kind, ref = "chat", C._talk_new(user, "chat")["id"]
    show = {"chat": ref} if kind == "chat" else {"run": ref} if kind == "run" else {"face": ref.partition(":")[0], "view": ref.partition(":")[2]}
    at = [int(x) for x in str(payload.get("at", "")).split(".") if x.isdigit()]
    base, level = at if payload.get("under") else at[:-1], p.setdefault("tabs", [])
    for n in base: level = level[n].setdefault("tabs", [])
    level.append({"name": _label(user, show), "show": show})
    _save(user, p)
    _reload(user, face_id, p)
    return await _open(request, imr, face_id, p["id"], ".".join(map(str, [*base, len(level) - 1])))

async def _h_untab(request, payload, imr):
    user, face_id = C._user(request), payload["face"]
    p, at = _proj(user, payload["pid"]), [int(x) for x in str(payload.get("at", "")).split(".") if x.isdigit()]
    level = p.get("tabs") or []
    for n in at[:-1]: level = level[n].get("tabs") or []
    if at and at[-1] < len(level): level.pop(at[-1])
    _save(user, p)
    _reload(user, face_id, p)
    return await _open(request, imr, face_id, p["id"], ".".join(map(str, at[:-1])))
