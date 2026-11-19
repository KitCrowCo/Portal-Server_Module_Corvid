"""spread_view.py - work spread over machines (D-12 in claude/data/decisions.md, I-78 in claude/data/issues.md): the pools a machine serves (one name, "pool~<name>", answered by several machines, with a work class), and how much of each machine background work may use.
A pool is kept on the machine that serves its name (its node setting pools.<name>, Magpie core/pools.py), so the program there (a knowledge server) is never told which machine does the work. Members on other machines are reached through model sources this panel makes on the serving machine, the same way a pick from elsewhere does (assets.py _from_elsewhere).
Picked, never typed: the members are ticked from what every machine offers. The same values stay settable one by one in Settings, Machines, a machine's settings (pools, scheduler.background_share).
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""
import re

C = None
CLASSES = [("background", "background - runs while nothing else waits, within the share below (knowledge ingestion, sweeps)"), ("normal", "normal"), ("interactive", "interactive - goes first")]

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_spread_save": [_h_save], "corvid_spread_share": [_h_share], "corvid_spread_del": [_h_del]})

def _nodes(offers: list) -> list: return [o for o in offers if not o["p"].get("speaks") and not o["error"]]
def _src(q: dict) -> str: return re.sub(r"[^A-Za-z0-9_-]", "_", q["id"])[:40]
def _member_id(pid: str, model: str) -> str: return re.sub(r"[^A-Za-z0-9]", "_", f"{pid}__{model}")

def _member_row(c: dict) -> str: return f"""<div class="row cv-dim"><span class="mono grow">{C._esc(c["model"])}</span><span>{c["here"]} of {c["slots"]} slots now{"" if c["enabled"] else " (off)"}</span></div>"""

def _pool_row(face_id: str, p: dict, n: str, v: dict) -> str:
    ask = f"""Remove pool~{n} from {p.get("name") or p["id"]}? Work naming it then fails until a pool of that name is made again."""
    return f"""<div class="list-row"><div class="row"><b class="mono">pool~{C._esc(n)}</b><span class="chip">{C._esc(v["class"])}</span><span class="cv-dim grow">the program there is told {v["advertised"]} at once</span>{C._btn("Remove", "spread_del", "ui-btn cv-small cv-danger", face=face_id, pid=p["id"], name=n, confirm=ask)}</div>{"".join(_member_row(c) for c in v["candidates"])}</div>"""

# --- One machine as it stands (drawn on its own, GET /spread_row: the page never waits on a machine) ---

async def row(face_id: str, pid: str) -> str:
    p = C.AV.lib.get("provider", pid)
    name = C._esc(p.get("name") or p["id"])
    try: st, knobs = await C.PROV.machine(p, "GET", "/control/status", timeout=6.0), (await C.PROV.machine(p, "GET", "/knobs", timeout=6.0))["knobs"]
    except C.PROV.ProviderError as e: return f"""<div class="cv-form"><b>{name}</b>{C._note(C.older(e, "say how its work is spread"), True)}</div>"""
    if "pools" not in st: return f"""<div class="cv-form"><b>{name}</b>{C._dim("Its Magpie is older than pools: update it (Settings, Machines, Update).")}</div>"""
    share = next((k["current"] for k in knobs if k["key"] == "scheduler.background_share"), 1.0)
    form = f"""<form id="cv-share-{pid}" class="row" onsubmit="return false"><span class="cv-dim">Background work may use</span><input name="share" type="number" min="0" max="1" step="0.05" value="{share}" class="module-select" style="width:6em"><span class="cv-dim">of each program's slots (1 all idle capacity, 0 paused)</span>{C._btn("Set", "spread_share", "ui-btn cv-small", face=face_id, pid=pid, include=f"#cv-share-{pid}")}</form>"""
    pools = "".join(_pool_row(face_id, p, n, v) for n, v in st["pools"].items())
    return f"""<div class="cv-form"><b>{name}</b>{form}{pools or C._dim("No pools served here.")}</div>"""

# --- Panel ---

async def p_spread(c) -> str:
    nodes = _nodes(await C._offers())
    if not nodes: return C._dim("No Magpie machine answers yet (Settings, Machines).")
    rows = "".join(f"""<div hx-get="{C._P}/spread_row?face={C.quote(c.face["id"])}&amp;pid={C.quote(o["p"]["id"])}" hx-trigger="load" hx-swap="outerHTML">{C._dim(C._esc(o["p"].get("name") or o["p"]["id"]) + ": asking ...")}</div>""" for o in nodes)
    members = "".join(f"""<div class="row"><label class="row grow"><input type="checkbox" name="m_{_member_id(o["p"]["id"], a["name"])}" value="1"> <span class="mono">{C._esc(a["name"])}</span> <span class="cv-dim">on {C._esc(o["p"].get("name") or o["p"]["id"])} ({C._esc(", ".join(x for x in a.get("capabilities", []) if x in ("chat", "embed")))})</span></label><input name="s_{_member_id(o["p"]["id"], a["name"])}" type="number" min="1" value="1" class="module-select" style="width:4.5em" title="requests it takes at once (its program's parallel slots)"></div>""" for o in nodes for a in o["assets"] if {"chat", "embed"} & set(a.get("capabilities", [])) and "/" not in a["name"] and not a["name"].startswith("pool~"))
    host = "".join(f"""<option value="{C._esc(o["p"]["id"])}">{C._esc(o["p"].get("name") or o["p"]["id"])}</option>""" for o in nodes)
    klass = "".join(f"""<option value="{v}">{C._esc(l)}</option>""" for v, l in CLASSES)
    about = C._dim("A pool is a name, pool~<name>, that several machines answer. Pick it like any model (a knowledge group's chat model, a role's binding) on the machine that serves it. Each request goes to the member with the fewest requests per slot; background work waits while anything else wants the same program, and uses at most the share set per machine. A knowledge server whose chat model is a pool is told the pool's whole capacity, so it always has work waiting and the machines decide how fast it drains. An embedding pool must hold the same model file everywhere: vectors from different files do not mix.")
    form = f"""<form id="cv-spread-f" class="cv-form" onsubmit="return false"><b>Make or change a pool</b>
               <div class="row"><span class="cv-dim">Served by</span><select name="host" class="module-select">{host}</select><span class="cv-dim">named pool~</span><input name="name" class="module-select" placeholder="ingest" pattern="[A-Za-z0-9_-]+" required><select name="klass" class="module-select">{klass}</select></div>
               <div class="cv-dim">Members (ticked), each with the requests it takes at once:</div>{members or C._dim("No machine offers a chat or embedding model yet.")}
               <div class="row"><span class="grow"></span>{C._btn("Save the pool", "spread_save", face=c.face["id"], include="#cv-spread-f")}</div></form>"""
    return f"""{about}{rows}{form}"""

# --- Intents ---

async def _h_save(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin spreads work over machines.", True), "cv-msg")
    name, host = (payload.get("name") or "").strip(), C.AV.lib.get("provider", payload["host"])
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name): return imr.oob(C._note("A pool's name: letters, digits, _ and - (it is used as pool~<name>).", True), "cv-msg")
    nodes = _nodes(await C._offers())
    picked = [(o, a, max(1, int(float(payload.get(f"""s_{_member_id(o["p"]["id"], a["name"])}""") or 1)))) for o in nodes for a in o["assets"] if payload.get(f"""m_{_member_id(o["p"]["id"], a["name"])}""")]
    if not picked: return imr.oob(C._note("Tick at least one member.", True), "cv-msg")
    if all("embed" in a.get("capabilities", []) and "chat" not in a.get("capabilities", []) for _, a, _ in picked) and len({a["name"].rsplit("/", 1)[-1] for _, a, _ in picked}) > 1: return imr.oob(C._note("An embedding pool needs the same model file on every member (vectors from different files do not mix): tick copies of one model only.", True), "cv-msg")
    try:
        cands = []
        for o, a, slots in picked:
            if o["p"]["id"] != host["id"]: await C.PROV.manage(host, "PUT", "source", _src(o["p"]), {"url": o["p"]["url"], "key": o["p"].get("key", ""), "enabled": True})
            cands.append({"source": "" if o["p"]["id"] == host["id"] else _src(o["p"]), "model": a["name"], "slots": slots})
        await C.PROV.machine(host, "PATCH", "/settings", {"path": f"pools.{name}", "value": {"class": payload.get("klass") or "background", "candidates": cands}, "source": f"{C._user(request)} from the portal"}, timeout=30.0)
    except C.PROV.ProviderError as e: return imr.oob(C._note(f"Not saved: {e}", True), "cv-msg")
    C._recheck(host["id"])
    return await C._refresh(request, imr, payload["face"], C._note(f"""pool~{name} is served by {host.get("name") or host["id"]} over {len(cands)} member(s). Pick it there like a model."""))

async def _h_share(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes a machine's settings.", True), "cv-msg")
    p = C.AV.lib.get("provider", payload["pid"])
    try: await C.PROV.machine(p, "PATCH", "/settings", {"path": "scheduler.background_share", "value": min(1.0, max(0.0, float(payload.get("share") or 0))), "source": f"{C._user(request)} from the portal"}, timeout=30.0)
    except (C.PROV.ProviderError, ValueError) as e: return imr.oob(C._note(f"Not set: {e}", True), "cv-msg")
    return await C._refresh(request, imr, payload["face"], C._note(f"""{p.get("name") or p["id"]}: background work may use {payload.get("share")} of each program's slots."""))

async def _h_del(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes a machine's settings.", True), "cv-msg")
    p = C.AV.lib.get("provider", payload["pid"])
    try: await C.PROV.machine(p, "PATCH", "/settings", {"path": f"""pools.{payload["name"]}""", "value": None, "source": f"{C._user(request)} from the portal"}, timeout=30.0)
    except C.PROV.ProviderError as e: return imr.oob(C._note(f"Not removed: {e}", True), "cv-msg")
    return await C._refresh(request, imr, payload["face"], C._note(f"""pool~{payload["name"]} removed from {p.get("name") or p["id"]}; the machine keeps the version before the change."""))
