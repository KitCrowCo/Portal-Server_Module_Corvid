"""machines.py - Corvid's Machines panel, beside corvid.py: each provider's own programs as it lists them (what is active, installed, could be installed, and doing it), the programs it has running (stop, kill, start again, log), the node's restart, and where it keeps things (a folder browser over the machine's own folders).
Everything shown is the machine's own answer; nothing here names a program.
C is a live view of corvid.py's globals, set when Corvid starts."""
import json, asyncio
from urllib.parse import quote

C = None

# --- Panel: machines (each provider's own programs, as it lists them: what is active, installed, could be installed, and doing it) ---

INSTALLS = {}   # (provider id, module) -> {"lines", "done", "ok"}: an install going on, followed by the page while it lasts; the node's own log keeps it all

def install_view(pid: str, name: str) -> str:
    rec = INSTALLS[(pid, name)]
    poll = "" if rec["done"] else f"""hx-get="{C._P}/install?pid={C._esc(pid)}&amp;name={C._esc(name)}" hx-trigger="every 2s" hx-swap="outerHTML" """
    head = C._note("Installed and active." if rec["ok"] else "Did not finish; the last lines say why.", not rec["ok"]) if rec["done"] else C._dim("Installing - this goes on at the node if this page is closed.")
    return f"""<div {poll}>{head}<div class="quote-block mono cv-log">{C._esc(chr(10).join(rec["lines"][-14:]))}</div></div>"""

async def p_machines(c) -> str:
    out = ""
    for o in await C._offers():
        p, pname = o["p"], o["p"].get("name") or o["p"]["id"]
        if p.get("speaks"):
            out += C._dim(f"""{C._esc(pname)} speaks {C._esc(p["speaks"])}: its programs are managed where it runs.""")
            continue
        try: d, said = await C.PROV.machine(p, "GET", "/modules", timeout=8.0), ""
        except C.PROV.ProviderError as e: d, said = {"modules": []}, C._note(C.older(e, "list its programs"), True)   # the rest of what the machine answers (running programs, where it keeps things) is still shown
        def row(m):
            st, pid, name = m["state"], p["id"], m["name"]
            acts = (C._btn("Deactivate", "machine_act", face=c.face["id"], pid=pid, name=name, verb="deactivate", confirm="Stop offering what it does, now? Its files stay.") if st == "active"
                    else C._btn("Activate", "machine_act", face=c.face["id"], pid=pid, name=name, verb="activate") if st == "installed" else "")
            acts += C._btn("Install" if st not in ("active", "installed") else "Install again", "machine_form", pid=pid, name=name) if m.get("plan") else ""
            acts += C._btn("Remove", "machine_act", "ui-btn cv-danger", face=c.face["id"], pid=pid, name=name, verb="remove", confirm="Remove its installed program and environment from that machine? Models and results stay.") if m.get("installed") and st != "active" else ""
            live = install_view(pid, name) if (pid, name) in INSTALLS else ""
            err = C._note(m["error"], True) if m.get("error") else ""
            return f"""<div class="list-row"><div class="row"><b>{C._esc(m.get("label") or name)}</b><span class="chip {"cv-ok" if st == "active" else "cv-mid" if st == "installed" else ""}">{C._esc(st)}</span><span class="cv-dim grow">{C._esc(", ".join(m.get("provides") or []))}</span>{acts}</div>{err}<div id="cv-mod-{C._esc(pid)}-{C._esc(name)}">{live}</div></div>"""
        order = {"active": 0, "installed": 1}
        rows = "".join(row(m) for m in sorted(d["modules"], key=lambda m: (order.get(m["state"], 2), m["name"])))
        on = sum(m["state"] == "active" for m in d["modules"])
        out += f"""<details class="cv-machine"><summary><b>{C._esc(pname)}</b> <span class="cv-dim">{C._esc(p["url"])} | {on} active, {sum(m["state"] == "installed" for m in d["modules"])} installed, {len(d["modules"])} known</span></summary>{said}{rows}{await _services(c.face["id"], p)}{await _locations(c.face["id"], p)}</details>"""
    return f"""{C._dim("Each machine's programs, as it lists them. Installed means present; active means offered. Installing shows the program's options and what it needs from the system before anything is done; it is done by the machine itself, which downloads what the program names.")}{out or C._dim("no provider yet")}"""

async def _services(face_id: str, p: dict) -> str:
    """The programs the machine has running or has run (its services), each stopped, killed or started again from here, with its log; and the node itself restarted."""
    try: svcs = (await C.PROV.machine(p, "GET", "/services", timeout=8.0))["services"]
    except C.PROV.ProviderError as e: return C._dim(f"its running programs: {C._esc(e)}")
    def row(sv):
        kw = {"face": face_id, "pid": p["id"], "asset": sv["name"], "svc": sv["name"]}
        up = sv["status"] not in ("stopped",) and not sv["status"].startswith("exited")
        said = " | ".join(x for x in (f"""{sv["rss_gb"]} GB""" if sv.get("rss_gb") else "", f"""{sv["active"]} working""" if sv.get("active") else "", f"""idle {sv["idle_s"]} s""" if up and sv.get("idle_s") is not None else "", C._esc(sv.get("detail", ""))[:120]) if x)
        acts = (C._btn("Stop", "program", verb="stop", title="Finishes what it is doing, then stops", **kw) + C._btn("Kill", "program", "ui-btn cv-danger", verb="kill", confirm=f"""Kill {sv["name"]} at once? Work under way is lost.""", **kw) if up else "") + C._btn("Restart" if up else "Start", "program", verb="restart" if up else "start", **kw) + C._btn("Log", "svc_log", pid=p["id"], svc=sv["name"])
        return f"""<div class="list-row"><div class="row"><span class="mono cv-key">{C._esc(sv["name"])}</span><span class="chip {"cv-ok" if sv["status"] == "up" else "cv-bad" if "fail" in sv["status"] or "exit" in sv["status"] else ""}">{C._esc(sv["status"])}</span><span class="cv-dim grow">{said}</span>{acts}</div><div id="cv-log-{C._esc(p["id"])}-{C._elid(sv["name"])}"></div></div>"""
    restart = C._btn("Restart the node", "program", "ui-btn cv-danger", face=face_id, pid=p["id"], asset="the node", node="1", confirm="Restart this machine's node? Work under way ends; what supervises it starts it again with its current settings and programs.")
    return f"""<div class="cv-role"><div class="row"><b class="grow">Running programs</b>{restart}</div>{"".join(row(sv) for sv in svcs) or C._dim("none has run since the node started")}</div>"""

async def _h_svc_log(request, payload, imr):
    el = f"""cv-log-{payload["pid"]}-{C._elid(payload["svc"])}"""
    if payload.get("close"): return imr.oob("", el)
    try: tail = (await C.PROV.machine(C.AV.lib.get("provider", payload["pid"]), "GET", f"""/services/{quote(payload["svc"])}/log?n=60""", timeout=8.0))["tail"]
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), el)
    return imr.oob(f"""<div class="quote-block mono cv-log">{C._esc(chr(10).join(tail)) or "(empty)"}</div>{C._btn("Close", "svc_log", pid=payload["pid"], svc=payload["svc"], close="1")}""", el)

async def _locations(face_id: str, p: dict) -> str:
    """Where the machine keeps each kind of thing (models, results, logs...), as it lists them, each changeable from here."""
    try: locs = (await C.PROV.machine(p, "GET", "/locations", timeout=8.0))["locations"]
    except C.PROV.ProviderError as e: return C._dim(f"where it keeps things: {C._esc(C.older(e, 'list where it keeps things'))}")
    def row(l):
        free = f"""{l["disk"]["free_gb"]} of {l["disk"]["total_gb"]} GB free""" if l.get("disk") else ""
        return f"""<div class="list-row"><div class="row"><b class="cv-key">{C._esc(l["name"])}</b><span class="mono grow">{C._esc(l["path"])}</span><span class="cv-dim">{C._esc(l.get("kind", ""))} | {free}{"" if l.get("exists") else " | missing"}</span>{C._btn("Change", "loc_form", face=face_id, pid=p["id"], name=l["name"], at=l["path"])}</div><div id="cv-loc-{C._esc(p["id"])}-{C._esc(l["name"])}"></div></div>"""
    return f"""<div class="cv-role"><b>Where it keeps things</b>{C._dim("A program sees a changed place at its next start. Moving takes what is there along, and waits for no work to be running.")}{"".join(row(l) for l in locs)}</div>"""

async def _h_loc_form(request, payload, imr):
    """A folder browser over the machine's own folders: each folder opens, "Use this folder" takes the one shown. Typing a path is possible, never needed."""
    p, name, el = C.AV.lib.get("provider", payload["pid"]), payload["name"], f"""cv-loc-{payload["pid"]}-{payload["name"]}"""
    if payload.get("close"): return imr.oob("", el)
    try: b = await C.PROV.machine(p, "GET", "/browse?path=" + quote(payload.get("at") or ""), timeout=8.0)
    except C.PROV.ProviderError as e: return imr.oob(C._note(C.older(e, "browse its folders"), True) + _typed(payload, p, name), el)
    go = lambda label, at: f"""<span class="chip cv-link" {C._act("loc_form", face=payload["face"], pid=p["id"], name=name, at=at)}>{label}</span>"""
    dirs = "".join(go(f"&#x1F4C1; {C._esc(d)}", b["path"].rstrip("/") + "/" + d) for d in b["folders"]) or C._dim("no folders inside")
    up = go("&#x2B06; up", b["parent"]) if b["parent"] else ""
    fid = f"cv-locf-{p['id']}-{name}"
    asked = C._dim(f"""{C._esc(b["asked"])} does not exist yet: shown from the nearest folder above it. "Use this folder" with the path below makes it.""") if b.get("asked") else ""
    return imr.oob(f"""<form class="cv-form" id="{fid}" onsubmit="return false">{asked}<div class="row"><b class="mono grow">{C._esc(b["path"])}</b><span class="cv-dim">{b["disk"]["free_gb"]} GB free</span></div><div class="row" style="flex-wrap:wrap">{up}{dirs}</div><div class="row"><input name="path" class="module-select mono grow" value="{C._esc(b.get("asked") or b["path"])}" title="the folder shown; a path typed here is used instead"></div><label class="row"><input type="checkbox" name="move" value="1"> take what is there now along</label><div class="row"><span class="grow"></span>{C._btn("Use this folder", "loc_save", face=payload["face"], pid=p["id"], name=name, include="#" + fid, confirm="Change where this machine keeps " + name + "?")}{C._btn("Cancel", "loc_form", pid=p["id"], name=name, close="1")}</div></form>""", el)

def _typed(payload: dict, p: dict, name: str) -> str:
    """Where a machine cannot show its folders: the place typed instead, with the same choices as the browser."""
    fid = f"cv-locf-{p['id']}-{name}"
    return f"""<form class="cv-form" id="{fid}" onsubmit="return false"><div class="row"><input name="path" class="module-select mono grow" value="{C._esc(payload.get("at") or "")}" title="the folder on that machine"></div><label class="row"><input type="checkbox" name="move" value="1"> take what is there now along</label><div class="row"><span class="grow"></span>{C._btn("Use this folder", "loc_save", face=payload["face"], pid=p["id"], name=name, include="#" + fid, confirm="Change where this machine keeps it?")}{C._btn("Close", "loc_form", pid=p["id"], name=name, close="1")}</div></form>"""

async def _h_loc_save(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes where a machine keeps things.", True), "cv-msg")
    try: got = await C.PROV.machine(C.AV.lib.get("provider", payload["pid"]), "PUT", f"""/locations/{payload["name"]}""", {"path": payload["path"].strip(), "move": bool(payload.get("move"))}, timeout=3600.0)
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), "cv-msg")
    return await C._refresh(request, imr, payload["face"], C._note(f"""{payload["name"]} is now kept in {got["path"]}""" + (f""" ({got["moved"]} moved along)""" if "moved" in got else "") + ". Programs that use it see it at their next start."))

async def _h_machine_form(request, payload, imr):
    p, name = C.AV.lib.get("provider", payload["pid"]), payload["name"]
    m, el = await C.PROV.machine(p, "GET", f"/modules/{name}"), f"""cv-mod-{payload["pid"]}-{name}"""
    if payload.get("close"): return imr.oob("", el)
    plan = m["plan"]
    d = next((x for x in plan["drivers"] if x["driver"] == (payload.get("driver") or plan["driver"])), None)
    if not d: return imr.oob(C._note("No way to install it fits this machine: " + "; ".join(b["block"] for x in plan["drivers"] for b in x.get("blocks", [])), True), el)
    pick = C.BI.SettingField("driver", "How", "select", options=[(x["driver"], x["driver"] + (" - blocked here" if x.get("blocks") else "" if x.get("ok") else " - needs system packages")) for x in plan["drivers"]], hx_intent="corvid_machine_form", hx_target="none")
    opts = [C.BI.SettingField("opt_" + k, k, "select" if o.get("choices") else "text", options=[(str(ch), str(ch)) for ch in o.get("choices") or []] or None, hint=o.get("hint", "") + (" (has to be decided)" if k in d.get("decide", []) else "")) for k, o in d.get("options", {}).items()]
    ns = d.get("needs_system")
    sysnote = C._note(f"""Needs {", ".join(ns["missing"])}: {ns["manager"] or "no package manager"} would install {" ".join(ns["packages"]) or "nothing known"}. """ + ("The machine's owner allows system packages." if ns["allowed"] else "Not allowed on that machine: install them there by hand, or allow system packages in its node.json."), not ns["allowed"]) if ns and ns.get("missing") else ""
    blocks = C._note("Blocked here: " + "; ".join(b["block"] for b in d["blocks"]), True) if d.get("blocks") else ""
    values = {"driver": d["driver"], **{"opt_" + k: o.get("default", "") for k, o in d.get("options", {}).items()}}
    return imr.oob(f"""<form class="cv-form" id="cv-mf-{C._esc(name)}" onsubmit="return false"><input type="hidden" name="pid" value="{C._esc(p["id"])}"><input type="hidden" name="name" value="{C._esc(name)}">{C._group([pick, *opts]).render(values)}{sysnote}{blocks}<div class="row"><span class="grow"></span>{C._btn("Install", "machine_install", pid=p["id"], name=name, include="#cv-mf-" + name)}{C._btn("Cancel", "machine_form", pid=p["id"], name=name, close="1")}</div></form>""", el)

async def _install_task(p: dict, name: str, body: dict):
    rec = INSTALLS[(p["id"], name)]
    try:
        async for ln in C.PROV.machine_lines(p, f"/modules/{name}/install", body):
            rec["lines"].append(ln.get("line") or ln.get("status") or ln.get("error") or json.dumps(ln))
            rec["ok"] = rec["ok"] or ln.get("status") == "active"
    except C.PROV.ProviderError as e: rec["lines"].append(str(e))
    rec["done"] = True
    C._OFFERS["t"] = 0

async def _h_machine_install(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin installs on a machine.", True), "cv-msg")
    p, name = C.AV.lib.get("provider", payload["pid"]), payload["name"]
    if not ((p["id"], name) in INSTALLS and not INSTALLS[(p["id"], name)]["done"]):
        INSTALLS[(p["id"], name)] = {"lines": [], "done": False, "ok": False}
        asyncio.create_task(_install_task(p, name, {"driver": payload.get("driver", ""), "options": {k[4:]: v for k, v in payload.items() if k.startswith("opt_") and v != ""}}))
    return imr.oob(install_view(p["id"], name), f"cv-mod-{p['id']}-{name}")

async def _h_machine_act(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes what a machine runs.", True), "cv-msg")
    p, name, verb = C.AV.lib.get("provider", payload["pid"]), payload["name"], payload["verb"]
    try: await (C.PROV.machine(p, "DELETE", f"/modules/{name}?confirm=1") if verb == "remove" else C.PROV.machine(p, "POST", f"/modules/{name}/{verb}"))
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), "cv-msg")
    C._OFFERS["t"] = 0
    return await C._refresh(request, imr, payload["face"], C._note(f"{name}: {verb} done."))

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_{k}": [fn] for k, fn in {"machine_form": _h_machine_form, "machine_install": _h_machine_install, "machine_act": _h_machine_act, "svc_log": _h_svc_log, "loc_form": _h_loc_form, "loc_save": _h_loc_save}.items()})   # corvid.py routes /install (an install's progress, polled) to install_view above
