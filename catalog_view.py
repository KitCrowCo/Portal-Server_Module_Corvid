"""catalog_view.py - the model catalog (D-13 in claude/data/decisions.md, I-79 in claude/data/issues.md): search a hub for GGUF models, see each file's size and how it would fit and run on every machine, a general capability score where public benchmark results know the model, and download a file onto a machine.
Outside contact happens only through a machine whose web module is active (web_fetch: the node reads, D-02), only when an admin asks, and every text read is kept as a dated snapshot (Aviary catalog.py), so the benchmark scale works offline from the last reading.
Fit and speed are estimates (catalog.fit over the machine's measured memory and rate); the machine's own plan is exact once the file is there. Downloads are made through the machine's downloads module, the same as Settings > Machines.
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""
import json, time, asyncio
from pathlib import PurePosixPath

C = None
STATE: dict = {}      # user -> {"q", "busy", "note", "error", "rows": [model facts], "t"}
SCALE: dict = {}      # {"scale": {model: score}, "rows": n, "t": when read, "file": snapshot} - filled from the last snapshot on first use
_TASKS: set = set()   # the event loop holds tasks weakly

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_cat_search": [_h_search], "corvid_cat_scale": [_h_scale], "corvid_cat_get": [_h_get]})

def _spawn(coro):
    t = asyncio.create_task(coro)
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)

# --- Reading the outside (through a machine) ---

async def _reader():
    """The first machine that reads pages for the portal (its web module active)."""
    return next((o["p"] for o in await C._offers() if any("web_fetch" in a.get("capabilities", []) for a in o["assets"])), None)

async def _read(p: dict, url: str) -> str:
    d = (await C.PROV.run(p, "web_fetch", {"model": "web", "url": url}))["result"] or {}
    if d.get("status") != 200: raise C.PROV.ProviderError(f"""{url} answered {d.get("status")}: {(d.get("text") or d.get("note") or "")[:300]}""")
    return d["text"]

async def _search(user: str, q: str, limit: int):
    s, K = STATE[user], C.AV.catalog
    try:
        p = await _reader()
        if not p: raise C.PROV.ProviderError("no machine reads pages for the portal: activate the web module on one (Settings, Machines), then search again")
        found = K.parse_search(await _read(p, K.search_url(q, limit)))
        K.keep("hf", f"search-{q}", json.dumps(found))
        for i, m in enumerate(found):
            s["note"] = f"""reading {i + 1} of {len(found)}: {m["id"]}"""
            text = await _read(p, K.detail_url(m["id"]))
            K.keep("hf", m["id"].replace("/", "__"), text)
            s["rows"].append({**K.parse_detail(text), "likes": m["likes"]})
        s["note"] = f"""{len(found)} models read through {p.get("name") or p["id"]} at {time.strftime("%H:%M")}"""
    except (C.PROV.ProviderError, ValueError, KeyError) as e: s["error"] = str(e)
    s["busy"] = False

async def _scale_read(user: str):
    s, K = STATE[user], C.AV.catalog
    try:
        p = await _reader()
        if not p: raise C.PROV.ProviderError("no machine reads pages for the portal: activate the web module on one (Settings, Machines)")
        s["note"] = "reading Epoch AI's benchmark results ..."
        text = await _read(p, "https://epoch.ai/data/eci_benchmarks.csv")
        f = K.keep("eci", "eci_benchmarks.csv", text)
        s["note"] = "fitting the scale ..."
        rows = K.bench_rows(text)
        SCALE.update(scale=await asyncio.to_thread(K.fit_scale, rows), rows=len(rows), t=time.time(), file=f.name)
        s["note"] = f"""scale fitted from {len(rows)} results"""
    except (C.PROV.ProviderError, ValueError) as e: s["error"] = str(e)
    s["busy"] = False

def _scale() -> dict:
    """The fitted scale, fitted again from the last snapshot after a restart (no outside contact)."""
    if not SCALE:
        text, f = C.AV.catalog.latest("eci")
        rows = C.AV.catalog.bench_rows(text) if text else []
        SCALE.update(scale=C.AV.catalog.fit_scale(rows) if rows else {}, rows=len(rows), t=f.stat().st_mtime if f else 0, file=f.name if f else "")
    return SCALE

# --- Intents ---

async def _h_search(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin reads the outside from here.", True), "cv-msg")
    user, q = C._user(request), (payload.get("q") or "").strip()
    if not q: return imr.oob(C._note("Write what to search for (a model name, e.g. qwen3.5 4b).", True), "cv-msg")
    if (STATE.get(user) or {}).get("busy"): return imr.oob(C._note("A reading is under way; it shows below as it goes.", True), "cv-msg")
    STATE[user] = {"q": q, "max_gb": payload.get("max_gb", ""), "busy": True, "note": "searching ...", "error": "", "rows": [], "t": time.time()}
    _spawn(_search(user, q, int(payload.get("limit") or 12)))
    return imr.oob(body(user, payload["face"]), "cv-cat", swap="outerHTML")

async def _h_scale(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin reads the outside from here.", True), "cv-msg")
    user = C._user(request)
    s = STATE.setdefault(user, {"q": "", "max_gb": "", "busy": False, "note": "", "error": "", "rows": [], "t": time.time()})
    if s["busy"]: return imr.oob(C._note("A reading is under way; it shows below as it goes.", True), "cv-msg")
    s.update(busy=True, error="", note="starting ...")
    _spawn(_scale_read(user))
    return imr.oob(body(user, payload["face"]), "cv-cat", swap="outerHTML")

async def _h_get(request, payload, imr):
    """Downloads one file (every part of a split one) onto the chosen machine, into its language-model place, folder gguf_local; a name that exists there is refused by the machine."""
    if not C._admin(request): return imr.oob(C._note("Only a portal admin downloads onto machines.", True), "cv-msg")
    rows = (STATE.get(C._user(request)) or {}).get("rows", [])
    m = next((r for r in rows if r["id"] == payload["mid"]), None)
    f = next((x for x in (m or {}).get("files", []) if x["name"] == payload["file"]), None)
    if not (m and f and payload.get("pid")): return imr.oob(C._note("Choose a machine for it (and search again if the list changed).", True), "cv-msg")
    p, K = C.AV.lib.get("provider", payload["pid"]), C.AV.catalog
    try:
        for path in f["paths"]: await C.PROV.manage(p, "PUT", "download", PurePosixPath(path).name, {"url": K.file_url(m["id"], path), "location": "text_models", "folder": "gguf_local"})
    except C.PROV.ProviderError as e: return imr.oob(C._note(f"""{e}{" - this repository asks for an access token: download it from Settings, Machines, where a token can be given" if m.get("gated") else ""}""", True), "cv-msg")
    return imr.oob(C._note(f"""Downloading {f["name"]} ({f["parts"]} part{"s" if f["parts"] > 1 else ""}, {f["bytes"] / 1e9:.1f} GB) onto {p.get("name") or p["id"]}: progress under Settings, Machines (downloads)."""), "cv-msg")

# --- Drawing ---

def _machines() -> list:
    """[(group, its provider, total memory GB, effective rate bytes/s)] for every machine in the resource store that has a Magpie provider (downloads go to nodes)."""
    R, figs = C.AV.resources, C.AV.resources.figures(prefix=True)
    return [(g, C.AV.lib.get("provider", g["provider"]), figs.get(f"""{g["id"]}/ram""", {}).get("total_gb", {}).get("best") or 0, R.rate(g["id"]).get("bytes_s") or 0) for g in R.groups() if g.get("provider") and C.AV.lib.has("provider", g["provider"]) and not C.AV.lib.get("provider", g["provider"]).get("speaks")]

def _fit_cell(f: dict, ram: float, rate: float) -> str:
    x = C.AV.catalog.fit(f["bytes"], ram, rate)
    if not ram: return """<td class="cv-dim" title="this machine's memory is not known yet: Asio, Resources">?</td>"""
    return f"""<td class="{"cv-ok" if x["fits"] else "cv-bad"}" title="needs about {x["need_gb"]} GB with a working context, of {ram:.0f} GB (4 GB kept for the system)">{f"~{x['tps']} t/s" if x["fits"] and x["tps"] else "fits" if x["fits"] else "too big"}</td>"""

def _model(m: dict, face_id: str, machines: list, max_gb: float) -> str:
    K, sc = C.AV.catalog, _scale()
    score, as_named = K.scale_of([m.get("base"), m["id"]], sc.get("scale") or {})
    files = [f for f in m["files"] if not max_gb or f["bytes"] <= max_gb * 1e9]
    opts = "".join(f"""<option value="{C._esc(p["id"])}">{C._esc(g["name"])}</option>""" for g, p, _, _ in machines)
    def row(f):
        fid = f"""cv-catf-{abs(hash(m["id"] + f["name"]))}"""
        get = f"""<form id="{fid}" class="row" onsubmit="return false"><select name="pid" class="module-select"><option value="">machine ...</option>{opts}</select>{C._btn("Get", "cat_get", "ui-btn cv-small", face=face_id, mid=m["id"], file=f["name"], include="#" + fid)}</form>"""
        return f"""<tr><td class="mono" title="{C._esc(f["name"])}">{C._esc(f["quant"])}{" (vision)" if f["projector"] else ""}</td><td>{f["bytes"] / 1e9:.1f}</td><td>{K.bits_per_weight(f, m["params"]) if not f["projector"] else ""}</td>{"".join(_fit_cell(f, ram, rate) for _, _, ram, rate in machines)}<td>{get}</td></tr>"""
    head = "".join(f"""<th>{C._esc(g["name"])}</th>""" for g, *_ in machines)
    empty = f"""<tr><td colspan="{len(machines) + 4}" class="cv-dim">no file under {max_gb} GB</td></tr>"""
    scored = f"""general {score:+.2f} <span class="cv-dim">(as {C._esc(as_named)})</span>""" if score is not None else """<span class="cv-dim">not in the benchmark data</span>"""
    return f"""<details class="sec"><summary><b>{C._esc(m["id"])}</b> <span class="cv-dim">{C._esc(m["arch"])} | {m["params"] / 1e9:.1f} B | {C._esc(m["license"] or "licence ?")} | context {m["ctx"]} | {m["downloads"]} downloads{" | gated" if m["gated"] else ""}</span> | {scored}</summary>
               <div class="row cv-dim"><a href="{C._esc(K.page_url(m["id"]))}" target="_blank" rel="noopener noreferrer">its page</a><span>base model: {C._esc(m.get("base") or "?")}</span></div>
               <div class="scroll-pane"><table class="cv-tbl"><tr><th>quant</th><th>GB</th><th>bits/weight</th>{head}<th>download</th></tr>{"".join(row(f) for f in files) or empty}</table></div></details>"""

def body(user: str, face_id: str) -> str:
    s, sc = STATE.get(user) or {}, _scale()
    poll = f"""hx-get="{C._P}/catalog?face={C.quote(face_id)}" hx-trigger="every 2s" hx-swap="outerHTML" """ if s.get("busy") else ""
    try: max_gb = float(s.get("max_gb") or 0)
    except ValueError: max_gb = 0.0
    machines = _machines()
    form = f"""<form id="cv-cat-f" class="row" onsubmit="return false"><input name="q" class="module-select grow" value="{C._esc(s.get("q", ""))}" placeholder="search a hub, e.g. qwen3.5 4b"><input name="limit" type="number" min="1" class="module-select" style="width:5em" value="12" title="how many models to read"><input name="max_gb" type="number" min="0" step="0.5" class="module-select" style="width:6em" value="{C._esc(s.get("max_gb", ""))}" placeholder="max GB" title="hide files larger than this">{C._btn("Search", "cat_search", face=face_id, include="#cv-cat-f")}</form>"""
    scale = f"""General score: {len(sc["scale"])} models, fitted here from {sc["rows"]} benchmark results (Epoch AI, CC-BY; read {time.strftime("%Y-%m-%d", time.localtime(sc["t"]))}). Shown as standard deviations from the mean model: comparable among themselves, not Epoch's published values.""" if sc.get("scale") else "No general score yet: read Epoch AI's public benchmark results (CC-BY) once; the scale is then fitted here and kept."
    status = (C._note(s["error"], True) if s.get("error") else "") + (C._dim(C._esc(s["note"])) if s.get("note") else "")
    rows = "".join(_model(m, face_id, machines, max_gb) for m in s.get("rows", []))
    about = C._dim("Pages are read by a machine with its web module active, only when you ask; what was read is kept (Aviary data, catalog/). Fit and speed are estimates from each machine's measured memory and rate (Asio, Resources): a mixture-of-experts file reads less per token than its size, so its speed shows low. A machine with no known memory shows ?.")
    return f"""<div id="cv-cat" {poll}>{form}<div class="row cv-dim"><span class="grow">{scale}</span>{C._btn("Read the benchmark results" if not sc.get("scale") else "Read them again", "cat_scale", "ui-btn cv-small", face=face_id)}</div>{status}{rows}{about if not rows else ""}</div>"""

async def p_catalog(c) -> str: return body(C._user(c.request), c.face["id"])
