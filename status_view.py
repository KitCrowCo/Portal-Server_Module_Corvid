"""status_view.py - program status panels, conversation Prepare/Let go, and the AI User's 3-state lifecycle & stop controls (p_tessa_controls: Prepare / Let go / Offload + Finalize Core KV + per-stream Stop + Stop all).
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
        "corvid_slot_stop": [_h_slot_stop],
        "corvid_talk_let_go": [_h_let_go],
        "corvid_talk_offload": [_h_offload],
        "corvid_tessa_finalize": [_h_finalize],
        "corvid_tessa_stop_all": [_h_stop_all],
        "corvid_tessa_purge_days": [_h_purge_days],
        "corvid_tessa_clear_today": [_h_clear_today],
        "corvid_tessa_logs": [_h_logs],
        "corvid_tessa_power": [_h_power],
        "corvid_talk_focus": [_h_focus],
        "corvid_tessa_nudge": [_h_nudge],
        "corvid_tessa_override": [_h_override],
        "corvid_tessa_audio": [_h_audio_toggle],
        "corvid_tessa_clear_history": [_h_clear_history],
    })
    C.AV.executive.refresh_cb = refresh_stream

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

# --- AI User lifecycle & stop controls ---

async def _live_svcs(pid: str) -> tuple:
    """Reads live /services for provider `pid` through Aviary's seen cache (8s TTL).
    Returns `(reachable: bool, services: list, err: str)` - NEVER returns stale cached `up` services when the node is offline/rebooting."""
    if not pid or not C.AV.lib.has("provider", pid): return False, [], "not configured"
    p = C.AV.lib.get("provider", pid)
    if p.get("speaks"): return True, [], ""
    try:
        r = await C.AV.seen.fresh(f"{pid}:services", lambda: C.PROV.machine(p, "GET", "/services", timeout=5.0), 8.0, 1.2)
        if r.get("error") or r.get("away"):
            return False, [], str(r.get("error") or "unreachable")
        val = r.get("value")
        return True, (list(val.get("services") or []) if isinstance(val, dict) else []), ""
    except Exception as e:
        return False, [], f"{type(e).__name__}: {e}"

def _configured_targets(t: dict) -> tuple:
    """(machine, model) the stream is answered by, from LIVE_RESIDENCY, else its identity."""
    res_st = LIVE_RESIDENCY.get(t["id"]) or {}
    mpid, masset = res_st.get("main_pid") or "", res_st.get("main_asset") or ""
    if not mpid:
        ident = C.COLLAB.ident_of(t) if hasattr(C.COLLAB, "ident_of") else {}
        ms = str(ident.get("model") or "")
        if "|" in ms: mpid, masset = ms.split("|", 1)
    return mpid, masset

def _k(n: int) -> str: return f"{n / 1000:.1f}K" if n < 100000 else f"{n // 1000}K"

def _slot_line(sm: dict, cap: int, first_s: float = None) -> str:
    """A slot's figures in one line: how full it is, how much of its last prompt was in the cache, its speeds, and how long the first word took."""
    n, cap = int(sm.get("n_tokens") or 0), int(sm.get("n_ctx") or cap or 32768)
    pct = min(100, round(100 * n / max(1, cap)))
    full = f"""<span class="{"cv-bad" if pct >= 85 else "cv-mid" if pct >= 65 else ""}">{_k(n)}/{cap // 1000}K ({pct}%)</span>""" if n else f"0/{cap // 1000}K"
    return " &middot; ".join(filter(None, [full, f"""{_k(int(sm["cache_n"]))} from cache""" if sm.get("cache_n") else "", f"""{sm["out_n"]:,} written in {sm["for_s"]:.0f} s""" if sm.get("job") and sm.get("out_n") else f"""for {sm["for_s"]:.0f} s""" if sm.get("job") else "", f"""<span class="cv-mid">nothing new for {sm["quiet_s"]:.0f} s</span>""" if sm.get("job") and sm.get("quiet_s", 0) > 60 else "", f"""reads {sm["read_tps"]} t/s""" if sm.get("read_tps") else "", f"""writes {sm["write_tps"]} t/s""" if sm.get("write_tps") else "", f"first word {first_s:.1f} s" if first_s is not None else ""]))

def _ago(t: float) -> str: return _fmt_runtime(time.time() - t) + " ago"

def _exec_words(ex) -> tuple:
    """(one line, state words, the latest looks as rows) of Slot 0's executive looks."""
    if ex.now: return f"""looking ({ex.now["kind"]}, {time.time() - ex.now["t"]:.0f} s)""", "cv-mid", ""
    rows = "".join(f"""<div><span class="cv-dim">{time.strftime("%H:%M:%S", time.localtime(x["t"]))} {C._esc(x["kind"])}, {x["seconds"]:.1f} s:</span> {C._esc(", ".join(x["did"]) or x["error"] or "nothing to do")}{f" - {C._esc(x['note'])}" if x["note"] else ""}</div>""" for x in reversed(ex.recent[-8:]))
    if ex.lifecycle() == "off": return "off: starts with your next message" if ex.config()["off_by"] != "person" else "off (On or Prepare starts it)", "cv-dim", rows
    if not ex.recent: return "waits for the next response", "cv-dim", ""
    x = ex.recent[-1]
    return f"""looked {_ago(x["t"])}: {C._esc(", ".join(x["did"]) or x["error"] or "nothing to do")}""", "cv-err" if x["error"] else "", rows

def slot_row(who: str, what: str, state: str = "", cls: str = "", line: str = "", acts: str = "", tip: str = "") -> str:
    """One slot of a model's server: its number, what is on it, its state and a line of figures. The conversation's own list and Asio's show the same rows."""
    return f"""<div class="cv-sl"><b>{who}</b><span class="cv-sl-what" title="{C._esc(tip or what)}">{what}</span><span class="cv-sl-state {cls}">{state}</span>{acts}{f'<span class="cv-sl-line">{line}</span>' if line else ""}</div>"""

def run_on(pid: str, asset: str, i: int, sm: dict):
    """The run a slot works for, or the last one it worked for; None when no run is known. A request's id begins with its run's; the live conversation and the looks have slots of their own."""
    if r := C.AV.director.runs.get(str(sm.get("job") or "").split(".")[0]): return r
    here = lambda r: r.plan.get("id") == ("executive_tick", "ai_user_turn")[i] if i < 2 else r.meta.get("branch_slot") == i
    mine = lambda b: (b.get("provider"), b.get("asset")) == (pid, asset)
    return max((r for r in C.AV.director.runs.values() if here(r) and mine((r.meta.get("bound") or {}).get("main") or {})), key=lambda r: float(r.meta.get("created") or 0), default=None)

def slot_acts(fid: str, pid: str, r, sm: dict, bottom: bool = True) -> str:
    """Open, Stop and Go on for one slot. What a slot works on can be stopped even when the portal has no run for it any more."""
    if not r and not sm.get("job"): return ""
    live = bool(r) and r.meta.get("state") in C.LIVE
    out = C._btn("Open", "run_view", "cv-ib", id=r.id, **({"bottom": "1"} if bottom else {}), title="Its steps and what it is writing" if live else f"""The last work here: {r.meta.get("label") or r.plan.get("name") or r.id} ({r.meta.get("state")})""") if r else ""
    if live: out += C._btn("&#x25A0;", "run_stop", "cv-ib cv-danger", face=fid, id=r.id, now="1", title="Stop it now")
    elif sm.get("job"): out += C._btn("&#x25A0;", "slot_stop", "cv-ib cv-danger", face=fid, pid=pid, job=sm["job"], title="Stop what this slot works on: the portal has no running work for it")
    elif r.meta.get("branch_slot") is not None and r.meta.get("state") in ("interrupted", "stopped", "failed"): out += C._btn("Go on", "run_go", "cv-ib", id=r.id, title="Goes on from where it stopped")
    return out

async def _h_slot_stop(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    if not C._admin(request): return imr.oob(C._note("Only an admin may stop work the portal has no run for.", True), "cv-msg")
    got = await C.PROV.machine(p, "POST", "/control/cancel", {"request_id": payload["job"]}, timeout=15.0)
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.oob(C._note("Stopped." if got.get("cancelled") else "It had ended already."), "cv-msg")

def slot_state(sm: dict) -> tuple:
    """(word, colour) for what a machine keeps of a slot: reading, writing, ready (it holds a context the next request can go on from), idle or empty."""
    return str(sm.get("state") or ("ready" if sm.get("valid") else "empty")).replace("idle", "ready" if sm.get("valid") else "idle"), "cv-mid" if sm.get("state") in ("reading", "writing") else "cv-ok" if sm.get("valid") else "cv-dim"

def _miss_line(sm: dict) -> str:
    """Why the last answer on a slot had to read again what the slot had held; "" when it did not."""
    if not (m := sm.get("miss")): return ""
    words = lambda k: C._esc(" ".join(m[k].split())[-160:])
    return f"""<span class="cv-mid">read again: only {m["reused"]:,} of {m["held"]:,} tokens were still there - {C._esc(m["why"])}{f': was "{words("was")}", is "{words("is")}"' if m.get("is") else ""}</span>"""

def _slots_panel(cid: str, fid: str, user: str, is_admin: bool, pid: str, main_sv: dict, main_slots: int, cap: int, acts: str = "") -> str:
    """Every slot of the stream's server and everything the stream has running, folded to one line together with the controls that are seldom needed (acts): Slot 0 (executive looks), Slot 1 (the live conversation), the branches, and sub-agents on other machines."""
    ex, smeta, now = C.AV.executive, (main_sv or {}).get("slot_meta") or {}, time.time()
    total = int((main_sv or {}).get("ctx") or 0)
    each = total if (main_sv or {}).get("kv_pool") == "unified" else total // max(1, main_slots) if total else cap
    mine = sorted((r for r in C.AV.director.runs.values() if r.meta.get("state") in C.LIVE and r.meta.get("started_by") and r.plan.get("id") != "executive_tick" and (r.meta.get("notify_cid") == cid or (is_admin and r.meta.get("owner") == user))), key=lambda r: float(r.meta.get("created") or 0))
    on_slot, asset = {}, (main_sv or {}).get("model", "")
    for r in mine: on_slot.setdefault(r.meta.get("branch_slot"), []).append(r)
    away, more = on_slot.pop(None, []), lambda i, sm: slot_acts(fid, pid, run_on(pid, asset, i, sm), sm) if main_slots else ""
    firsts = [float(x["first_s"]) for x in TURN_LOG.get(cid) or [] if x.get("first_s") is not None]
    def run_row(who: str, r, line: str) -> str:
        age, where = now - float(r.meta.get("created") or now), ((r.meta.get("bound") or {}).get("main") or {})
        acts = C._btn("Open", "run_view", "cv-ib", id=r.id, bottom="1", title="Its steps, in the bottom bar") + C._btn("&#x21BB;", "run_again", "cv-ib", face=fid, id=r.id, title="Start it again") + C._btn("&#x25A0;", "run_stop", "cv-ib cv-danger", face=fid, id=r.id, now="1", title="Stop it now")
        other = f"""{C._esc((C.AV.lib.get("provider", where["provider"]) if C.AV.lib.has("provider", where["provider"]) else {}).get("name") or where["provider"])}: {C._esc(where.get("asset", ""))}""" if where.get("provider") and r.meta.get("branch_slot") is None else ""
        lbl = str(r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id)
        return slot_row(who, C._esc(lbl[:80]), _fmt_runtime(age), "cv-mid", " &middot; ".join(filter(None, [other, line])), acts, f"""{lbl} (started {time.strftime("%H:%M", time.localtime(now - age))})""")
    words, cls, looks = _exec_words(ex)
    out = slot_row("S0", f"Executive: {words}", *(slot_state(smeta.get("0") or {}) if main_slots else ("", "")), _slot_line(smeta["0"], each) if smeta.get("0") else "", more(0, smeta.get("0") or {})) + (f"""<details id="cv-looks-{C._elid(cid)}" class="cv-sl-looks"><summary>its latest looks</summary>{looks}</details>""" if looks else "")
    s1 = smeta.get("1") or (smeta.get("0") if main_slots == 1 else {}) or {}
    out += slot_row("S1", "Live conversation", *(slot_state(s1) if main_slots else ("not loaded", "cv-dim")), " &middot; ".join(filter(None, [_slot_line(s1, each, firsts[-1] if firsts else None) + (f" (usually {sorted(firsts)[len(firsts) // 2]:.1f} s)" if len(firsts) > 2 else ""), _miss_line(s1), f"""<span class="cv-mid">its server was loaded again at {time.strftime("%H:%M", time.localtime(main_sv["loaded_at"]))}: {C._esc(main_sv["loaded_for"])}</span>""" if (main_sv or {}).get("loaded_for") else ""])), more(1, s1))
    for i in range(2, max(main_slots, 2)):
        sm = smeta.get(str(i)) or {}
        if i in on_slot: out += "".join(run_row(f"S{i}", r, " &middot; ".join(filter(None, [slot_state(sm)[0], _slot_line(sm, each)])) if n == 0 else "waits for this slot") for n, r in enumerate(on_slot.pop(i)))
        else:
            r = run_on(pid, asset, i, sm) if main_slots else None
            out += slot_row(f"S{i}", ("work the portal has no run for" if sm.get("job") else "free") + (f""", last: {C._esc(str(r.meta.get("label") or r.id)[:60])} ({C._esc(r.meta.get("state"))})""" if r else ""), *slot_state(sm), _slot_line(sm, each) if sm.get("n_tokens") else "", more(i, sm))
    out += "".join(run_row(f"S{i}", r, "") for i, rs in on_slot.items() for r in rs) + "".join(run_row("&#x2197;", r, "") for r in away)
    busy = ", ".join(f"""{C._esc(str(r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id)[:28])} {_fmt_runtime(now - float(r.meta.get("created") or now))}""" for r in mine[:3])
    head = " &middot; ".join(filter(None, [(f"{main_slots} slots in one {total // 1000}K context" if main_sv.get("kv_pool") == "unified" else f"{main_slots} slots, {each // 1000}K each") if main_slots else "no server", f"""<span class="cv-mid">{len(mine)} running: {busy}</span>""" if mine else "nothing running", f"first word {firsts[-1]:.1f} s" if firsts else "", '<span class="cv-mid">read again</span>' if s1.get("miss") else "", f"S0 {words}"]))
    return f"""<details id="cv-slots-{C._elid(cid)}" class="cv-slots"><summary title="Slots, what is running, and the seldom needed controls">{head}</summary><div class="cv-ctl-acts">{acts}</div>{out}</details>"""

async def p_tessa_controls(c) -> str:
    """Static top control frame inside Collab's Level-2 Interaction Toolbar:
    - Independent states: On/Off (Executive loop), Focus/Let go (Priority), Prepare/Offload (Models + Core & Current Stream KV)
    - Nudge (wake executive), what the latest answer did + Route for the next message (resets on send), Interactive token gauge
    - Max 1-line status bar + the slots, folded to one line, ABOVE chat."""
    t = C._current(c.request, c.face, c.tab)
    cid, fid, user = t["id"], c.face["id"], C._user(c.request)
    is_adm = C._admin(c.request)
    ex = getattr(C.AV, "executive", None)
    exec_on = bool(ex and ex.lifecycle() != "off" and ex.config().get("enabled", True))
    focused = bool(t.get("focus"))
    pj = PREPARE_JOBS.get(cid) or {}
    mpid, masset = _configured_targets(t)

    main_up, main_slots, main_err, main_reach, main_sv = False, 0, "", True, None
    if mpid and not pj.get("running"):
        main_reach, msvcs, m_rerr = await _live_svcs(mpid)
        if not main_reach:
            main_err = m_rerr
        else:
            main_sv = next((s for s in msvcs if s.get("status") == "up" and not s.get("closing") and (not masset or s.get("model") == masset)), None)
            if main_sv:
                main_up = True
                main_slots = int(main_sv.get("slots") or 1)
            else:
                dead_sv = next((s for s in msvcs if str(s.get("name") or "").startswith("llama:") and ("fail" in str(s.get("status") or "") or "exit" in str(s.get("status") or ""))), None)
                if dead_sv: main_err = str(dead_sv.get("status") or "exited")

    spec = C._conv_spec(c.face)
    tok_used, tok_cap = _estimate_stream_tokens(spec, t, user)
    tok_pct = min(100, round(100 * tok_used / max(1, tok_cap)))
    tok_cls = "cv-bad" if tok_pct >= 85 else ("cv-mid" if tok_pct >= 65 else "cv-dim")

    ov = str(t.get("next_route_override") or "").strip().lower()
    ov_lbl = {"task": "Next: Task", "chat": "Next: Chat Only"}.get(ov, "Route: Auto")
    ov_cls = "ui-btn cv-small cv-on" if ov else "ui-btn cv-small"

    ai_name = (C.COLLAB.ident_of(t).get("name") or t.get("title") or "AI") if hasattr(C.COLLAB, "ident_of") else (t.get("title") or "AI")
    lr = LAST_ROUTE.get(cid) or {}
    lr_chip = f"""<span class="cv-dim cv-link" onclick="UI_toggleToolbar('cv-bottombar', true)" title="What the latest answer did: {C._esc(lr["reason"])} - tap for its figures">{C._esc(lr["decision"])}</span>""" if lr else ""

    res_st = LIVE_RESIDENCY.get(cid) or {}
    cur_sig, _, _, _ = _stream_state_sig(spec, t, user) if C.COLLAB.is_stream(cid) else ("", "", "", [])
    portal_sig_ok = bool(res_st.get("prepared") and (not cur_sig or res_st.get("prepared_sig") == cur_sig))
    magpie_s1 = (main_sv.get("slot_meta") or {}).get("1") if (main_up and main_sv) else None
    magpie_has_meta = bool(main_up and main_sv and "slot_meta" in main_sv)
    magpie_sig_ok = True
    stale_why = res_st.get("stale_reason") or ""
    if main_up and C.COLLAB.is_stream(cid):
        if not portal_sig_ok and res_st.get("prepared"):
            stale_why = stale_why or "conversation or identity/settings changed since Prepare"
        if magpie_has_meta:
            if time.time() - float(res_st.get("synced_at") or 0) > 20 and (not isinstance(magpie_s1, dict) or not magpie_s1.get("valid") or (cur_sig and magpie_s1.get("sig") and magpie_s1.get("sig") != cur_sig)):
                magpie_sig_ok = False
                stale_why = stale_why or (magpie_s1.get("reason") if isinstance(magpie_s1, dict) and magpie_s1.get("reason") else "Magpie Slot 1 KV not warm or restarted")
    is_prepared, answering = bool(main_up and portal_sig_ok and magpie_sig_ok), C._working(t)
    check, key = res_st.get("check") or {}, (cur_sig, (main_sv or {}).get("loaded_at"))
    if is_prepared and not answering and (check.get("key") != key or time.time() - check["t"] > 60) and time.time() - float(check.get("asking") or 0) > 20: _look_ahead(cid, key, spec, t, user, C.AV.lib.get("provider", mpid), main_sv["model"])
    asked = check.get("key") == key
    if is_prepared and asked and check["ok"] is False: is_prepared, stale_why = False, check["why"]
    if not portal_sig_ok and cid in LIVE_RESIDENCY and LIVE_RESIDENCY[cid].get("prepared"):   # kept only when the conversation itself changed: what the machine says of its slot is a few seconds old and is read again each time
        LIVE_RESIDENCY[cid]["prepared"] = False
        if stale_why: LIVE_RESIDENCY[cid]["stale_reason"] = stale_why
    actual_on = exec_on and main_reach
    acts_to = dict(face=fid, cid=cid)
    on_btn = C._btn("On" if exec_on else "Off", "tessa_power", "ui-btn cv-small" + (" cv-on" if actual_on else " cv-danger" if exec_on else ""), **acts_to, on="0" if exec_on else "1", confirm="Turn it off? That stops its executive looks, releases Focus and offloads its models." if exec_on else None, title="On, but its machine cannot be reached" if exec_on and not main_reach else "On: press to turn it off (also releases Focus and offloads its models)" if exec_on else "Off: press to turn it on")
    foc_btn = C._btn("Focus", "talk_let_go" if focused else "talk_focus", "ui-btn cv-small" + (" cv-on" if focused else ""), **acts_to, title="Focused: its requests go first. Press to let go" if focused else "Press to have its requests go first")
    stale = f"The model is loaded, but what Slot 1 holds is out of date ({stale_why})" if stale_why else "The model is loaded, but this conversation has not been read into Slot 1 yet"
    go = C._btn("Prepare", "talk_warm", "ui-btn cv-small cv-mid", **acts_to, title=("Its machine is asked again" if not main_reach else stale if main_up else "Its model is not loaded") + ". Press to load it and read the conversation into Slot 1 (also turns it on and gives it Focus)")
    learning = "" if main_up else C.BESIDE["learn_view"].training_on(mpid)
    prep = (f"""<span class="cv-mid">Preparing</span>""" if pj.get("running")
            else """<span class="cv-mid">answering</span>""" if answering
            else """<span class="cv-dim" title="Its machine is asked whether the next message would start at once">checking</span>""" if is_prepared and not asked
            else f"""<span class="cv-dim" title="{C._esc(f"The conversation was read in, but its machine cannot say whether the next message starts at once: {check['why']}")}">not confirmed</span>{go}""" if is_prepared and check["ok"] is None
            else f"""<span class="cv-ok" title="Its machine says: the next message starts at once. Slot 1 holds {check["held"]:,} of the {check["of"]:,} tokens it begins with">Ready</span>""" if is_prepared
            else f"""<span class="cv-bad" title="{C._esc(main_err)}">{"offline" if "is not answering" in main_err else "node error"}</span>{go}""" if not main_reach
            else (f"""<span class="cv-mid" title="{C._esc(f"Its machine is busy: {learning}")}">learning</span>""" if learning else "") + go)
    head_row = f"""<div class="cv-ctl-head"><b>{C._esc(ai_name)}</b>{on_btn}{foc_btn}{prep}<span class="{tok_cls}" title="How full Slot 1's context is, estimated ({tok_pct}%)">{tok_used / 1000:.1f}K/{tok_cap // 1000}K</span>{C.AVATAR.fold_html(fid, t, user)}<button type="button" class="cv-ib" onclick="UI_toggleToolbar('cv-rightbar')" title="Hide this side">&#x2715;</button></div>"""
    more = (C._btn("Offload", "talk_offload", "ui-btn cv-small cv-danger", **acts_to, confirm="Unload its models and cancel what is running?", title="Unload its models and cancel what is running") if main_up else "") + C._btn("Nudge", "tessa_nudge", "ui-btn cv-small", **acts_to, title="Have Slot 0 look now at branches that stopped or hang") + C._btn(ov_lbl, "tessa_override", ov_cls, **acts_to, title="For the next message only: Auto, Tool Loop, Deep Reason or Chat Only")
    more += f"""<button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-bottombar')" title="Opened runs, logs and history, in the bottom bar">Logs</button>{lr_chip}{C.AVATAR.menu_html(fid, t, user, on=True)}"""

    if pj.get("running"):
        el = int(time.time() - (pj.get("started") or time.time()))
        one_line, line_cls = f"&#x23F3; {C._esc(pj.get('stage') or 'preparing ...')} ({el}s)", "cv-mid"
    elif main_err and not main_up:
        one_line, line_cls = C._esc(f"Model stopped: {main_err}. Press Prepare to load it again" if main_reach else main_err), "cv-err"
    elif pj.get("result") and (not pj.get("ok") or is_prepared and asked and check["ok"] and time.time() - pj["at"] < 60):   # that it went well is said for a minute and only while it still holds, a failure until the next try
        one_line, line_cls = C._esc(pj["result"][:110]), ("cv-ok" if pj.get("ok") else "cv-err")
    else:
        one_line, line_cls = "", "cv-dim"

    full_tip = str(pj.get("result") or one_line or "")
    status_line = f"""<div id="cv-warm-{C._elid(cid)}" class="{line_cls} cv-link" onclick="UI_toggleToolbar('cv-bottombar', true)" style="font-size:.68rem;margin-top:.18rem;{"overflow-wrap:anywhere" if line_cls == "cv-err" else "white-space:nowrap;overflow:hidden;text-overflow:ellipsis"}" title="{C._esc(full_tip)} (Tap to open &amp; copy full message in Bottom Toolbar)">{one_line}</div>""" if one_line else f"""<div id="cv-warm-{C._elid(cid)}" class="cv-dim" style="font-size:.68rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div>"""

    slots_panel = _slots_panel(cid, fid, user, is_adm, mpid, main_sv if main_up else None, main_slots, tok_cap, more)
    active_any = bool(C.AV.executive.now) or any(r.meta.get("state") in C.LIVE and r.meta.get("notify_cid") == cid for r in C.AV.director.runs.values())
    sec_p = 3 if (pj.get("running") or active_any) else 15
    ctl_url = f"""{C._P}/tessa_ctl?face={C.quote(fid)}&amp;host={C.quote(c.host)}"""
    poll = f"""hx-get="{ctl_url}" hx-trigger="every {sec_p}s, cv-refresh" hx-swap="outerHTML" """ if (pj.get("running") or exec_on or focused or active_any) else f"""hx-get="{ctl_url}" hx-trigger="cv-refresh" hx-swap="outerHTML" """
    return f"""<div id="cv-tessa-ctl" class="cv-static-ctl" data-tags="tessa:status tessa:tasks" {poll}>{head_row}{status_line}{slots_panel}</div>"""



import hashlib

CORE_KV_JOBS: dict = {}   # acct -> {"running": bool, "stage": str, "started": float, "error": str}
PREPARE_JOBS: dict = {}   # cid -> {"running": bool, "stage": str, "started": float, "result": str, "ok": bool}
LIVE_RESIDENCY: dict = {} # cid -> {"main": str, "at": float}
PREPARE_LOG: dict = {}    # cid -> [recent status/prepare log lines for Bottom Toolbar]
LAST_ROUTE: dict = {}     # cid -> what the latest answer did: the newest entry of TURN_LOG
TURN_LOG: dict = {}       # cid -> [the last 20 answers: what each started, how much was in the cache, its times]
HIDDEN_HISTORY: dict = {} # cid -> cutoff timestamp for Clear History in Bottom Toolbar


def _append_log(cid: str, msg: str):
    arr = PREPARE_LOG.setdefault(cid, [])
    arr.append(f"[{time.strftime('%H:%M:%S')}] {msg}")
    if len(arr) > 40: del arr[:-40]

def _stream_kv_meta_path(acct: str):
    return C.DATA / f"""stream_kv_{acct or "primary"}.json"""

def _stream_kv_filename(acct: str, slots: int = 0, kv_pool: str = "split") -> str:
    sfx = f"__s{slots}_{kv_pool}" if slots else ""
    return f"""stream__{acct or "primary"}{sfx}.bin"""

def _fmt_runtime(sec: float) -> str:
    s = max(0, int(sec))
    if s < 60: return f"{s}s"
    m, s = divmod(s, 60)
    return f"{m}m{s:02d}s" if m < 60 else f"{m // 60}h{m % 60:02d}m"

def _estimate_stream_tokens(spec: dict, t: dict, user: str) -> tuple:
    """Estimates (used_tokens, max_ctx_tokens) for the current interactive stream (system + today's recalled messages)."""
    try:
        sys_txt = _core_system_text(spec, t, user)
        rec_msgs = C.COLLAB.recalled(t, user) if C.COLLAB.is_stream(t["id"]) else (t.get("messages") or [])
        chars = len(sys_txt) + sum(len(str(m.get("content") or "")) + len(str(m.get("ctx_note") or "")) + len(str(m.get("turn_note") or "")) + 24 for m in rec_msgs if m.get("role") in ("user", "assistant"))
        used_tok = max(0, chars // 4)
    except Exception:
        used_tok = 0
    cap_tok = int((t.get("inputs") or {}).get("num_ctx") or 32768)
    return used_tok, max(4096, cap_tok)

def _core_kv_meta_path(acct: str):
    return C.DATA / f"""core_kv_{acct or "primary"}.json"""

def _arranged_stream_prefix(spec: dict, t: dict, user: str) -> tuple:
    """Exact (static_system_text, arranged_messages) sent on Slot 1 by ai_user_turn.json.
    Includes ctx_note, turn_note, seen, [via STT], and start-level blocks so Prepare's Stream KV matches Turn N+1 byte-for-byte!"""
    ins = C._turn_inputs(spec, t, user, think=False)
    pl_id = C._pipe(spec, t)
    pl = C.AV.lib.get("pipeline", pl_id) if C.AV.lib.has("pipeline", pl_id) else {}
    arch_id = ins.get("architecture_block") or ((pl.get("params") or {}).get("architecture_block") or {}).get("default") or ""
    arch_txt = str(C.AV.lib.get("context", arch_id).get("text") or "") if arch_id and C.AV.lib.has("context", arch_id) and not any(b.get("id") == arch_id for b in ins.get("blocks") or []) else ""   # once only, as in ai_user_turn: a block list that holds it already places it
    base_sys = "\n\n".join(x for x in (str(ins.get("system") or ""), arch_txt) if x.strip())
    st_txt, arr_msgs, _ = C.STEPS.arrange(C.AV.lib, ins.get("blocks"), base_sys, ins.get("messages") or [], ins.get("fill"), owner=user, include_known=False)
    return st_txt, arr_msgs

def _stream_inputs(spec: dict, t: dict, user: str) -> dict:
    """What a turn of the conversation really runs with: its inputs over the pipeline's own defaults. Whatever loads the model ahead of a turn asks with these, or the turn finds a server of another layout (context, slots, shared or split) and has it loaded again."""
    return {**{k: x["default"] for k, x in (C.AV.lib.get("pipeline", C._pipe(spec, t)).get("params") or {}).items() if x.get("default") is not None}, **C._turn_inputs(spec, t, user, think=False)}

def _core_system_text(spec: dict, t: dict, user: str) -> str:
    """Exact static system prompt sent on Slot 1 (matches ai_user_turn.json: system + architecture_block + arranged system blocks)."""
    return _arranged_stream_prefix(spec, t, user)[0]

def _stream_warm_opts(b: dict, ins: dict) -> dict:
    """Single source of truth for stream warm options used by BOTH Prepare and Build / Finalize Core KV so n_stream (slots + kv_pool) always matches."""
    base_o = {k: v for k, v in (b.get("body", {}).get("options") or {}).items() if k != "portal_total_ctx"}
    req_slots = int(ins.get("at_once") or 0) or int(base_o.get("parallel") or 0) or 4
    per_ctx = int(ins.get("num_ctx") or 0) or int(base_o.get("num_ctx") or 0) or 32768
    kv_t = str(ins.get("kv_cache_type") or ins.get("kv_type") or base_o.get("kv_cache_type") or "").strip().lower() or "q8_0"
    kv_pool = str(ins.get("kv_pool") or base_o.get("kv_pool") or "").strip().lower()
    return {
        **base_o,
        "portal_plan": True,
        "min_slots": req_slots,
        "parallel": req_slots,
        "num_ctx": per_ctx,
        "kv_cache_type": kv_t,
        **({"kv_pool": kv_pool} if kv_pool else {}),
        **({"lora_paths": ins["loras"]} if ins.get("loras") else {}),
    }

async def _fitted_stream_warm_opts(p: dict, asset: str, b: dict, ins: dict) -> dict:
    """Runs Portal's fit solver with the actual stream options (num_ctx, parallel, kv_pool, kv_cache_type) so the node receives a memory-fitted plan rather than an unscaled raw cap. With one context shared by all slots, that context is asked to be large enough for a task branch too (branch_num_ctx)."""
    opts = _stream_warm_opts(b, ins)
    longest = max(opts["num_ctx"], int(ins.get("branch_num_ctx") or 0)) if opts.get("kv_pool") == "unified" else opts["num_ctx"]
    fit_mod = getattr(C.ROLES, "fit", None)
    if fit_mod and not p.get("speaks"):
        try:
            pl = await fit_mod.plan_for(p, "chat", asset, {"options": opts}, resources=getattr(C.AV, "resources", None))
            ov = (pl or {}).get("override") or {}
            if ov:
                opts = {**opts, **ov, "req_num_ctx": longest, "min_slots": opts["min_slots"], **({"kv_pool": opts["kv_pool"]} if opts.get("kv_pool") else {}), **({"portal_total_ctx": max(int(ov["portal_total_ctx"]), longest)} if ov.get("portal_total_ctx") and opts.get("kv_pool") == "unified" else {})}
        except Exception:
            pass
    return opts

async def _live_topology(p: dict, asset: str, ins: dict) -> tuple:
    """Reads live (slots, kv_pool) from the node's running service so Core KV files are keyed to exact llama.cpp n_stream topology."""
    fallback_pool = "unified" if str(ins.get("kv_pool") or "").strip().lower() == "unified" else "split"
    try:
        svcs = (await C.PROV.machine(p, "GET", "/services", timeout=8.0)).get("services") or []
        sv = next((x for x in svcs if x.get("model") == asset and x.get("status") == "up"), None)
        if not sv: sv = next((x for x in svcs if str(x.get("name") or "").startswith("llama:") and x.get("status") == "up"), None)
        if sv:
            return int(sv.get("slots") or 0), str(sv.get("kv_pool") or fallback_pool).strip().lower()
    except Exception:
        pass
    return 0, fallback_pool

async def next_starts(spec: dict, t: dict, user: str, p: dict, asset: str) -> dict:
    """Asks the machine whether the next message would start at once: the request a turn makes, without its message. {"ok": True | False | None (it cannot say), "why", "held", "of"}. "Ready" is shown only on a True."""
    ins, (system, msgs) = _stream_inputs(spec, t, user), _arranged_stream_prefix(spec, t, user)
    try: got = await C.PROV.machine(p, "POST", "/api/cache/check", body={"model": asset, "think": False, "messages": [*([{"role": "system", "content": system}] if system else []), *msgs], "options": {"id_slot": 1, **{k: ins[k] for k in ("num_ctx", "kv_pool") if ins.get(k)}, **({"lora_paths": ins["loras"]} if ins.get("loras") else {})}}, timeout=20.0)
    except C.PROV.ProviderError as e: return {"ok": None, "why": str(e), "held": 0, "of": 0}
    return {**got, "ok": None if got["why"].startswith("it is not known") else got["ok"]}

def _look_ahead(cid: str, key: tuple, spec: dict, t: dict, user: str, p: dict, asset: str):
    """next_starts beside the page: its answer is kept with what it was asked for (key), and the bar draws itself again when it comes."""
    LIVE_RESIDENCY.setdefault(cid, {})["check"] = {**(LIVE_RESIDENCY[cid].get("check") or {}), "asking": time.time()}
    async def go():
        was = LIVE_RESIDENCY[cid].get("check") or {}
        LIVE_RESIDENCY[cid]["check"] = now = {**await next_starts(spec, t, user, p, asset), "key": key, "t": time.time()}
        if (was.get("key"), was.get("ok")) != (key, now["ok"]): await C._push_changed(user, "tessa:status")
    C._spawn(go())

async def _slot_holds(p: dict, asset: str, sig: str) -> int:
    """How many tokens Slot 1 of a loaded model holds of exactly this conversation; 0 when it holds something else, or its machine cannot say."""
    try: sv = next((x for x in (await C.PROV.machine(p, "GET", "/services", timeout=8.0)).get("services") or [] if x.get("model") == asset and x.get("status") == "up"), {})
    except C.PROV.ProviderError: return 0
    m = (sv.get("slot_meta") or {}).get("1") or {}
    return int(m.get("n_tokens") or 0) if m.get("valid") and m.get("sig") == sig else 0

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
    kv_pool = str(_stream_inputs(spec, t, user).get("kv_pool") or "split").strip().lower()
    h = hashlib.sha256(f"{model}|{loras}|{kv_pool}|{st_txt}".encode("utf-8")).hexdigest()[:16]
    return h, model, st_txt

def _stream_state_sig(spec: dict, t: dict, user: str) -> tuple:
    """Canonical two-sided KV fingerprint for Slot 1: (stream_sig, core_hash, st_txt, arr_msgs).
    Changes immediately if ANY user/assistant message in today's stream is added/edited/deleted OR if identity/blocks/Reach/model/kv_pool changes."""
    st_txt, arr_msgs = _arranged_stream_prefix(spec, t, user)
    clean_msgs = [{"role": m["role"], "content": str(m.get("content") or "")} for m in arr_msgs if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()]
    ident = C.COLLAB.ident_of(t)
    model = str(ident.get("model") or "")
    loras = ",".join(ident.get("loras") or [])
    kv_pool = str(_stream_inputs(spec, t, user).get("kv_pool") or "split").strip().lower()
    core_h = hashlib.sha256(f"{model}|{loras}|{kv_pool}|{st_txt}".encode("utf-8")).hexdigest()[:16]
    stream_sig = hashlib.sha256((core_h + "|" + json.dumps(clean_msgs, ensure_ascii=False)).encode("utf-8")).hexdigest()[:16]
    return stream_sig, core_h, st_txt, clean_msgs

def invalidate_stream_kv(cid: str, reason: str = "stream changed", notify_magpie: bool = True):
    """Immediately flips Portal's stream state to NOT prepared (`Cache Stale`) and notifies Magpie to mark Slot 1 invalid."""
    st_entry = LIVE_RESIDENCY.setdefault(cid, {})
    st_entry["prepared"] = False
    st_entry["prepared_sig"] = ""
    st_entry["stale_reason"] = reason
    mpid, masset = st_entry.get("main_pid") or "", st_entry.get("main_asset") or ""
    if notify_magpie and mpid and C.AV.lib.has("provider", mpid):
        p = C.AV.lib.get("provider", mpid)
        if not p.get("speaks"):
            async def _ping_inv():
                try:
                    await C.PROV.machine(p, "POST", "/api/cache/invalidate", body={"model": masset, "slot": 1, "reason": reason}, timeout=4.0)
                    C._recheck(mpid)
                except Exception:
                    pass
            C._spawn(_ping_inv())

async def sync_stream_sig(spec: dict, t: dict, user: str, n_tokens: int = None):
    """After a clean Slot 1 turn completes, advances Portal AND Magpie Slot 1's canonical `stream_sig` in lockstep."""
    cid = t["id"]
    cur_sig, _, _, _ = _stream_state_sig(spec, t, user)
    mpid, masset = _configured_targets(t)
    st_entry = LIVE_RESIDENCY.setdefault(cid, {})
    st_entry["prepared"] = True
    st_entry["prepared_sig"] = cur_sig
    st_entry["stale_reason"] = ""
    st_entry["synced_at"] = time.time()
    if mpid: st_entry["main_pid"] = mpid
    if masset: st_entry["main_asset"] = masset
    if mpid and C.AV.lib.has("provider", mpid):
        p = C.AV.lib.get("provider", mpid)
        if not p.get("speaks"):
            try:
                await C.PROV.machine(p, "POST", "/api/cache/mark_sig", body={"model": masset, "slot": 1, "sig": cur_sig, **({"n_tokens": int(n_tokens)} if n_tokens is not None else {})}, timeout=4.0)
            except Exception:
                pass

CACHE_QUIET_S = 180.0   # how long a machine may be out of touch while it builds a context file before the build counts as lost: a small one reading a long prefix answers nothing else for a while

async def build_cache(p: dict, body: dict, on=None) -> dict:
    """Has a machine read a prefix into a slot and keep it as a context file (Magpie core_finalize), without holding one request open for it: the machine works on by itself and is asked how far it is. on("6144 of 9003 tokens") as it goes. A Magpie from before that answers only once it is done."""
    got = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={**body, "background": True}, timeout=1800.0)
    if not got.get("started"): return got
    heard = time.time()
    while True:
        await asyncio.sleep(2.0)
        try: st = await C.PROV.machine(p, "GET", f"/api/cache/core_state?file={C.quote(got['file'])}", timeout=20.0)
        except C.PROV.ProviderError as e:
            if time.time() - heard > CACHE_QUIET_S: raise RuntimeError(f"no word from {p.get('name') or p['id']} for {CACHE_QUIET_S:.0f} s while it built {got['file']} ({e}); it may still finish: Build again picks up what is done")
            C.PROV.forget(p["id"])
            continue
        heard = time.time()
        if st["state"] == "none": raise RuntimeError(f"""{p.get("name") or p["id"]} was restarted while it built {got["file"]}: build it again""")
        if st["state"] == "done":
            if st.get("error"): raise RuntimeError(st["error"])
            return st["result"]
        if on and st.get("of"): await on(f"""{st["read"]} of {st["of"]} tokens""")

async def refresh_stream(user: str, cid: str) -> str:
    """The live conversation read into Slot 1 again, at the lowest priority: only when nothing is being answered, and given up when an answer comes in between. For the executive look and other work of the AI itself; a person uses Prepare."""
    t, res = C._talk(user, cid), LIVE_RESIDENCY.get(cid) or {}
    spec = C._conv_spec(C.AV.lib.get("face", t["face"]), t=t)
    if C._working(t): return "an answer is under way: it reads the conversation itself"
    if (PREPARE_JOBS.get(cid) or {}).get("running"): return "Prepare is running already"
    if not res.get("main_pid") and (pin := C._pins(spec, t).get("main") or {}).get("provider") and any(x.get("model") == pin["asset"] and x.get("status") == "up" for x in (await C.PROV.machine(C.AV.lib.get("provider", pin["provider"]), "GET", "/services", timeout=8.0)).get("services") or []): res = LIVE_RESIDENCY.setdefault(cid, {"main_pid": pin["provider"], "main_asset": pin["asset"]})   # loaded before the portal was restarted
    if not (res.get("main_pid") and C.AV.lib.has("provider", res["main_pid"])): return "no model is loaded for this conversation: a person presses Prepare for that"
    sig, _, system, msgs = _stream_state_sig(spec, t, user)
    if res.get("prepared") and res.get("prepared_sig") == sig: return "the cache is up to date"
    p, acct = C.AV.lib.get("provider", res["main_pid"]), t.get("ai") or "primary"
    slots, pool = await _live_topology(p, res["main_asset"], {})
    fn = _stream_kv_filename(acct, slots, pool)
    async def go():
        got = await build_cache(p, {"slot": 1, "model": res["main_asset"], "think": False, "yield": True, "messages": [{"role": "system", "content": system}, *msgs], "filename": fn, "stream_sig": sig})
        if got.get("saved"):
            C.BI.write_json_atomic(_stream_kv_meta_path(acct), {"hash": sig, "msgs": len(msgs), "n_saved": got.get("n_saved"), "file": fn, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
            LIVE_RESIDENCY.setdefault(cid, {}).update(prepared=True, prepared_sig=sig, stale_reason="")
        _append_log(cid, f"""cache refresh: {f"{got['n_saved']} tokens on Slot 1" if got.get("saved") else got.get("reason")}""")
        await C._push_changed(user, "tessa:status")
    C._spawn(go())
    return "reading it in the background"

async def warm_stream(user: str, cid: str) -> str:
    """The conversation's model loaded where it last was (or would be placed) and what a new turn starts with read into Slot 1: Prepare without anybody pressing it, for the night's new day."""
    t = C._talk(user, cid)
    spec = C._conv_spec(C.AV.lib.get("face", t["face"]), t=t)
    ins, pins = _stream_inputs(spec, t, user), C._pins(spec, t)
    need = (C.AV.lib.get("pipeline", C._pipe(spec, t)).get("roles") or {}).get("main") or {"needs": ["chat"]}
    b = await C.ROLES.place(C.AV.lib, "main", need, C._cands("main", C._profiles(C.AV.lib.get("face", t["face"]))), pins.get("main"), {}, user)
    p, asset, acct = C.AV.lib.get("provider", b["provider"]), b["asset"], t.get("ai") or "primary"
    if p.get("speaks"): return f"""{p.get("name") or p["id"]} keeps no context between turns: nothing to read ahead"""
    await C.PROV.warm(p, "chat", asset, {"options": await _fitted_stream_warm_opts(p, asset, b, ins)})
    slots, pool = await _live_topology(p, asset, ins)
    sig, core, system, msgs = _stream_state_sig(spec, t, user)
    core_fn = _core_kv_filenames(acct, slots, pool)[1]
    got = await build_cache(p, {"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": system}, *msgs], "filename": _stream_kv_filename(acct, slots, pool) if msgs else core_fn, "stream_sig": sig})
    if not got.get("saved"): raise RuntimeError(got.get("reason") or "it was not read")
    if not msgs: _core_kv_save_meta(acct, core, str(C.COLLAB.ident_of(t).get("model") or ""), got, p["id"])
    LIVE_RESIDENCY.setdefault(cid, {}).update(main_pid=p["id"], main_asset=asset, main_slots=slots, prepared=True, prepared_sig=sig, stale_reason="", synced_at=time.time())
    C._recheck(p["id"])
    return f"""{got.get("n_saved", "?")} tokens on {p.get("name") or p["id"]}"""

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
    """In AI User settings: shows live Core Identity KV build progress/errors or match status + Build / Finalize Core KV button (day/stream clearing lives in Day Rollover & Bottom Toolbar)."""
    t, user = C._current(c.request, c.face, c.tab), C._user(c.request)
    cid, fid, spec = t["id"], c.face["id"], C._conv_spec(c.face)
    cls, lbl, detail, running = _core_kv_status(spec, t, user)
    poll = _again(c, 3) if running and c.key else ""
    btn = C._btn("Build / Finalize Core KV", "tessa_finalize", "ui-btn", face=fid, cid=cid, title="Loads the model if not running, pre-fills core identity system blocks on Slot 1, and saves core__<acct>__interactive.bin") if not running else ""
    return f"""<div class="row" style="flex-wrap:wrap;gap:.4rem" {poll}><span id="cv-core-kv-chip-{C._elid(cid)}" class="chip {cls}">{C._esc(lbl)}</span>{btn}<span id="cv-core-kv-{C._elid(cid)}" class="{"cv-err" if cls == "cv-bad" else "cv-dim"}">{C._esc(detail)}</span></div>"""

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
    t = C._talk(user, cid)
    if pid := _configured_targets(t)[0]: C._recheck(pid)   # a machine marked as down is asked again now, not when its waiting time is over
    spec, sid = C._conv_spec(face, t=t), f"""cv-warm-{C._elid(cid)}"""
    is_stream = C.COLLAB.is_stream(t["id"])
    ins0 = _stream_inputs(spec, t, user)
    PREPARE_JOBS[cid] = {"running": True, "stage": "loading the model ...", "started": time.time(), "result": "", "ok": True}

    async def _stage(msg: str):
        PREPARE_JOBS[cid]["stage"] = msg
        try: await C.WS.send_personal_message(_span(sid, msg, cls="cv-mid"), user)
        except Exception: pass

    async def _active_warm(p: dict, cap: str, asset: str, body: dict, hold, label: str, expected_s: float):
        """Engine-Liveness Watchdog for Prepare: monitors GPU+RAM growth & live process state via /control/status so AMD APU / slow-SSD loads are never falsely killed."""
        check_s = max(45.0, min(2.0 * max(25.0, expected_s), expected_s + 60.0))
        hard_cap_s = max(360.0, check_s * 2.5)
        pn = p.get("name") or p["id"]
        for attempt in range(2):
            task = asyncio.create_task(C.PROV.warm(p, cap, asset, body, hold=hold))
            t0 = time.time()
            last_mem, stall_hits = 0.0, 0
            try:
                while not task.done():
                    el = time.time() - t0
                    try:
                        cs = await C.PROV.machine(p, "GET", "/control/status", timeout=6.0)
                        svcs = cs.get("services") or []
                        live_j = [j for j in (cs.get("requests") or []) if j.get("phase") not in ("done", "error", "cancelled")]
                        sv = next((x for x in svcs if x.get("model") == asset), None)
                        rss = float((sv or {}).get("rss_gb") or 0.0)
                        gpu_g = float((cs.get("memory") or {}).get("gpu_used_gb") or 0.0)
                        tot_mem = max(rss, gpu_g)
                        st_s = (sv or {}).get("status") or "starting"
                        await _stage(f"{label} ({el:.0f}s | {pn}: {st_s}, GPU {gpu_g:.1f}GB, {len(live_j)} job)")
                        if el > hard_cap_s:
                            stall_hits = 99
                        elif el > check_s:
                            if tot_mem > last_mem + 0.15 or (sv and st_s == "starting" and sv.get("pid")):
                                last_mem, stall_hits = tot_mem, 0
                            else:
                                stall_hits += 1
                        if stall_hits >= 5:
                            task.cancel()
                            if attempt == 0:
                                await _stage(f"{label}: stalled after {el:.0f}s on {pn} - clearing stuck jobs & retrying ...")
                                try: await C.PROV.machine(p, "POST", "/control/kill", {"scope": "requests"}, timeout=8.0)
                                except Exception: pass
                                if sv and sv.get("name"):
                                    try: await C.PROV.machine(p, "POST", f"/services/{C.quote(sv['name'])}/kill", {}, timeout=10.0)
                                    except Exception: pass
                                await asyncio.sleep(1.5)
                                break
                            raise RuntimeError(f"{label} wedged on {pn} after {el:.0f}s (status={st_s}, GPU={gpu_g:.1f}GB, rss={rss:.1f}GB) - auto-recovery also stalled")
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass
                    await asyncio.sleep(2.5)
                if task.done():
                    return await task
            finally:
                if not task.done(): task.cancel()
        raise RuntimeError(f"{label} failed after active recovery retry on {pn}")

    async def _warm_main(p: dict, asset: str, warm_opts: dict):
        # Estimate cold vs warm load time from live /services + resources.db so active check adapts automatically!
        exp_s = 30.0
        try:
            svcs = (await C.PROV.machine(p, "GET", "/services", timeout=6.0)).get("services") or []
            already = any(x.get("model") == asset and x.get("status") == "up" for x in svcs)
            exp_s = 45.0 if already else 120.0
        except Exception:
            pass
        return await _active_warm(p, "chat", asset, {"options": warm_opts}, hold={"by": user}, label=f"Main {asset[:22]}", expected_s=exp_s)

    # Capture current focused project / open center tab while request is live so Prepare can seed an initial distinct state message before warming Stream KV
    prep_proj, prep_ptab = "", ""
    if is_stream:
        try:
            st_tb = C._tabs(await C.TM._load(request), user)["tabs"].get(face["id"]) or {}
            prep_proj, prep_ptab = st_tb.get("project", ""), st_tb.get("ptab", "")
        except Exception:
            pass

    async def both():
        try:
            if is_stream:
                t_now = C._talk(user, cid)
                psig, pnote = C.COLLAB.project_state_note(t_now, user, prep_proj, ptab=prep_ptab)
                if pnote:
                    st_m = C._msg("user", pnote, user_name="system", badge="prepared state", project=prep_proj, ptab=prep_ptab, ctx_sig=psig)
                    t_now["messages"].append(st_m)
                    C._talk_save(user, {**t_now, "changed": time.time()})
                    try:
                        await C.WS.send_personal_message(C._cm(t_now["face"]).append_message_html(cid, st_m, viewer_name=user), user)
                    except Exception:
                        pass
            t_cur = C._talk(user, cid)
            ins = _stream_inputs(spec, t_cur, user) if is_stream else C._turn_inputs(spec, t_cur, user, think=False)
            pins = C._pins(spec, t)
            if is_stream:
                pl_id = C._pipe(spec, t)
                pl = C.AV.lib.get("pipeline", pl_id)
                need = (pl.get("roles") or {}).get("main") or {"needs": ["chat"]}
                b = await C.ROLES.place(C.AV.lib, "main", need, C._cands("main", face.get("profiles", [])), pins.get("main"), face.get("case") or {}, user)
                p, asset = C.AV.lib.get("provider", b["provider"]), b["asset"]
                warm_opts = await _fitted_stream_warm_opts(p, asset, b, ins)
                t0 = time.time()
                w = await _warm_main(p, asset, warm_opts)
                live_slots_n, live_pool = await _live_topology(p, asset, ins)
                live_slots = str(live_slots_n) if live_slots_n else "?"
                LIVE_RESIDENCY.setdefault(cid, {}).update(main_pid=p["id"], main_asset=asset, main_slots=live_slots_n, main=f"""main: {asset[:18]}@{p.get("name") or p["id"]} ({live_slots}s)""")
                await _stage(f"""2/3 restoring Core KV ({live_slots} slots, {live_pool}) on Slot 1 ...""")
                acct = t.get("ai") or "primary"
                inter_fn, core_fn = _core_kv_filenames(acct, live_slots_n, live_pool)
                kv_note = ""
                try:
                    cur_sig, cur_h, st_txt, rec_msgs = _stream_state_sig(spec, C._talk(user, cid), user)
                    cur_m = str(C.COLLAB.ident_of(t).get("model") or "")
                    inter_txt = st_txt.strip()   # unified messages[0] shared identically by Slot 1 AND cloned Slot 2+ branches!
                    meta_p = _core_kv_meta_path(acct)
                    meta_ok = False
                    if meta_p.exists():
                        try: meta_ok = (json.loads(meta_p.read_text()).get("hash") == cur_h)
                        except Exception: pass
                    rr = {"restored": False}
                    held = await _slot_holds(p, asset, cur_sig) if rec_msgs else 0
                    if held: rr, kv_note = {"restored": True}, f"Slot 1 holds the conversation already ({held} tok)"
                    elif meta_ok:
                        for cand_fn in dict.fromkeys((core_fn, inter_fn)):
                            rr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": cand_fn, "stream_sig": cur_sig if not rec_msgs else ""}, timeout=25.0)
                            if rr.get("restored"): break
                    if held: pass
                    elif rr.get("restored"):
                        kv_note = "Core KV restored"
                    else:
                        why_w = "identity updated" if not meta_ok else ("n_stream mismatch" if rr.get("mismatch") else f"building {live_slots}s {live_pool}")
                        await _stage(f"""2/3 warming Slot 1 Core KV ({why_w}) ...""")
                        fres = await build_cache(p, {"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}], "filename": core_fn, "stream_sig": cur_sig if not rec_msgs else ""}, on=lambda far: _stage(f"2/3 Core KV: {far} ..."))
                        if fres.get("gave_way"): held, kv_note = 1, "your message came first and read it itself"
                        elif fres.get("saved"):
                            _core_kv_save_meta(acct, cur_h, cur_m, fres, b["provider"])
                            kv_note = f"""Core KV warmed ({fres.get("n_saved", "?")} tok)"""
                        else:
                            kv_note = f"""Core KV failed ({fres.get("reason") or rr.get("reason") or "check logs"})"""
                    if rec_msgs and not held:
                        s_fn = _stream_kv_filename(acct, live_slots_n, live_pool)
                        s_meta_p = _stream_kv_meta_path(acct)
                        s_ok = False
                        if s_meta_p.exists():
                            try: s_ok = (json.loads(s_meta_p.read_text()).get("hash") == cur_sig)
                            except Exception: pass
                        sr = {"restored": False}
                        if s_ok:
                            await _stage(f"3/3 restoring Current Stream KV ({len(rec_msgs)} msgs) ...")
                            sr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": s_fn, "stream_sig": cur_sig}, timeout=30.0)
                        if sr.get("restored"):
                            kv_note += f" + Stream KV restored ({len(rec_msgs)} msgs)"
                        else:
                            await _stage(f"3/3 warming Current Stream KV delta ({len(rec_msgs)} msgs) ...")
                            sfres = await build_cache(p, {"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}, *rec_msgs], "filename": s_fn, "stream_sig": cur_sig}, on=lambda far: _stage(f"3/3 conversation: {far} ..."))
                            if sfres.get("gave_way"): held, kv_note = 1, "your message came first and read it itself"
                            elif sfres.get("saved"):
                                C.BI.write_json_atomic(s_meta_p, {"hash": cur_sig, "msgs": len(rec_msgs), "n_saved": sfres.get("n_saved"), "file": s_fn, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
                                kv_note += f""" + Stream KV warm ({sfres.get("n_saved", "?")} tok, {len(rec_msgs)} msgs)"""
                            else:
                                kv_note += " + Stream KV delta skipped"
                except Exception as e:
                    kv_note = f"Core KV failed ({type(e).__name__}: {e})"
                C._recheck(p["id"])
                if hasattr(C.AV, "executive"):
                    ex = C.AV.executive
                    ex.set_lifecycle("focused", user=user, cid=t["id"])
                    # Keep Slot 0 dormant (0 tokens) when idle so a cold executive tick does NOT contend with Slot 1's first user message!
                    if not ex.active_runs():
                        ex._just_started = False
                kv_ok_now = ("Core KV failed" not in kv_note) and ("Stream KV delta skipped" not in kv_note)
                if kv_ok_now and "came first" not in kv_note:   # what was done is not proof: the machine is asked, and what is still missing is read once more
                    now = await next_starts(spec, t_cur := C._talk(user, cid), user, p, asset)
                    if now["ok"] is False:
                        await _stage(f"""reading what is missing ({now["why"]}) ...""")
                        await build_cache(p, {"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}, *rec_msgs], "filename": _stream_kv_filename(acct, live_slots_n, live_pool), "stream_sig": cur_sig}, on=lambda far: _stage(f"reading what is missing: {far} ..."))
                        now = await next_starts(spec, t_cur, user, p, asset)
                    if now["ok"] is False: raise RuntimeError(f"""not ready: {now["why"]}""")
                    LIVE_RESIDENCY.setdefault(cid, {})["check"] = {**now, "key": (cur_sig, next((s.get("loaded_at") for s in (await C.PROV.machine(p, "GET", "/services", timeout=8.0)).get("services") or [] if s.get("model") == asset), None)), "t": time.time()}
                    kv_note += f"""; the next message starts at once ({now["held"]:,} of {now["of"]:,} tokens held)""" if now["ok"] else ""
                if "came first" not in kv_note: LIVE_RESIDENCY.setdefault(cid, {}).update(prepared=kv_ok_now, prepared_sig=(cur_sig if kv_ok_now else ""), stale_reason=("" if kv_ok_now else kv_note))
                got = {"main": {"provider": p.get("name") or p["id"], "asset": asset, "seconds": round(time.time() - t0, 1), "read_ahead": "restored" in kv_note or "already" in kv_note, "how": f"""{live_slots} parallel slot(s); {kv_note or w.get("how", "")}"""}}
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
            PREPARE_JOBS[cid] = {"running": False, "stage": "", "started": 0.0, "result": words, "ok": ok, "at": time.time()}
            _append_log(cid, words)
            return got
        except Exception as e:
            PREPARE_JOBS[cid] = {"running": False, "stage": "", "started": 0.0, "result": f"Prepare failed: {type(e).__name__}: {e}", "ok": False}
            _append_log(cid, PREPARE_JOBS[cid]["result"])
            try:
                cur_t = C._talk(user, cid)
                C._talk_save(user, {k: v for k, v in cur_t.items() if k != "focus"})
                if hasattr(C.AV, "executive") and C.COLLAB.is_stream(cid):
                    C.AV.executive.set_lifecycle("off", user=user, cid=cid)
            except Exception:
                pass
            raise
    C._talk_save(user, {**t, "focus": True})
    _later(sid, user, both)
    return imr.raw(_span(sid, "loading the model ...", cls="cv-mid"))

async def _h_let_go(request, payload, imr):
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    C._talk_save(user, {k: v for k, v in t.items() if k != "focus"})
    PREPARE_JOBS.pop(cid, None)
    if hasattr(C.AV, "executive") and C.COLLAB.is_stream(t["id"]):
        C.AV.executive.set_lifecycle("background", user=user, cid=t["id"])
    for p in C.AV.lib.list("provider"):
        if not p.get("speaks"):
            try: await C.PROV.machine(p, "POST", "/warm/let_go", body={}, timeout=8.0)
            except Exception: pass
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.raw(_span(f"""cv-warm-{C._elid(cid)}""", "focus released (background mode)"))

async def _h_offload(request, payload, imr):
    """Offload: stops all active stream runs, cancels any stuck Magpie requests, releases focus, saves KV, and stops/kills every loaded main llama service cleanly without restarting Magpie."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    for r in list(C.AV.director.runs.values()):
        if r.meta.get("state") in C.LIVE and (r.meta.get("notify_cid") == cid or r.id == t.get("pending") or r.plan.get("id") in ("executive_tick", "ai_user_branch", "tessa_branch")):
            try: C.AV.director.stop(r.id, now=True)
            except Exception: pass
    C._talk_save(user, {k: v for k, v in t.items() if k != "focus"} | {"pending": ""})
    PREPARE_JOBS.pop(cid, None)
    LIVE_RESIDENCY.pop(cid, None)
    if hasattr(C.AV, "executive") and C.COLLAB.is_stream(t["id"]):
        C.AV.executive.set_lifecycle("off", user=user, cid=t["id"])
    stopped = []
    for p in C.AV.lib.list("provider"):
        if p.get("speaks"): continue
        try:
            await C.PROV.machine(p, "POST", "/warm/let_go", body={}, timeout=6.0)
            svcs = (await C.PROV.machine(p, "GET", "/services", timeout=6.0)).get("services") or []
            up_llamas = [s["name"] for s in svcs if str(s.get("name", "")).startswith("llama:") and s.get("status") != "stopped"]
            if not up_llamas: continue
            try: await C.PROV.machine(p, "POST", "/control/kill", {"scope": "requests"}, timeout=8.0)
            except Exception: pass
            try: await C.PROV.machine(p, "POST", "/api/cache/save", body={"session": f"""{user}-{t["id"]}"""}, timeout=10.0)
            except Exception: pass
            for sname in up_llamas:
                try: await C.PROV.machine(p, "POST", f"/services/{C.quote(sname)}/stop", body={}, timeout=10.0)
                except Exception:
                    try: await C.PROV.machine(p, "POST", f"/services/{C.quote(sname)}/kill", body={}, timeout=8.0)
                    except Exception: pass
            stopped.append(f"""{p.get("name") or p["id"]} ({", ".join(up_llamas)})""")
            C._recheck(p["id"])
        except Exception: pass
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.raw(_span(f"""cv-warm-{C._elid(cid)}""", f"""offloaded ({", ".join(stopped) or "already idle"})"""))

async def _h_finalize(request, payload, imr):
    """Build-identity task (AI User > (its name)): places & loads the identity's model once (no redundant warm prefill), then pre-fills and serializes core__<acct>.bin + core__<acct>__interactive.bin on Slot 1 with persistent progress & error state."""
    user, face = C._user(request), C.AV.lib.get("face", payload["face"])
    t = C._talk(user, payload["cid"])
    spec, sid = C._conv_spec(face, t=t), f"""cv-core-kv-{C._elid(payload["cid"])}"""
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
            # Clear any stale crash caps on this model before Core KV build so old crashes don't over-police memory
            try:
                ld = await C.PROV.machine(p, "GET", "/api/optimizer/learned", timeout=6.0)
                ml = (ld.get("learned") or {}).get(asset) or {}
                if any(k in ml for k in ("bad_gpu_gb", "bad_ram_gb", "boot_faults")):
                    await C.PROV.machine(p, "POST", f"/api/optimizer/forget?model={C.quote(asset)}", {}, timeout=6.0)
            except Exception:
                pass
            ins = _stream_inputs(spec, t, user)
            warm_opts = await _fitted_stream_warm_opts(p, asset, b, ins)
            await C.PROV.warm(p, "chat", asset, {"options": warm_opts}, hold=None)
            live_slots_n, live_pool = await _live_topology(p, asset, ins)
            inter_fn, core_fn = _core_kv_filenames(acct, live_slots_n, live_pool)
            CORE_KV_JOBS[acct]["stage"] = f"2/3 pre-filling & saving {core_fn} ({len(st_txt)} chars, {live_slots_n or '?'} slots {live_pool}) ..."
            await C._push_changed(user, "tessa:core_kv")
            async def far(said: str):
                CORE_KV_JOBS[acct]["stage"] = f"2/3 reading {core_fn}: {said}"
                await C._push_changed(user, "tessa:core_kv")
            res = await build_cache(p, {"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": st_txt}], "filename": core_fn}, on=far)
            if not res.get("saved"):
                raise RuntimeError(f"""{core_fn} not saved: {res.get("reason") or res}""")
            _core_kv_save_meta(acct, cur_h, cur_m, res, b["provider"])
            CORE_KV_JOBS[acct] = {"running": False, "stage": "", "started": 0.0, "error": ""}
            await C._push_changed(user, "tessa:core_kv", "tessa:status")
        except Exception as e:
            CORE_KV_JOBS[acct] = {"running": False, "stage": "", "started": 0.0, "error": f"{type(e).__name__}: {e}"}
            await C._push_changed(user, "tessa:core_kv", "tessa:status")
    C._spawn(build())
    C._changed(imr, "tessa:core_kv")
    return imr.raw(_span(sid, "1/3 placing & loading model ..."))

async def _h_stop_all(request, payload, imr):
    """Stops all active streams of the AI User (main turn, parallel branches, sub-agents, executive ticks)."""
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
    C._talk_save(user, {**t, "pending": ""})
    # Also cancel any wedged/queued Magpie inference jobs so slots release immediately without restarting Magpie!
    for p in C.AV.lib.list("provider"):
        if p.get("speaks"): continue
        try:
            jdoc = await C.PROV.machine(p, "GET", "/jobs", timeout=5.0)
            if jdoc.get("jobs"):
                await C.PROV.machine(p, "POST", "/control/kill", {"scope": "requests"}, timeout=8.0)
        except Exception: pass
    await C.ENV["push_to_client"](user, {"t": "trigger", "event": "cm-voice-stop", "detail": {"sid": cid}})
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.raw(_span(f"""cv-warm-{C._elid(cid)}""", f"Stopped {n} active stream(s)."))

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
    invalidate_stream_kv(cid, reason="cleared today's messages", notify_magpie=True)
    face_cl = C.AV.lib.get("face", payload["face"]) if C.AV.lib.has("face", payload.get("face", "")) else {}
    spec_cl = C._conv_spec(face_cl) if face_cl else {}
    new_sig = _stream_state_sig(spec_cl, cleaned, user)[0] if spec_cl else ""
    cand_fns = [x for x in dict.fromkeys((meta_fn, f"core__{acct}.bin", f"core__{acct}__interactive.bin")) if x]
    async def _reseed():
        for p in C.AV.lib.list("provider"):
            if p.get("speaks"): continue
            for fn in cand_fns:
                try:
                    rr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "filename": fn, "stream_sig": new_sig}, timeout=15.0)
                    if rr.get("restored"):
                        LIVE_RESIDENCY.setdefault(cid, {}).update(prepared=True, prepared_sig=new_sig, stale_reason="")
                        await C._push_changed(user, "tessa:status")
                        return
                except Exception: pass
    C._spawn(_reseed())
    C._changed(imr, "tessa:core_kv", "tessa:day", "tessa:status")
    return imr.oob(C._note(f"Cleared {removed} message(s) from today. Past archived days kept untouched."), "cv-msg")

async def _h_logs(request, payload, imr):
    """Mobile-friendly 1-tap Logs & Crash viewer right inside the controls bar (never requires digging into Settings > Machines or selecting text inside a small div)."""
    cid = payload["cid"]
    slot_id = f"cv-tessa-logs-{C._elid(cid)}"
    if payload.get("close"):
        return imr.oob("", slot_id)
    ps = [p for p in C.AV.lib.list("provider") if not p.get("speaks")]
    if not ps:
        return imr.oob(C._note("No Magpie nodes configured.", True), slot_id)
    pid = str(payload.get("pid") or "").strip()
    if not pid or not any(p["id"] == pid for p in ps):
        pid = ps[0]["id"]
    src = str(payload.get("src") or "llama").strip()
    p = next(x for x in ps if x["id"] == pid)
    pn = p.get("name") or pid
    text_out = ""
    try:
        if src == "magpie":
            d = await C.PROV.machine(p, "GET", "/node/log?n=120", timeout=8.0)
            text_out = "\n".join(d.get("tail") or []) or "(magpie.log empty)"
        elif src == "crash":
            d = await C.PROV.machine(p, "GET", "/api/optimizer/last_crash", timeout=8.0)
            text_out = json.dumps(d, indent=1, ensure_ascii=False)
        elif src == "services":
            sv = await C.PROV.machine(p, "GET", "/services", timeout=8.0)
            bg = await C.PROV.machine(p, "GET", "/budget", timeout=8.0)
            jb = await C.PROV.machine(p, "GET", "/jobs", timeout=8.0)
            text_out = json.dumps({"services": sv.get("services"), "jobs": jb.get("jobs"), "budget": bg}, indent=1, ensure_ascii=False)
        else:
            svcs = (await C.PROV.machine(p, "GET", "/services", timeout=8.0)).get("services") or []
            sname = next((s["name"] for s in svcs if str(s.get("name") or "").startswith("llama:") and s.get("name") != "llama:decide"), "") or next((s["name"] for s in svcs if str(s.get("name") or "").startswith("llama")), "llama:main")
            d = await C.PROV.machine(p, "GET", f"/services/{C.quote(sname)}/log?n=100", timeout=8.0)
            text_out = f"=== {pn} / {sname} ===\n" + ("\n".join(d.get("tail") or []) or "(empty)")
    except Exception as e:
        text_out = f"Could not fetch {src} from {pn}: {type(e).__name__}: {e}"

    fid = payload.get("face") or "tessa"
    form_id = f"cv-mlog-f-{C._elid(cid)}"
    ta_id = f"cv-mlog-ta-{C._elid(cid)}"
    node_opts = "".join(f"""<option value="{C._esc(x["id"])}"{" selected" if x["id"] == pid else ""}>{C._esc(x.get("name") or x["id"])}</option>""" for x in ps)
    src_opts = "".join(f"""<option value="{k}"{" selected" if k == src else ""}>{lbl}</option>""" for k, lbl in (("llama", "llama service log"), ("magpie", "magpie.log (node)"), ("crash", "Last crash JSON"), ("services", "Services / Jobs / Budget")))
    copy_js = f"""(function(){{var t=document.getElementById('{ta_id}');if(!t)return;if(window.cmCopyText){{cmCopyText(t.value);}}else if(navigator.clipboard&&navigator.clipboard.writeText){{navigator.clipboard.writeText(t.value);}}else{{t.focus();t.select();document.execCommand('copy');}}}})()"""
    panel = f"""<div class="list-row cv-form" style="margin-top:.35rem">
        <form id="{form_id}" class="row" style="flex-wrap:wrap;gap:.25rem;margin-bottom:.3rem" onsubmit="return false">
            <select name="pid" class="module-select grow">{node_opts}</select>
            <select name="src" class="module-select grow">{src_opts}</select>
            {C._btn("Load", "tessa_logs", "ui-btn cv-small", face=fid, cid=cid, include="#" + form_id)}
            <button type="button" class="ui-btn cv-small" onclick="{copy_js}">Copy log</button>
            {C._btn("Close", "tessa_logs", "ui-btn cv-small", face=fid, cid=cid, close="1")}
        </form>
        <textarea id="{ta_id}" class="cm-input mono" rows="12" style="width:100%;font-size:.7rem;white-space:pre;overflow:auto" readonly>{C._esc(text_out)}</textarea>
    </div>"""
    return imr.oob(panel, slot_id)

async def _h_power(request, payload, imr):
    """Toggle Executive loop On/Off. Off also releases Focus and triggers Offload cleanly. On turns Executive loop on without forcing Prepare."""
    user, cid = C._user(request), payload["cid"]
    turn_on = str(payload.get("on") or "") in ("1", "true", "True", "on")
    if not turn_on:
        _append_log(cid, "Turning AI Off (releasing focus & offloading models)...")
        return await _h_offload(request, payload, imr)
    if hasattr(C.AV, "executive"):
        C.AV.executive.set_lifecycle("background", user=user, cid=cid)
    _append_log(cid, "Executive loop turned On (background mode; not forced Prepared).")
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.oob(C._note("Executive loop On."), "cv-msg")

async def _h_focus(request, payload, imr):
    """Sets high resource priority (Focus) independently of Prepare/On."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    C._talk_save(user, {**t, "focus": True})
    if hasattr(C.AV, "executive") and C.AV.executive.lifecycle() != "off":
        C.AV.executive.set_lifecycle("focused", user=user, cid=cid)
    _append_log(cid, "Priority set to Focus (max priority).")
    C._changed(imr, "tessa:status", "tessa:tasks")
    return imr.oob(C._note("Focus enabled (high priority)."), "cv-msg")

async def _h_nudge(request, payload, imr):
    """Wakes the Executive Function loop immediately to inspect stalled/stopped work and report or recover."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    if hasattr(C.AV, "executive"):
        ex = C.AV.executive
        if ex.lifecycle() == "off":
            ex.set_lifecycle("focused" if t.get("focus") else "background", user=user, cid=cid)
        ex.interject(user, cid, "[User Nudge] Check active/recently stopped branches and tasks now; report progress or restart stalled work if needed.", active_rid=t.get("pending") or "", priority=2)
        _append_log(cid, "Nudge sent to Executive Loop (Slot 0 priority-2 check triggered).")
        C._changed(imr, "tessa:status", "tessa:tasks")
        return imr.oob(C._note("Nudge sent to Executive Loop."), "cv-msg")
    return imr.oob(C._note("Executive loop is not active on this portal.", True), "cv-msg")

async def _h_override(request, payload, imr):
    """How the next message is taken, once: Auto (its own triggers decide), Task (a branch starts at once), Chat Only (nothing starts)."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    order = ("", "task", "chat")
    cur = str(t.get("next_route_override") or "")
    nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "task"
    C._talk_save(user, {**t, "next_route_override": nxt})
    C._changed(imr, "tessa:status")
    lbl = {"task": "The next message starts a task on a slot of its own.", "chat": "The next message is only answered, nothing starts."}.get(nxt, "Auto: its own triggers decide.")
    return imr.oob(C._note(lbl), "cv-msg")

async def _h_audio_toggle(request, payload, imr):
    """Corvid audio hook called directly by ChatManager's native Mic (STT) and Speaker (TTS) buttons."""
    user, cid, ch = C._user(request), payload["cid"], str(payload.get("ch") or "")
    t = C._talk(user, cid)
    sp = dict(t.get("speech") or {})
    if ch == "mic":
        sp["hear_on"] = not bool(sp.get("hear_on", False))
        sp["listen"] = "open" if sp["hear_on"] else "hold"
        msg = "Microphone (STT - you talking) ON" if sp["hear_on"] else "Microphone (STT) OFF"
    else:
        sp["speak_on"] = not bool(sp.get("speak_on", False))
        sp["speak"] = "always" if sp["speak_on"] else "off"
        msg = "Speaker Audio (TTS - AI talking) ON" if sp["speak_on"] else "Speaker Audio (TTS) OFF"
        if not sp["speak_on"]:
            await C.ENV["push_to_client"](user, {"t": "trigger", "event": "cm-voice-stop", "detail": {"sid": cid}})
    C._talk_save(user, {**t, "speech": sp})
    # Update speaker audio button cleanly via OOB (mic button manages live browser capture via cmVoice.toggleCall directly!)
    if ch != "mic":
        s_on = bool(sp["speak_on"])
        sv = C._esc(json.dumps({"type": "corvid_tessa_audio", "face": payload.get("face", "tessa"), "cid": cid, "ch": "speaker", "lvl": 1, "branch": C.IM.branch_id}))
        imr.raw(f"""<button type="button" id="cm-spk-btn-{cid}" class="cm-qbtn cm-tts{' active' if s_on else ''}" hx-swap-oob="outerHTML" hx-post="/im/in" hx-swap="none" hx-vals='{sv}' onclick="cmVoice.setMuted('{cid}', {'true' if s_on else 'false'})" title="Toggle speaker audio out: {'ON' if s_on else 'OFF'}">{'&#x1F50A; Audio' if s_on else '&#x1F507; Audio'}</button>""")
    return imr.oob(C._note(msg), "cv-msg")

async def _h_clear_history(request, payload, imr):
    cid = payload["cid"]
    HIDDEN_HISTORY[cid] = time.time()
    C._changed(imr, "tessa:tasks")
    return imr.oob(C._note("Cleared finished task history."), "cv-msg")

async def p_collab_bottom(c) -> str:
    """Native Level-2 Bottom Toolbar for Collab: holds opened Slot 2+ traces (#cv-run-view), Finished Slot History (frozen runtime), verbose Prepare/Status log, 1-tap Mobile Node Logs, and stream maintenance."""
    t = C._current(c.request, c.face, c.tab)
    cid, fid, user = t["id"], c.face["id"], C._user(c.request)
    is_adm = C._admin(c.request)
    mpid = _configured_targets(t)[0]

    cutoff = float(HIDDEN_HISTORY.get(cid) or 0.0)
    done_runs = sorted(
        (r for r in C.AV.director.runs.values()
         if r.meta.get("state") not in C.LIVE
         and r.meta.get("started_by")
         and (r.meta.get("notify_cid") == cid or (is_adm and r.meta.get("owner") == user))
         and r.plan.get("id") != "executive_tick"
         and float(r.meta.get("created") or 0) > cutoff),
        key=lambda r: float(r.meta.get("created") or 0),
        reverse=True,
    )[:15]
    hist_rows = ""
    for r in done_runs:
        st_name = r.meta.get("state", "")
        cr = float(r.meta.get("created") or 0)
        end = float(r.meta.get("ended") or cr)
        st_at = time.strftime("%H:%M", time.localtime(cr)) if cr else "-"
        dur = _fmt_runtime(max(0.0, end - cr)) if cr else "-"
        lbl = str(r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id)[:48]
        hist_rows += f"""<div class="row" style="gap:.3rem;padding:.15rem 0;border-bottom:1px solid var(--border)">
            <span class="chip {C._STATE.get(st_name, '')}">{C._esc(st_name)}</span>
            <b class="grow" style="font-size:.74rem">{C._esc(lbl)}</b>
            <span class="cv-dim mono" style="font-size:.68rem">started {st_at} &middot; ran {dur}</span>
            {C._btn("Open", "run_view", "ui-btn cv-small", id=r.id, bottom="1")}
            {C._btn("Restart", "run_again", "ui-btn cv-small", face=fid, id=r.id)}
        </div>"""
    clr_hist = C._btn("Clear history", "tessa_clear_history", "ui-btn cv-small", face=fid, cid=cid) if done_runs else ""
    hist_h = f"""<details id="cv-bot-hist" open><summary class="row"><b class="grow">Finished Slot History ({len(done_runs)})</b>{clr_hist}</summary>{hist_rows or C._dim("No finished background tasks yet.")}</details>"""

    pj_now = PREPARE_JOBS.get(cid) or {}
    plines = list(PREPARE_LOG.get(cid) or [])
    if pj_now.get("result") and not any(pj_now["result"] in x for x in plines[-2:]):
        plines.append(f"[latest] {pj_now['result']}")
    plog_txt = chr(10).join(reversed(plines)) or "(empty)"
    plog_ta_id = f"cv-plog-ta-{C._elid(cid)}"
    copy_plog_js = f"""(function(){{var t=document.getElementById('{plog_ta_id}');if(!t)return;if(window.cmCopyText){{cmCopyText(t.value);}}else if(navigator.clipboard&&navigator.clipboard.writeText){{navigator.clipboard.writeText(t.value);}}else{{t.focus();t.select();document.execCommand('copy');}}}})()"""
    open_plog = " open" if (pj_now.get("result") and not pj_now.get("ok")) else ""
    plog_h = f"""<details id="cv-bot-plog"{open_plog}><summary class="row"><b class="grow">Status &amp; Prepare Log ({len(plines)})</b><button type="button" class="ui-btn cv-small" onclick="event.stopPropagation();{copy_plog_js}">Copy status log</button></summary><textarea id="{plog_ta_id}" class="cm-input mono" rows="6" style="width:100%;font-size:.7rem;white-space:pre-wrap;overflow:auto" readonly>{C._esc(plog_txt)}</textarea></details>"""

    today_n = len(C.COLLAB.today(t)) if C.COLLAB.is_stream(cid) else len(t.get("messages") or [])
    clr_today = C._btn(f"Clear today ({today_n})", "tessa_clear_today", "ui-btn cv-small", face=fid, cid=cid, confirm=f"Clear today's {today_n} message(s)?") if today_n > 0 else ""
    tools_row = f"""<div class="row" style="flex-wrap:wrap;gap:.3rem;align-items:center">
        <b>Collab Bottom Toolbar</b>
        {C._btn("Node Logs (Mobile Copy)", "tessa_logs", "ui-btn cv-small", face=fid, cid=cid, pid=mpid)}
        {clr_today}
        {C._btn("Stop all streams", "tessa_stop_all", "ui-btn cv-small cv-danger", face=fid, cid=cid, confirm="Stop all active streams and cancel queued node jobs?")}
        <span class="grow"></span>
        <button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-bottombar', false)" title="Hide Bottom Toolbar">&#x2715; Hide</button>
    </div>"""
    bot_url = f"""{C._P}/collab_bottom?face={C.quote(fid)}&amp;host={C.quote(c.host)}"""
    d_entries = list(reversed(TURN_LOG.get(cid) or []))[:10]
    dec_rows = ""
    for de in d_entries:
        did = ", ".join(f"""{x["kind"]}: {x.get("note") or x.get("scope") or x.get("rid") or x.get("target") or "ok"}""" for x in de.get("triggers") or []) or "no trigger: a plain answer"
        time_parts = [x for x in (
            f'place={de["bind_ms"]}ms' if de.get("bind_ms") is not None else "",
            f'wait={de["wait_ms"]}ms' if de.get("wait_ms") is not None else "",
            f'ttft={de["ttft_ms"]}ms' if de.get("ttft_ms") is not None else "",
            f'total={de["total_ms"]}ms' if de.get("total_ms") is not None else "",
        ) if x]
        t_str = (" | " + " ".join(time_parts)) if time_parts else ""
        kv_line = f'<div class="mono cv-dim">Slot 1 KV: cached={de.get("cache_n", "?")} tok | read={de.get("prompt_n", "?")} tok ({de.get("prompt_ms", "?")}ms) | write={de.get("gen_n", "?")} tok ({de.get("tps", "?")} t/s){t_str}</div>' if (de.get("prompt_n") is not None or time_parts) else ""
        dec_rows += f"""<div class="list-row" style="font-size:.7rem;padding:.2rem .3rem">
            <div class="row" style="gap:.3rem;flex-wrap:wrap"><span class="mono cv-dim">{C._esc(de["at"])}</span><span class="chip cv-ok">{C._esc(de["decision"])}</span><span class="cv-dim">{C._esc(de["reason"])}</span></div>
            <div class="cv-dim">{C._esc(did)}</div>{kv_line}
        </div>"""
    open_run = C._run_view(r, c.request) if (r := C.AV.director.runs.get(C.OPEN_RUN.get(user, ""))) else ""
    dec_h = f"""<details id="cv-bot-decide"><summary><b>Latest answers: what each started, cache and times ({len(d_entries)})</b></summary>{dec_rows or C._dim("No answer yet since the portal started.")}</details>"""
    return f"""<div id="cv-collab-bottom" class="cv-bar-frame" data-tags="tessa:status tessa:tasks" hx-get="{bot_url}" hx-trigger="cv-refresh" hx-swap="outerHTML"><div class="cv-bar-top">{tools_row}</div><div class="cv-bar-body"><div id="cv-run-view">{open_run}</div><div id="cv-tessa-logs-{C._elid(cid)}"></div>{dec_h}{plog_h}{hist_h}</div></div>"""
