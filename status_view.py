"""status_view.py - program status panels, conversation Prepare/Let go, and Tessa's dedicated 3-state lifecycle & stop controls (p_tessa_controls: Prepare / Let go / Offload + Finalize Core KV + per-stream Stop + Stop all Tessa).
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""
import json, time, asyncio

C = None

def init(c):
    global C
    C = c
    C.IM.scripts.update({
        "corvid_status_act": [_h_act],
        "corvid_status_warm": [_h_warm],
        "corvid_talk_warm": [_h_prepare],
        "corvid_talk_let_go": [_h_let_go],
        "corvid_talk_offload": [_h_offload],
        "corvid_tessa_finalize": [_h_finalize],
        "corvid_tessa_stop_all": [_h_stop_all],
        "corvid_tessa_purge_days": [_h_purge_days],
        "corvid_tessa_clear_today": [_h_clear_today],
    })

def _again(c, seconds: int) -> str:
    vid, rest = c.key.split(":", 1)
    region, n = rest.split(".")
    return f"""hx-get="{C._P}/panel?face={C.quote(c.face["id"])}&amp;view={C.quote(vid)}&amp;region={region}&amp;n={n}&amp;host={C.quote(c.host)}&amp;bare=1" hx-trigger="every {seconds}s" hx-swap="outerHTML" """

def _warm_btn(c) -> str: return (C._btn("Warm", "status_warm", "ui-btn cv-small", face=c.face["id"], key=c.key, title="Loads now what a run from here would use") + f"""<span id="cv-warm-{C._elid(c.key)}" class="cv-dim"></span>""") if c.spec.get("warm") else ""
def _value(v) -> str: return C._esc(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else "-" if v in (None, "") else str(v))

async def p_status(c) -> str:
    s, pl = c.spec, C.AV.lib.get("pipeline", c.spec["pipeline"])
    got = await C.BESIDE["needs_view"].now(pl["id"], s["role"], pl["roles"][s["role"]], C._user(c.request), c.face.get("profiles", []))
    if got.get("pending"): return f"""<div {_again(c, 2)}>{C._dim("Being placed ...")}</div>"""
    if got.get("error"): return f"""<div {_again(c, 15)}>{C._note("Nothing can do it now: " + got["error"], True)}</div>"""
    p, asset = C.AV.lib.get("provider", got["provider"]), got["asset"]
    if not s.get("info"): return await _plain(c, p, asset)
    try: info = await C.PROV.machine(p, "GET", f"""/info/{s["info"]}""", timeout=6.0)
    except C.PROV.ProviderError as e: return f"""<div {_again(c, 15)}><b>{C._esc(p.get("name") or p["id"])}</b> <span class="chip cv-bad">{C._esc(str(e))}</span></div>"""
    prog = info.get("progress") or {}
    if s.get("progress") and not prog:
        try: prog = await C.PROV.machine(p, "GET", f"""/info/{s["progress"]}""", timeout=6.0)
        except C.PROV.ProviderError: prog = {}
    busy, up = bool(info.get("busy")) or prog.get("status") in ("running", "stopping"), info.get("status") != "stopped"
    state = ("busy", "cv-mid") if busy else ("loaded", "cv-ok") if info.get("loaded") else ("up, nothing loaded", "cv-dim") if up else ("stopped", "cv-dim")
    bar = f"""<div class="row"><progress max="{prog["total"]}" value="{prog.get("step", 0)}" style="flex:1"></progress><span class="cv-dim">{prog.get("step", 0)}/{prog["total"]} {C._esc(str(prog.get("status", "")))}</span></div>""" if prog.get("total") else ""
    err = f"""<div class="cv-bad" style="white-space:pre-wrap">{C._esc(str(info["last_error"]))}</div>""" if info.get("last_error") else ""
    shown = {k: v for k, v in info.items() if k not in ("log_tail", "progress", "last_error", "status", "busy", "loaded") and v not in (None, "", [], {})}
    facts = "".join(f"""<tr><td class="cv-dim">{C._esc(k.replace("_", " "))}</td><td class="mono">{_value(v)}</td></tr>""" for k, v in shown.items())
    btns = _warm_btn(c) + "".join(C._btn(a.get("label") or a["name"], "status_act", "ui-btn cv-small", face=c.face["id"], pid=p["id"], act=a["name"], param=a.get("model", ""), model=asset, title=a.get("about", "")) for a in s.get("actions") or [])
    log = f"""<details><summary class="cv-dim">its log</summary><pre class="mono" style="max-height:20em;overflow:auto">{C._esc(info["log_tail"][-6000:])}</pre></details>""" if info.get("log_tail") else ""
    return f"""<div {_again(c, 2 if busy else 15)}><div class="row"><b>{C._esc(p.get("name") or p["id"])}</b> <span class="chip {state[1]}">{state[0]}</span><span class="cv-dim grow mono">{C._esc(asset)}</span></div>{bar}{err}<table class="cv-tbl">{facts}</table><div class="row" style="flex-wrap:wrap">{btns}</div>{log}</div>"""

async def _plain(c, p: dict, asset: str) -> str:
    try: st = await C.PROV.machine(p, "GET", "/control/status", timeout=6.0)
    except C.PROV.ProviderError as e: return f"""<div {_again(c, 15)}><b>{C._esc(p.get("name") or p["id"])}</b> <span class="chip cv-bad">{C._esc(str(e))}</span></div>"""
    sv = next((x for x in st.get("services") or [] if x.get("pid") and (x.get("model") == asset or (c.spec.get("program") and x["name"].startswith(c.spec["program"])))), None)
    if not sv: return f"""<div {_again(c, 15)}><div class="row"><b>{C._esc(p.get("name") or p["id"])}</b> <span class="chip cv-dim">not running</span><span class="cv-dim grow mono">{C._esc(asset)}</span></div><div class="row">{_warm_btn(c)}</div></div>"""
    lease = sv.get("lease") or {}
    stop = C._btn("Stop", "status_act", "ui-btn cv-small", face=c.face["id"], pid=p["id"], act="", service=sv["name"])
    return f"""<div {_again(c, 15)}><div class="row"><b>{C._esc(p.get("name") or p["id"])}</b> <span class="chip cv-ok">up</span><span class="cv-dim grow mono">{C._esc(asset)}</span></div>{C._dim(f'{lease.get("ram_gb", sv.get("rss_gb") or 0):.1f} GB held; idle {sv.get("idle_s") or 0} s')}<div class="row">{_warm_btn(c)}{stop}</div></div>"""

async def _h_act(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin uses a program's controls.", True), "cv-msg")
    q = f"""?{C.quote(payload["param"])}={C.quote(payload["model"])}""" if payload.get("param") else ""
    path = f"""/services/{C.quote(payload["service"])}/stop""" if payload.get("service") else f"""/act/{payload["act"]}{q}"""
    try: got = await C.PROV.machine(C.AV.lib.get("provider", payload["pid"]), "POST", path, timeout=600.0)
    except C.PROV.ProviderError as e: got = {"status": "Error", "detail": str(e)}
    bad = str(got.get("status", "")).lower() == "error"
    C._changed(imr, "tessa:status", "machines")
    return imr.oob(C._note(C._esc(f"""{payload["act"] or "stop"}: {got.get("detail") or got.get("status") or "done"}"""), bad), "cv-msg")

# --- Dedicated Tessa Lifecycle & Stop Controls Panel (Milestone B & C) ---

async def p_tessa_controls(c) -> str:
    """Dedicated control group below Tessa's interaction stream: Priority/Lifecycle (Prepare | Let go | Offload), Core KV Finalize, and separate Stop controls (per-stream + Stop all Tessa)."""
    t = C._current(c.request, c.face, c.tab)
    cid, fid = t["id"], c.face["id"]
    lc = C.AV.executive.lifecycle() if hasattr(C.AV, "executive") else ("focused" if t.get("focus") else "background")
    lc_cls = {"focused": "cv-ok", "background": "cv-mid", "off": "cv-dim"}.get(lc, "")
    active_runs = [r for r in C.AV.director.runs.values() if r.meta.get("state") in C.LIVE and (r.meta.get("notify_cid") == cid or r.id == t.get("pending") or r.plan.get("id") in ("executive_tick", "ai_user_branch", "tessa_branch"))]
    per_stop = "".join(
        C._btn(f"""Stop {C._esc((r.meta.get("label") or r.plan.get("id") or r.id)[:22])}""", "run_stop", "ui-btn cv-small", face=fid, id=r.id, now="1")
        for r in active_runs[:6]
    )
    prio_bar = f"""<div class="row" style="flex-wrap:wrap;gap:.25rem">
        <span class="chip {lc_cls}" title="focused: max priority + active executive loop | background: yields to higher-priority users + 15-min idle check | off: offloaded">{C._esc(lc)}</span>
        {C._btn("Prepare", "talk_warm", "ui-btn cv-small" + (" cv-on" if lc == "focused" else ""), face=fid, cid=cid, title="Max focus priority: loads Tessa if off, restores Core KV on Slot 0, and boots Executive Loop on Slot 1")}
        {C._btn("Let go", "talk_let_go", "ui-btn cv-small" + (" cv-on" if lc == "background" else ""), face=fid, cid=cid, title="Downgrade to background priority: tasks keep running and yield to higher-priority users, 15-min lazy idle check")}
        {C._btn("Offload", "talk_offload", "ui-btn cv-small cv-danger" + (" cv-on" if lc == "off" else ""), face=fid, cid=cid, confirm="Offload Tessa (save KV, stop executive loop, unload model from RAM/VRAM)?", title="Turns Tessa off and unloads the model cleanly")}
    </div>"""
    today_n = len(C.COLLAB.today(t)) if C.COLLAB.is_stream(cid) else len(t.get("messages") or [])
    clr_today = C._btn(f"Clear today ({today_n})", "tessa_clear_today", "ui-btn cv-small", face=fid, cid=cid, confirm=f"Clear today's {today_n} message(s) from this stream? Past archived days are kept untouched, and Slot 1 resets to Core KV.") if today_n > 0 else ""
    stop_bar = f"""<div class="row" style="flex-wrap:wrap;gap:.25rem;margin-top:.3rem;padding-top:.25rem;border-top:1px solid var(--border)">
        <span class="cv-dim">Streams:</span>
        {per_stop or '<span class="cv-dim">none active</span>'}
        <span class="grow"></span>
        {clr_today}
        {C._btn("Stop all", "tessa_stop_all", "ui-btn cv-small cv-danger", face=fid, cid=cid, confirm="Stop all active streams (main, branches, executive)?")}
    </div>"""
    pj = PREPARE_JOBS.get(cid) or {}
    if pj.get("running"):
        el = int(time.time() - (pj.get("started") or time.time()))
        warm_txt = f"""&#x23F3; {C._esc(pj.get("stage") or "preparing ...")} ({el}s)"""
        warm_cls = "cv-mid"
    elif pj.get("result"):
        warm_txt = C._esc(pj["result"])
        warm_cls = "cv-ok" if pj.get("ok") else "cv-err"
    else:
        warm_txt, warm_cls = "", "cv-dim"
    return f"""<div id="cv-tessa-ctl">{prio_bar}<span id="cv-warm-{C._elid(cid)}" class="{warm_cls}" style="display:block;margin-top:.2rem">{warm_txt}</span>{stop_bar}</div>"""



import hashlib

CORE_KV_JOBS: dict = {}   # acct -> {"running": bool, "stage": str, "started": float, "error": str}
PREPARE_JOBS: dict = {}   # cid -> {"running": bool, "stage": str, "started": float, "result": str, "ok": bool}

def _core_kv_meta_path(acct: str):
    return C.DATA / f"""core_kv_{acct or "primary"}.json"""

def _core_system_text(spec: dict, t: dict, user: str) -> str:
    """Exact static system prompt sent on Slot 1 (matches ai_user_turn.json: system + architecture_block + arranged system blocks)."""
    ins = C._turn_inputs(spec, t, user, think=False)
    pl_id = C._pipe(spec, t)
    pl = C.AV.lib.get("pipeline", pl_id) if C.AV.lib.has("pipeline", pl_id) else {}
    arch_id = ins.get("architecture_block") or ((pl.get("params") or {}).get("architecture_block") or {}).get("default") or ""
    arch_txt = str(C.AV.lib.get("context", arch_id).get("text") or "") if arch_id and C.AV.lib.has("context", arch_id) else ""
    base_sys = "\n\n".join(x for x in (str(ins.get("system") or ""), arch_txt) if x.strip())
    st_txt, _, _ = C.STEPS.arrange(C.AV.lib, ins.get("blocks"), base_sys, [], ins.get("fill"), owner=user, include_known=False)
    return st_txt

def _stream_warm_opts(b: dict, ins: dict) -> dict:
    """Single source of truth for stream warm options used by BOTH Prepare and Build / Finalize Core KV so n_stream (slots + kv_pool) always matches."""
    req_slots = int(ins.get("at_once") or 0) or 4
    base_o = b.get("body", {}).get("options") or {}
    return {
        **base_o,
        "min_slots": req_slots,
        "parallel": max(req_slots, int(base_o.get("parallel") or 1)),
        **({"num_ctx": int(ins["num_ctx"])} if ins.get("num_ctx") else {}),
        **({"kv_pool": str(ins["kv_pool"])} if ins.get("kv_pool") else {}),
    }

async def _live_topology(p: dict, asset: str, ins: dict) -> tuple:
    """Reads live (slots, kv_pool) from the node's running service so Core KV files are keyed to exact llama.cpp n_stream topology."""
    fallback_pool = "unified" if str(ins.get("kv_pool") or "").strip().lower() == "unified" else "split"
    try:
        svcs = (await C.PROV.machine(p, "GET", "/services", timeout=8.0)).get("services") or []
        sv = next((x for x in svcs if x.get("model") == asset and x.get("status") == "up"), None)
        if not sv: sv = next((x for x in svcs if str(x.get("name") or "").startswith("llama:") and x.get("status") == "up"), None)
        if sv:
            slots = int(sv.get("slots") or (sv.get("meta") or {}).get("parallel") or 0)
            pool = str((sv.get("meta") or {}).get("kv_pool") or fallback_pool).strip().lower() or "split"
            return slots, pool
    except Exception:
        pass
    return 0, fallback_pool

def _core_kv_filenames(acct: str, slots: int, kv_pool: str) -> tuple:
    """Topology-tagged Core KV filenames (prevents llama_state_seq_load_file n_stream mismatch when slot count or kv_pool changes)."""
    tag = f"s{slots}_{kv_pool}" if slots > 0 else kv_pool
    return f"core__{acct}__interactive__{tag}.bin", f"core__{acct}__{tag}.bin"

def _core_kv_hash(spec: dict, t: dict, user: str) -> tuple:
    """Returns (sha256_16, model_str, arranged_system_text) representing the entity's current core identity + kv_pool mode."""
    st_txt = _core_system_text(spec, t, user)
    ident = C.COLLAB.ident_of(t)
    model = str(ident.get("model") or "")
    loras = ",".join(ident.get("loras") or [])
    kv_pool = str((t.get("inputs") or {}).get("kv_pool") or "split").strip().lower() or "split"
    h = hashlib.sha256(f"{model}|{loras}|{kv_pool}|{st_txt}".encode("utf-8")).hexdigest()[:16]
    return h, model, st_txt

def _core_kv_save_meta(acct: str, h: str, model: str, res: dict, provider: str = ""):
    p = _core_kv_meta_path(acct)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "hash": h, "model": model, "file": res.get("file", ""), "n_saved": res.get("n_saved"),
        "slots": res.get("slots"), "kv_pool": res.get("kv_pool") or "split", "method": res.get("method") or "",
        "provider": provider, "at": time.strftime("%Y-%m-%d %H:%M"),
    }, indent=1))

def _core_kv_status(spec: dict, t: dict, user: str) -> tuple:
    """Returns (chip_cls, chip_label, detail_text, running) including live build progress or last error across refreshes."""
    acct = t.get("ai") or "primary"
    job = CORE_KV_JOBS.get(acct) or {}
    if job.get("running"):
        sec = round(time.time() - float(job.get("started") or time.time()))
        return "cv-mid", f"Building ({sec} s)", str(job.get("stage") or "running ..."), True
    if job.get("error"):
        return "cv-bad", "Build failed", str(job["error"]), False
    p = _core_kv_meta_path(acct)
    if not p.exists():
        return "cv-dim", "Not built yet", "Build once after finalizing identity blocks or base model.", False
    try:
        meta = json.loads(p.read_text())
        cur_h, _, _ = _core_kv_hash(spec, t, user)
        topo_s = f"""{meta["slots"]} slot(s) ({meta.get("kv_pool") or "split"})""" if meta.get("slots") else (meta.get("kv_pool") or "split")
        if meta.get("hash") == cur_h:
            return "cv-ok", "Matches current identity", f"""{meta.get("n_saved") or "?"} tokens | {topo_s} | {meta.get("file") or "core.bin"} | built {meta.get("at") or ""}""", False
        return "cv-mid", "Out of date - rebuild", f"""Identity, blocks, model, or kv_pool changed since {meta.get("at") or "last build"} ({meta.get("n_saved") or "?"} tokens, {topo_s}).""", False
    except Exception as e:
        return "cv-dim", "Unknown", f"Rebuild Core KV to record identity hash ({e}).", False

async def p_tessa_identity_build(c) -> str:
    """In Tessa > Tessa settings: shows live Core KV build progress/errors or match status + Build / Finalize Core KV button."""
    t, user = C._current(c.request, c.face, c.tab), C._user(c.request)
    cid, fid, spec = t["id"], c.face["id"], C._conv_spec(c.face)
    cls, lbl, detail, running = _core_kv_status(spec, t, user)
    today_n = len(C.COLLAB.today(t))
    past_n = len(t.get("messages") or []) - today_n
    clr_btn = C._btn(f"Clear today ({today_n} msgs)", "tessa_clear_today", "ui-btn cv-small", face=fid, cid=cid, confirm=f"Clear today's {today_n} message(s) from this stream? Past archived days are kept.") if today_n > 0 else ""
    purge_btn = C._btn(f"Delete past days ({past_n} msgs)", "tessa_purge_days", "ui-btn cv-small cv-danger", face=fid, cid=cid, confirm=f"Permanently delete {past_n} archived message(s) from previous days? Today's messages are kept.") if past_n > 0 else ""
    poll = _again(c, 3) if running and c.key else ""
    btn = C._btn("Build / Finalize Core KV", "tessa_finalize", "ui-btn", face=fid, cid=cid, title="Loads the model if not running, pre-fills core identity system blocks on Slot 1, and saves core__<acct>.bin + core__<acct>__interactive.bin") if not running else ""
    return f"""<div class="row" style="flex-wrap:wrap;gap:.4rem" {poll}><span id="cv-core-kv-chip-{C._elid(cid)}" class="chip {cls}">{C._esc(lbl)}</span>{btn}<span id="cv-core-kv-{C._elid(cid)}" class="{"cv-err" if cls == "cv-bad" else "cv-dim"}">{C._esc(detail)}</span>{clr_btn}{purge_btn}</div>"""

# --- Warming, Focus, Let go, Offload, Finalize Core KV, Stop All ---

def said(got: dict, seconds: float) -> tuple:
    roles = {r: w for r, w in got.items() if not r.startswith("_")}
    bad = [f"""{r}: {w["error"]}""" for r, w in roles.items() if w.get("error")] + ([got["_unplaced"]] if got.get("_unplaced") else [])
    title = "; ".join(f"""{r}: {w.get("asset") or "-"} on {w.get("provider")} in {w.get("seconds")} s{" (its start read ahead)" if w.get("read_ahead") else " (" + w["why"] + ")" if w.get("why") else ""} - {w.get("how", "")}""" for r, w in roles.items() if not w.get("error"))
    if bad: return "Not ready: " + " | ".join(bad), title, False
    detail = f" - {roles['main']['how']}" if roles.get("main", {}).get("how") else ""
    return (f"Ready ({seconds:.0f} s){detail}" if roles else "Nothing to warm"), title, True

def _span(sid: str, words: str, title: str = "", cls: str = "cv-dim") -> str: return f"""<span id="{sid}" class="{cls}" hx-swap-oob="outerHTML" title="{C._esc(title)}">{C._esc(words)}</span>"""

def _later(sid: str, user: str, warm):
    async def go():
        t0 = time.time()
        try: got = await warm()
        except Exception as e: got = {"_unplaced": f"{type(e).__name__}: {e}"}
        words, title, ok = said(got, time.time() - t0)
        await C.WS.send_personal_message(_span(sid, words, title, "cv-ok" if ok else "cv-err"), user)
        await C._push_changed(user, "tessa:status", "tessa:core_kv", "tessa:tasks")
    C._spawn(go())

def prepare(face_id: str, cid: str) -> str:
    return f"""{C._btn("Prepare", "talk_warm", "ui-btn cv-small", face=face_id, cid=cid)}{C._btn("Let go", "talk_let_go", "ui-btn cv-small", face=face_id, cid=cid)}<span id="cv-warm-{C._elid(cid)}" class="cv-dim"></span>"""

async def _h_prepare(request, payload, imr):
    user, face = C._user(request), C.AV.lib.get("face", payload["face"])
    cid = payload["cid"]
    t, spec, sid = C._talk(user, cid), C._conv_spec(face), f"""cv-warm-{C._elid(cid)}"""
    is_stream = C.COLLAB.is_stream(t["id"])
    ins0 = C._turn_inputs(spec, t, user, think=False)
    dm_method0 = str(ins0.get("decision_method") or "auto").strip().lower()
    use_decide = is_stream and dm_method0 in ("auto", "model")
    s1_lbl = "1/3 loading main + decision models ..." if use_decide else "1/2 loading main model ..."
    PREPARE_JOBS[cid] = {"running": True, "stage": s1_lbl, "started": time.time(), "result": "", "ok": True}

    async def _stage(msg: str):
        PREPARE_JOBS[cid]["stage"] = msg
        try: await C.WS.send_personal_message(_span(sid, msg, cls="cv-mid"), user)
        except Exception: pass

    async def _warm_decide(ins: dict) -> str:
        dm_method = str(ins.get("decision_method") or "auto").strip().lower()
        if dm_method not in ("auto", "model"): return "; router: script only"
        try:
            dm_str = str(ins.get("decision_model") or "").strip()
            dm_pin = ({"provider": dm_str.split("|", 1)[0], "asset": dm_str.split("|", 1)[1]} if "|" in dm_str else {"asset": dm_str}) if dm_str else None
            dm_cands = [] if dm_pin else (C._cands("judge", face.get("profiles", [])) or C._cands("decide", face.get("profiles", [])))
            if not (dm_pin or dm_cands): return "; router: script (no decide model set)"
            db = await C.ROLES.place(C.AV.lib, "judge", {"needs": ["decide"]}, dm_cands, dm_pin, {}, user)
            dp = C.AV.lib.get("provider", db["provider"])
            d_opts = {**(db.get("body", {}).get("options") or {}), "keep": True}
            try:
                await asyncio.wait_for(C.PROV.warm(dp, "decide", db["asset"], {"_warm_role": "decide", "options": d_opts}, hold=None), timeout=90.0)
            except asyncio.TimeoutError:
                return f"""; decide warm timed out after 90s ({db["asset"]} on {dp.get("name") or dp["id"]})"""
            C._recheck(dp["id"])
            return f"""; decide ready ({db["asset"]} on {dp.get("name") or dp["id"]}, kept)"""
        except Exception as e:
            return f"; decide warm skipped ({type(e).__name__}: {e})"

    async def _warm_main(p: dict, asset: str, warm_opts: dict):
        try:
            return await asyncio.wait_for(C.PROV.warm(p, "chat", asset, {"options": warm_opts}, hold={"by": user}), timeout=240.0)
        except asyncio.TimeoutError:
            raise TimeoutError(f"""main model load timed out after 240s ({asset} on {p.get("name") or p["id"]}) - check node service log""")

    async def both():
        try:
            ins = C._turn_inputs(spec, t, user, think=False)
            pins = C._pins(spec, t)
            if is_stream:
                pl_id = C._pipe(spec, t)
                pl = C.AV.lib.get("pipeline", pl_id)
                need = (pl.get("roles") or {}).get("main") or {"needs": ["chat"]}
                b = await C.ROLES.place(C.AV.lib, "main", need, C._cands("main", face.get("profiles", [])), pins.get("main"), face.get("case") or {}, user)
                p, asset = C.AV.lib.get("provider", b["provider"]), b["asset"]
                warm_opts = _stream_warm_opts(b, ins)
                t0 = time.time()
                w, dm_note = await asyncio.gather(_warm_main(p, asset, warm_opts), _warm_decide(ins))
                live_slots_n, live_pool = await _live_topology(p, asset, ins)
                live_slots = str(live_slots_n) if live_slots_n else "?"
                await _stage(f"""2/{"3" if use_decide else "2"} restoring Core KV ({live_slots} slots, {live_pool}) on Slot 1 ...""")
                acct = t.get("ai") or "primary"
                inter_fn, core_fn = _core_kv_filenames(acct, live_slots_n, live_pool)
                legacy_inter, legacy_core = f"core__{acct}__interactive.bin", f"core__{acct}.bin"
                kv_note = ""
                try:
                    cur_h, cur_m, st_txt = _core_kv_hash(spec, t, user)
                    meta_p = _core_kv_meta_path(acct)
                    meta_ok = False
                    if meta_p.exists():
                        try: meta_ok = (json.loads(meta_p.read_text()).get("hash") == cur_h)
                        except Exception: pass
                    rr = {"restored": False}
                    if meta_ok:
                        for cand_fn in dict.fromkeys((inter_fn, legacy_inter, core_fn, legacy_core)):
                            rr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": cand_fn}, timeout=25.0)
                            if rr.get("restored"): break
                    if rr.get("restored"):
                        kv_note = f"""Core KV restored ({rr.get("file")})"""
                    else:
                        # Slot 1 is cold (new identity, first run for this slot count, or n_stream mismatch): warm Slot 1 now so "hi" is instant!
                        why_w = "identity updated" if not meta_ok else ("n_stream mismatch" if rr.get("mismatch") else f"building cache for {live_slots} slots ({live_pool})")
                        await _stage(f"""2/{"3" if use_decide else "2"} warming Slot 1 Core KV ({why_w}) ...""")
                        inter_txt = f"{st_txt}\n\n{C.AV.router.STATIC_INTERACTIVE_ROLE}".strip()
                        fres = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}], "filename": inter_fn}, timeout=600.0)
                        if fres.get("saved"):
                            _core_kv_save_meta(acct, cur_h, cur_m, fres, b["provider"])
                            kv_note = f"""Core KV warmed & saved ({fres.get("n_saved", "?")} tok, {live_slots} slots {live_pool})"""
                        else:
                            kv_note = f"""Core KV warm failed ({fres.get("reason") or rr.get("reason") or "check node log"})"""
                except Exception as e:
                    kv_note = f"Core KV failed ({type(e).__name__}: {e})"
                C._recheck(p["id"])
                if hasattr(C.AV, "executive"):
                    ex = C.AV.executive
                    ex.set_lifecycle("focused", user=user, cid=t["id"])
                    # Keep Slot 0 dormant (0 tokens) when idle so a cold executive tick does NOT contend with Slot 1's first user message!
                    if not ex.active_runs():
                        ex._just_started = False
                got = {"main": {"provider": p.get("name") or p["id"], "asset": asset, "seconds": round(time.time() - t0, 1), "read_ahead": "restored" in kv_note, "how": f"""{live_slots} parallel slot(s); {kv_note or w.get("how", "")}{dm_note}"""}}
            else:
                got = await C.AV.warm(C._pipe(spec, t), ins, owner=user, profiles=C._profiles(face), pins=pins, may=C._may(request), case=face.get("case"), hold=True)
            # Speech warm is strictly optional & non-fatal (never fails Prepare if voice nodes are off)
            if spec.get("hear") or spec.get("speak"):
                try:
                    sp_got = await asyncio.wait_for(_speech_warm(face, spec, user, {**pins, "voice": C.MEDIA.voice_pin(user, C.MEDIA.speech(spec, t)["voice"], pins.get("voice"))} if spec.get("speak") else pins), timeout=15.0)
                    ok_sp = [f"{k} ready" for k, v in sp_got.items() if isinstance(v, dict) and not v.get("error")]
                    if ok_sp and got.get("main"): got["main"]["how"] += f"""; speech: {", ".join(ok_sp)}"""
                except Exception:
                    if got.get("main"): got["main"]["how"] += "; speech skipped (optional)"
            words, _, ok = said(got, time.time() - PREPARE_JOBS[cid]["started"])
            PREPARE_JOBS[cid] = {"running": False, "stage": "", "started": 0.0, "result": words, "ok": ok}
            return got
        except Exception as e:
            PREPARE_JOBS[cid] = {"running": False, "stage": "", "started": 0.0, "result": f"Prepare failed: {type(e).__name__}: {e}", "ok": False}
            raise
    C._talk_save(user, {**t, "focus": True})
    _later(sid, user, both)
    return imr.raw(_span(sid, s1_lbl, cls="cv-mid"))

async def _h_let_go(request, payload, imr):
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    C._talk_save(user, {k: v for k, v in t.items() if k != "focus"})
    if hasattr(C.AV, "executive") and C.COLLAB.is_stream(t["id"]):
        C.AV.executive.set_lifecycle("background", user=user, cid=t["id"])
    for p in C.AV.lib.list("provider"):
        if not p.get("speaks"):
            try: await C.PROV.machine(p, "POST", "/warm/let_go", body={}, timeout=8.0)
            except Exception: pass
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.raw(_span(f"""cv-warm-{C._elid(payload["cid"])}""", "background mode: yields to higher-priority focus; 15-min idle check active"))

async def _h_offload(request, payload, imr):
    """Offload: saves KV, turns Tessa's executive loop off, releases focus, and unloads llama:main cleanly."""
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    C._talk_save(user, {k: v for k, v in t.items() if k != "focus"})
    if hasattr(C.AV, "executive") and C.COLLAB.is_stream(t["id"]):
        C.AV.executive.set_lifecycle("off", user=user, cid=t["id"])
    stopped = []
    for p in C.AV.lib.list("provider"):
        if p.get("speaks"): continue
        try:
            await C.PROV.machine(p, "POST", "/warm/let_go", body={}, timeout=6.0)
            await C.PROV.machine(p, "POST", "/api/cache/save", body={"session": f"""{user}-{t["id"]}"""}, timeout=15.0)
            await C.PROV.machine(p, "POST", "/services/llama:main/stop", body={}, timeout=15.0)
            stopped.append(p.get("name") or p["id"])
        except Exception: pass
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.raw(_span(f"""cv-warm-{C._elid(payload["cid"])}""", f"""offloaded ({", ".join(stopped) or "idle"}): Tessa is off until Prepare or a message"""))

async def _h_finalize(request, payload, imr):
    """Build-identity task (in Tessa > Tessa): places & loads Tessa's model once (no redundant warm prefill), then pre-fills and serializes core__<acct>.bin + core__<acct>__interactive.bin on Slot 1 with persistent progress & error state."""
    user, face = C._user(request), C.AV.lib.get("face", payload["face"])
    t, spec, sid = C._talk(user, payload["cid"]), C._conv_spec(face), f"""cv-core-kv-{C._elid(payload["cid"])}"""
    acct = t.get("ai") or "primary"
    if (CORE_KV_JOBS.get(acct) or {}).get("running"):
        return imr.oob(C._note("Core KV build is already running.", False), "cv-msg")
    CORE_KV_JOBS[acct] = {"running": True, "stage": "1/3 placing & loading model ...", "started": time.time(), "error": ""}
    async def build():
        try:
            cur_h, cur_m, st_txt = _core_kv_hash(spec, t, user)
            pl_id = C._pipe(spec, t)
            pl = C.AV.lib.get("pipeline", pl_id)
            need = (pl.get("roles") or {}).get("main") or {"needs": ["chat"]}
            pins = C._pins(spec, t)
            b = await C.ROLES.place(C.AV.lib, "main", need, C._cands("main", face.get("profiles", [])), pins.get("main"), face.get("case") or {}, user)
            p, asset = C.AV.lib.get("provider", b["provider"]), b["asset"]
            CORE_KV_JOBS[acct]["stage"] = f"""1/3 loading {asset} on {p.get("name") or p["id"]} ..."""
            await C._push_changed(user, "tessa:core_kv")
            ins = C._turn_inputs(spec, t, user, think=False)
            warm_opts = _stream_warm_opts(b, ins)
            await C.PROV.warm(p, "chat", asset, {"options": warm_opts}, hold=None)
            live_slots_n, live_pool = await _live_topology(p, asset, ins)
            inter_fn, core_fn = _core_kv_filenames(acct, live_slots_n, live_pool)
            CORE_KV_JOBS[acct]["stage"] = f"2/3 pre-filling & saving {core_fn} ({len(st_txt)} chars, {live_slots_n or '?'} slots {live_pool}) ..."
            await C._push_changed(user, "tessa:core_kv")
            res = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": st_txt}], "filename": core_fn}, timeout=900.0)
            if not res.get("saved"):
                raise RuntimeError(f"""{core_fn} not saved: {res.get("reason") or res}""")
            CORE_KV_JOBS[acct]["stage"] = f"3/3 saving {inter_fn} (reusing prefix) ..."
            await C._push_changed(user, "tessa:core_kv")
            inter_txt = f"{st_txt}\n\n{C.AV.router.STATIC_INTERACTIVE_ROLE}".strip()
            ires = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}], "filename": inter_fn}, timeout=900.0)
            if not ires.get("saved"):
                raise RuntimeError(f"""{inter_fn} not saved: {ires.get("reason") or ires}""")
            _core_kv_save_meta(acct, cur_h, cur_m, ires, b["provider"])
            CORE_KV_JOBS[acct] = {"running": False, "stage": "", "started": 0.0, "error": ""}
            await C._push_changed(user, "tessa:core_kv", "tessa:status")
        except Exception as e:
            CORE_KV_JOBS[acct] = {"running": False, "stage": "", "started": 0.0, "error": f"{type(e).__name__}: {e}"}
            await C._push_changed(user, "tessa:core_kv", "tessa:status")
    C._spawn(build())
    C._changed(imr, "tessa:core_kv")
    return imr.raw(_span(sid, "1/3 placing & loading model ..."))

async def _h_stop_all(request, payload, imr):
    """Stops all active Tessa streams (main turn, parallel branches, sub-agents, executive ticks)."""
    user, cid = C._user(request), payload["cid"]
    n = 0
    for r in list(C.AV.director.runs.values()):
        if r.meta.get("state") in C.LIVE and (r.meta.get("notify_cid") == cid or r.plan.get("id") in ("executive_tick", "ai_user_branch", "tessa_branch")):
            C.AV.director.stop(r.id, now=True)
            n += 1
    t = C._talk(user, cid)
    if C._working(t):
        C.AV.director.stop(t["pending"], now=True)
        n += 1
    await C.ENV["push_to_client"](user, {"t": "trigger", "event": "cm-voice-stop", "detail": {"sid": cid}})
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.raw(_span(f"""cv-warm-{C._elid(cid)}""", f"Stopped {n} active Tessa stream(s)."))

async def _speech_warm(face: dict, spec: dict, user: str, pins: dict) -> dict:
    out = {}
    for role, key, cap in (("ears", "hear", "speech_to_text"), ("voice", "speak", "text_to_speech")):
        if not spec.get(key): continue
        t0 = time.time()
        try:
            p, b = await C.MEDIA._placed(face, user, role, C.MEDIA._role_of(spec[key], role), pins)
            w = await C.PROV.warm(p, cap, b.get("asset", ""), b.get("body") or {})
            out[role] = {"provider": p.get("name") or p["id"], "asset": b.get("asset", ""), "seconds": round(time.time() - t0, 1), **{k: w[k] for k in ("why", "how", "read_ahead") if k in w}}
        except Exception as e: out[role] = {"error": f"{type(e).__name__}: {e}"}
    return out

async def _h_warm(request, payload, imr):
    user, face, sid = C._user(request), C.AV.lib.get("face", payload["face"]), f"""cv-warm-{C._elid(payload["key"])}"""
    spec = C._spec(face, payload["key"])
    pl = C.AV.lib.get("pipeline", spec["pipeline"])
    inputs, pins = C._spec_given(request, spec, pl)
    _later(sid, user, lambda: C.AV.warm(pl["id"], inputs, owner=user, profiles=C._profiles(face), pins=pins, roles=[spec["role"]], may=C._may(request), case=face.get("case")))
    return imr.raw(_span(sid, "warming ..."))

async def _h_purge_days(request, payload, imr):
    """Permanently removes archived messages from previous days (before day_after), keeping today's messages intact."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    kept = C.COLLAB.today(t)
    removed = len(t.get("messages") or []) - len(kept)
    cleaned = {k: v for k, v in t.items() if k != "day_after"}
    cleaned["messages"] = kept
    C._talk_save(user, cleaned)
    C._changed(imr, "tessa:core_kv", "tessa:day", "tessa:status")
    return imr.oob(C._note(f"Deleted {removed} archived message(s) from previous days."), "cv-msg")


async def _h_clear_today(request, payload, imr):
    """Clears ONLY today's messages (everything after day_after), preserving past archived days, clearing stuck pending state, refreshing chat, and re-restoring Core KV onto Slot 1 if loaded."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    if C._working(t):
        try: C.AV.director.stop(t["pending"], now=True)
        except Exception: pass
    ms = list(t.get("messages") or [])
    da = t.get("day_after")
    if da:
        idx = next((i for i, m in enumerate(ms) if m.get("id") == da), None)
        kept = ms[:idx + 1] if idx is not None else ms
    else:
        kept = []
    removed = len(ms) - len(kept)
    cleaned = {**t, "messages": kept, "pending": "", "changed": time.time()}
    C._talk_save(user, cleaned)
    await C._shown_everywhere(cleaned, user)
    # Re-restore Core KV onto Slot 1 in background if model is currently loaded so next "hi" is instant
    acct = cleaned.get("ai") or "primary"
    meta_fn = ""
    try:
        mp = _core_kv_meta_path(acct)
        if mp.exists(): meta_fn = str(json.loads(mp.read_text()).get("file") or "")
    except Exception: pass
    cand_fns = [x for x in dict.fromkeys((meta_fn, f"core__{acct}__interactive.bin")) if x]
    async def _reseed():
        for p in C.AV.lib.list("provider"):
            if p.get("speaks"): continue
            for fn in cand_fns:
                try:
                    rr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "filename": fn}, timeout=15.0)
                    if rr.get("restored"): return
                except Exception: pass
    C._spawn(_reseed())
    C._changed(imr, "tessa:core_kv", "tessa:day", "tessa:status")
    return imr.oob(C._note(f"Cleared {removed} message(s) from today. Past archived days kept untouched."), "cv-msg")
