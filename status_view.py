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
        "corvid_tessa_logs": [_h_logs],
        "corvid_tessa_power": [_h_power],
        "corvid_talk_focus": [_h_focus],
        "corvid_tessa_nudge": [_h_nudge],
        "corvid_tessa_override": [_h_override],
        "corvid_tessa_audio": [_h_audio_toggle],
        "corvid_tessa_clear_history": [_h_clear_history],
        "corvid_tessa_stats": [_h_toggle_stats],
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

async def _live_svcs(pid: str) -> tuple:
    """Reads live /services for provider `pid` through Aviary's seen cache (8s TTL).
    Returns `(reachable: bool, services: list, err: str)` — NEVER returns stale cached `up` services when the node is offline/rebooting."""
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
    """Returns (main_pid, main_asset, decide_pid, decide_asset) from LIVE_RESIDENCY + identity/stream config."""
    res_st = LIVE_RESIDENCY.get(t["id"]) or {}
    mpid, masset = res_st.get("main_pid") or "", res_st.get("main_asset") or ""
    if not mpid:
        ident = C.COLLAB.ident_of(t) if hasattr(C.COLLAB, "ident_of") else {}
        ms = str(ident.get("model") or "")
        if "|" in ms: mpid, masset = ms.split("|", 1)
    dpid, dasset = res_st.get("decide_pid") or "", res_st.get("decide_asset") or ""
    if not dpid:
        dm = str((t.get("inputs") or {}).get("decision_model") or "")
        if "|" in dm: dpid, dasset = dm.split("|", 1)
    return mpid, masset, dpid, dasset

def _slot_stats_strip(main_sv: dict, main_slots: int, fallback_ctx: int) -> str:
    """Optional compact per-slot telemetry strip (context fill + read/write t/s for Slot 0, 1, 2+, plus shared pool header in unified mode)."""
    if not (isinstance(main_sv, dict) and main_slots > 0):
        return ""
    smeta = main_sv.get("slot_meta") or {}
    meta_d = main_sv.get("meta") or {}
    plan_p = (main_sv.get("plan") or {}).get("params") or {}
    tot_ctx = int(meta_d.get("ctx") or plan_p.get("ctx") or 0)
    is_uni = str(meta_d.get("kv_pool") or "").strip().lower() == "unified"
    per_ctx_def = tot_ctx if (is_uni and tot_ctx) else ((tot_ctx // max(1, main_slots)) if tot_ctx else fallback_ctx)
    hdr = ""
    if is_uni and tot_ctx:
        used_sum = sum(int((smeta.get(str(i)) or {}).get("n_tokens") or 0) for i in range(main_slots))
        u_pct = min(100, round(100 * used_sum / max(1, tot_ctx)))
        u_cls = "cv-bad" if u_pct >= 85 else ("cv-mid" if u_pct >= 65 else "cv-ok")
        hdr = f"""<div class="row mono" style="gap:.35rem;font-size:.65rem;padding:.1rem .25rem;border-bottom:1px solid var(--border);align-items:center"><span class="chip cv-ok" style="font-size:.58rem;padding:0 .3rem">Unified KV</span><span class="{u_cls} grow">Shared pool: {used_sum / 1000:.1f}K / {tot_ctx // 1000}K ({u_pct}%)</span><span class="cv-dim">ub={plan_p.get("ubatch_size") or "?"}</span></div>"""
    rows = ""
    for i in range(main_slots):
        sm = smeta.get(str(i)) or {}
        role_s = "S0 Exec" if i == 0 else ("S1 Chat" if i == 1 else f"S{i} Br")
        st_s = str(sm.get("state") or ("warm" if sm.get("valid") else "idle"))
        st_cls = "cv-mid" if st_s in ("reading", "writing") else ("cv-ok" if sm.get("valid") else "cv-dim")
        n_tok = int(sm.get("n_tokens") or 0)
        cap_tok = int(sm.get("n_ctx") or per_ctx_def or 32768)
        pct = min(100, round(100 * n_tok / max(1, cap_tok))) if n_tok else 0
        fill_cls = "cv-bad" if pct >= 85 else ("cv-mid" if pct >= 65 else "cv-dim")
        fill_s = f"{n_tok / 1000:.1f}K tok" if is_uni else (f"{n_tok / 1000:.1f}K/{cap_tok // 1000}K ({pct}%)" if n_tok else f"0/{cap_tok // 1000}K")
        c_n = int(sm.get("cache_n") or 0)
        c_s = f" [{c_n / 1000:.1f}K kv]" if c_n else ""
        r_s = f"R {sm['read_tps']} t/s" if sm.get("read_tps") else "R -"
        w_s = f"W {sm['write_tps']} t/s" if sm.get("write_tps") else "W -"
        rows += f"""<div class="row mono" style="gap:.35rem;font-size:.66rem;padding:.1rem .25rem;border-bottom:1px solid var(--border);align-items:center">
            <span style="min-width:4.4em"><b>{role_s}</b></span>
            <span class="chip {st_cls}" style="font-size:.6rem;padding:0 .3rem">{C._esc(st_s)}</span>
            <span class="{fill_cls} grow">{fill_s}{c_s}</span>
            <span class="cv-dim">{r_s} &middot; {w_s}</span>
        </div>"""
    return f"""<div class="cv-slots-stats" style="margin-top:.2rem;border-top:1px solid var(--border);background:var(--bg)">{hdr}{rows}</div>"""

def _active_slots_strip(cid: str, fid: str, user: str, is_admin: bool) -> str:
    """Compact scrollable list of ACTIVE Slots 2+ ONLY (placed below status indicators and ABOVE chat so it never interferes with Send; excludes Slot 0/1 and finished runs)."""
    mine = sorted(
        (r for r in C.AV.director.runs.values()
         if r.meta.get("state") in C.LIVE
         and r.meta.get("started_by")
         and (r.meta.get("notify_cid") == cid or (is_admin and r.meta.get("owner") == user))
         and r.plan.get("id") != "executive_tick"),
        key=lambda r: float(r.meta.get("created") or 0),
        reverse=True,
    )
    if not mine: return ""
    now = time.time()
    rows = ""
    for r in mine:
        cr = float(r.meta.get("created") or now)
        st_at = time.strftime("%H:%M", time.localtime(cr))
        rt = _fmt_runtime(now - cr)
        slot_n = r.meta.get("branch_slot")
        slot_lbl = f"S{slot_n}" if slot_n is not None else "S2+"
        lbl = str(r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id)[:38]
        rows += f"""<div class="row cv-slot-row" style="gap:.25rem;align-items:center;padding:.15rem .25rem;border-bottom:1px solid var(--border)">
            <span class="chip cv-mid" title="Active parallel branch slot">{C._esc(slot_lbl)}</span>
            <b class="grow" style="font-size:.72rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{C._esc(lbl)}">{C._esc(lbl)}</b>
            <span class="cv-dim mono" style="font-size:.66rem" title="Started {st_at} | Running for {rt}">{st_at} &middot; {rt}</span>
            {C._btn("Open", "run_view", "ui-btn cv-small", id=r.id, bottom="1", title="Inspect live trace in Bottom Toolbar")}
            {C._btn("&#x21BB;", "run_again", "ui-btn cv-small", face=fid, id=r.id, title="Restart this task")}
            {C._btn("&#x25A0;", "run_stop", "ui-btn cv-small cv-danger", face=fid, id=r.id, now="1", title="Stop this slot now")}
        </div>"""
    return f"""<div class="cv-slots-strip" style="max-height:7.5rem;overflow-y:auto;border-top:1px solid var(--border);margin-top:.2rem;background:var(--bg)">{rows}</div>"""

async def p_tessa_controls(c) -> str:
    """Static top control frame inside Collab's Level-2 Interaction Toolbar:
    - Independent states: On/Off (Executive loop), Focus/Let go (Priority), Prepare/Offload (Models + Core & Current Stream KV)
    - Nudge (wake executive), Decision Node indicator + One-Shot Override (resets on send), Interactive token gauge
    - Max 1-line status bar + compact scrollable Active Slots 2+ strip ABOVE chat."""
    t = C._current(c.request, c.face, c.tab)
    cid, fid, user = t["id"], c.face["id"], C._user(c.request)
    is_adm = C._admin(c.request)
    ex = getattr(C.AV, "executive", None)
    exec_on = bool(ex and ex.lifecycle() != "off" and ex.config().get("enabled", True))
    focused = bool(t.get("focus"))
    pj = PREPARE_JOBS.get(cid) or {}
    mpid, masset, dpid, dasset = _configured_targets(t)

    main_up, main_slots, main_err, main_reach = False, 0, "", True
    if mpid and not pj.get("running"):
        main_reach, msvcs, m_rerr = await _live_svcs(mpid)
        if not main_reach:
            main_err = "node offline"
        else:
            main_sv = next((s for s in msvcs if s.get("status") == "up" and (not masset or s.get("model") == masset)), None)
            if main_sv:
                main_up = True
                main_slots = int(main_sv.get("slots") or (main_sv.get("meta") or {}).get("parallel") or 1)
            else:
                dead_sv = next((s for s in msvcs if str(s.get("name") or "").startswith("llama:") and ("fail" in str(s.get("status") or "") or "exit" in str(s.get("status") or ""))), None)
                if dead_sv: main_err = str(dead_sv.get("status") or "exited")

    decide_up, decide_reach = False, True
    if dpid and not pj.get("running"):
        decide_reach, dsvcs, _ = await _live_svcs(dpid)
        decide_up = decide_reach and any(s.get("name") == "llama:decide" and s.get("status") == "up" for s in dsvcs)

    spec = C._conv_spec(c.face)
    tok_used, tok_cap = _estimate_stream_tokens(spec, t, user)
    tok_pct = min(100, round(100 * tok_used / max(1, tok_cap)))
    tok_cls = "cv-bad" if tok_pct >= 85 else ("cv-mid" if tok_pct >= 65 else "cv-dim")
    tok_str = f"~{tok_used / 1000:.1f}K/{tok_cap // 1000}K ({tok_pct}%)"

    ov = str(t.get("next_route_override") or "").strip().lower()
    ov_lbl = {"task": "Next: Tool Loop", "reason": "Next: Deep Reason", "chat": "Next: Chat Only"}.get(ov, "Route: Auto")
    ov_cls = "ui-btn cv-small cv-on" if ov else "ui-btn cv-small"

    ai_name = (C.COLLAB.ident_of(t).get("name") or t.get("title") or "AI") if hasattr(C.COLLAB, "ident_of") else (t.get("title") or "AI")
    lr = LAST_ROUTE.get(cid) or {}
    lr_ms = f" {int(round(float(lr['ms'])))}ms" if lr.get("ms") is not None else ""
    lr_chip = f"""<span class="chip cv-dim cv-link" onclick="UI_toggleToolbar('cv-bottombar', true)" title="Decision node: {C._esc(lr.get('reason', ''))} ({C._esc(lr.get('model', 'script'))}) — tap for full questions/results">{C._esc(lr.get('decision', ''))}{lr_ms}</span>""" if lr.get("decision") else ""

    res_st = LIVE_RESIDENCY.get(cid) or {}
    cur_sig, _, _, _ = _stream_state_sig(spec, t, user) if C.COLLAB.is_stream(cid) else ("", "", "", [])
    portal_sig_ok = bool(res_st.get("prepared") and (not cur_sig or res_st.get("prepared_sig") == cur_sig))
    magpie_s1 = (main_sv.get("slot_meta") or {}).get("1") if (main_up and isinstance(locals().get("main_sv"), dict)) else None
    magpie_has_meta = bool(main_up and isinstance(locals().get("main_sv"), dict) and "slot_meta" in main_sv)
    magpie_sig_ok = True
    stale_why = res_st.get("stale_reason") or ""
    if main_up and C.COLLAB.is_stream(cid):
        if not portal_sig_ok and res_st.get("prepared"):
            stale_why = stale_why or "conversation or identity/settings changed since Prepare"
        if magpie_has_meta:
            if not isinstance(magpie_s1, dict) or not magpie_s1.get("valid") or (cur_sig and magpie_s1.get("sig") and magpie_s1.get("sig") != cur_sig):
                magpie_sig_ok = False
                stale_why = stale_why or (magpie_s1.get("reason") if isinstance(magpie_s1, dict) and magpie_s1.get("reason") else "Magpie Slot 1 KV not warm or restarted")
    is_prepared = bool(main_up and portal_sig_ok and magpie_sig_ok)
    if not is_prepared and cid in LIVE_RESIDENCY and LIVE_RESIDENCY[cid].get("prepared"):
        LIVE_RESIDENCY[cid]["prepared"] = False
        if stale_why: LIVE_RESIDENCY[cid]["stale_reason"] = stale_why
    actual_on = exec_on and main_reach
    on_chip = (f"""<span class="chip cv-bad" title="Intent: On, but target node is offline/unreachable">Off (node down)</span>""" if (exec_on and not main_reach)
               else f"""<span class="chip {'cv-ok' if actual_on else 'cv-dim'}" title="Executive loop (Slot 0): {'ON' if actual_on else 'OFF'}">{'On' if actual_on else 'Off'}</span>""")
    foc_chip = """<span class="chip cv-mid" title="High resource priority (Focus active)">Focus</span>""" if focused else ""
    loaded_lbl = "Cache Stale" if stale_why else "Loaded"
    loaded_tip = f"KV cache out of sync ({stale_why}) - click Prepare to re-warm Slot 1" if stale_why else f"Model is loaded on the node ({main_slots} slots), but Prepare has not warmed this stream's KV cache yet"
    prep_chip = ("""<span class="chip cv-mid">Preparing...</span>""" if pj.get("running")
                 else f"""<span class="chip cv-ok" title="Verified on both Portal & Magpie Slot 1 ({main_slots} slots, sig {cur_sig[:6]})">Prepared ({main_slots}s)</span>""" if is_prepared
                 else f"""<span class="chip cv-mid" title="{C._esc(loaded_tip)}">{loaded_lbl} ({main_slots}s)</span>""" if main_up
                 else f"""<span class="chip cv-bad" title="Main node unreachable or rebooting">Node Offline</span>""" if not main_reach
                 else f"""<span class="chip {'cv-bad' if main_err else 'cv-dim'}" title="Main model offline{': ' + main_err if main_err else ''}">{'Crashed' if main_err else 'Unloaded'}</span>""")
    dec_chip = f"""<span class="chip {'cv-ok' if decide_up else ('cv-bad' if not decide_reach else 'cv-dim')}" title="Decision model (N3)">Dec:{'up' if decide_up else ('down' if not decide_reach else 'off')}</span>""" if dpid else ""

    head_row = f"""<div class="row" style="flex-wrap:wrap;gap:.25rem;align-items:center">
        <b style="font-size:.82rem">{C._esc(ai_name)}</b>
        {on_chip}{foc_chip}{prep_chip}{dec_chip}{lr_chip}
        <span class="{tok_cls} mono" style="font-size:.66rem" title="Interactive stream context estimate vs slot window">{tok_str}</span>
        <span class="grow"></span>
        <button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-rightbar')" title="Hide interaction toolbar">&#x2715;</button>
    </div>"""

    prep_btn = C._btn("Prepare", "talk_warm", "ui-btn cv-small", face=fid, cid=cid, title="Load models (if needed) + warm Core KV & current Stream KV on Slot 1 (also turns On & Focus)") if not is_prepared else ""
    off_btn = C._btn("Offload", "talk_offload", "ui-btn cv-small cv-danger", face=fid, cid=cid, confirm="Unload models & cancel active jobs cleanly?", title="Unload models & cancel active jobs cleanly") if main_up else ""

    act_row = f"""<div class="row" style="flex-wrap:wrap;gap:.22rem;margin-top:.25rem;align-items:center">
        {C._btn("Off" if exec_on else "On", "tessa_power", "ui-btn cv-small" + (" cv-on" if exec_on else ""), face=fid, cid=cid, on="0" if exec_on else "1", confirm="Turn AI Off (stops executive loop, releases focus, and offloads models)?" if exec_on else None, title="Executive loop On/Off (Off also clears Focus and Offloads)")}
        {C._btn("Let go" if focused else "Focus", "talk_let_go" if focused else "talk_focus", "ui-btn cv-small" + (" cv-on" if focused else ""), face=fid, cid=cid, title="Toggle high resource priority (independent of On/Off and Prepare)")}
        {prep_btn}{off_btn}
        {C._btn("Nudge", "tessa_nudge", "ui-btn cv-small", face=fid, cid=cid, title="Wake executive loop now to inspect stalled/stopped branches")}
        {C._btn(ov_lbl, "tessa_override", ov_cls, face=fid, cid=cid, title="One-shot decision node override (cycles Auto / Tool Loop / Deep Reason / Chat Only; auto-resets on send)")}
        {C._btn("Stats", "tessa_stats", "ui-btn cv-small" + (" cv-on" if t.get("show_slot_stats") else ""), face=fid, cid=cid, title="Show/hide live per-slot context fill and read/write speeds")}
        <button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-bottombar')" title="Toggle Bottom Toolbar (Logs, Opened Traces & History)">Logs &amp; History</button>
    </div>"""

    if pj.get("running"):
        el = int(time.time() - (pj.get("started") or time.time()))
        one_line, line_cls = f"&#x23F3; {C._esc(pj.get('stage') or 'preparing ...')} ({el}s)", "cv-mid"
    elif main_err and not main_up:
        one_line, line_cls = f"Model stopped ({C._esc(main_err)}) — open Logs & History or click Prepare", "cv-err"
    elif pj.get("result"):
        one_line, line_cls = C._esc(pj["result"][:110]), ("cv-ok" if pj.get("ok") else "cv-err")
    else:
        one_line, line_cls = "", "cv-dim"

    full_tip = str(pj.get("result") or one_line or "")
    status_line = f"""<div id="cv-warm-{C._elid(cid)}" class="{line_cls} cv-link" onclick="UI_toggleToolbar('cv-bottombar', true)" style="font-size:.68rem;margin-top:.18rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{C._esc(full_tip)} (Tap to open &amp; copy full message in Bottom Toolbar)">{one_line}</div>""" if one_line else f"""<div id="cv-warm-{C._elid(cid)}" class="cv-dim" style="font-size:.68rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div>"""

    show_stats = bool(t.get("show_slot_stats"))
    stats_strip = _slot_stats_strip(locals().get("main_sv"), main_slots, tok_cap) if (show_stats and main_up) else ""
    slots_strip = _active_slots_strip(cid, fid, user, is_adm)
    active_any = bool(slots_strip)
    sec_p = 3 if (pj.get("running") or active_any or show_stats) else 15
    ctl_url = f"""{C._P}/tessa_ctl?face={C.quote(fid)}&amp;host={C.quote(c.host)}"""
    poll = f"""hx-get="{ctl_url}" hx-trigger="every {sec_p}s, cv-refresh" hx-swap="outerHTML" """ if (pj.get("running") or exec_on or focused or active_any or show_stats) else f"""hx-get="{ctl_url}" hx-trigger="cv-refresh" hx-swap="outerHTML" """
    return f"""<div id="cv-tessa-ctl" class="cv-static-ctl" data-tags="tessa:status tessa:tasks" {poll}>{head_row}{act_row}{status_line}{stats_strip}{slots_strip}</div>"""



import hashlib

CORE_KV_JOBS: dict = {}   # acct -> {"running": bool, "stage": str, "started": float, "error": str}
PREPARE_JOBS: dict = {}   # cid -> {"running": bool, "stage": str, "started": float, "result": str, "ok": bool}
LIVE_RESIDENCY: dict = {} # cid -> {"main": str, "decide": str, "at": float}
PREPARE_LOG: dict = {}    # cid -> [recent status/prepare log lines for Bottom Toolbar]
LAST_ROUTE: dict = {}     # cid -> latest decision telemetry dict
DECISION_LOG: dict = {}   # cid -> [last 20 full decision node telemetry entries]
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
    arch_txt = str(C.AV.lib.get("context", arch_id).get("text") or "") if arch_id and C.AV.lib.has("context", arch_id) else ""
    base_sys = "\n\n".join(x for x in (str(ins.get("system") or ""), arch_txt) if x.strip())
    st_txt, arr_msgs, _ = C.STEPS.arrange(C.AV.lib, ins.get("blocks"), base_sys, ins.get("messages") or [], ins.get("fill"), owner=user, include_known=False)
    return st_txt, arr_msgs

def _core_system_text(spec: dict, t: dict, user: str) -> str:
    """Exact static system prompt sent on Slot 1 (matches ai_user_turn.json: system + architecture_block + arranged system blocks)."""
    return _arranged_stream_prefix(spec, t, user)[0]

def _stream_warm_opts(b: dict, ins: dict) -> dict:
    """Single source of truth for stream warm options used by BOTH Prepare and Build / Finalize Core KV so n_stream (slots + kv_pool) always matches.
    In `unified` mode, computes `portal_total_ctx` for unequal slot sizes (compact Slot 0 Exec ~16K + Slot 1 + larger `branch_num_ctx` Slot 2+ branches) within the shared pool."""
    req_slots = int(ins.get("at_once") or 0) or 4
    per_ctx = int(ins.get("num_ctx") or 0) or 32768
    br_ctx = int(ins.get("branch_num_ctx") or 0)
    kv_pool = str(ins.get("kv_pool") or "").strip().lower()
    kv_t = str(ins.get("kv_type") or "").strip().lower() or "q8_0"
    base_o = b.get("body", {}).get("options") or {}
    tot_opt = {}
    if kv_pool == "unified":
        eff_br = max(per_ctx, br_ctx) if br_ctx else per_ctx
        tot_opt["portal_total_ctx"] = max(per_ctx * req_slots, 16384 + per_ctx + max(0, req_slots - 2) * eff_br)
    return {
        **base_o,
        "portal_plan": True,
        "min_slots": req_slots,
        "parallel": max(req_slots, int(base_o.get("parallel") or 1)),
        "num_ctx": per_ctx,
        "kv_cache_type": kv_t,
        **tot_opt,
        **({"kv_pool": kv_pool} if kv_pool else {}),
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

def _stream_state_sig(spec: dict, t: dict, user: str) -> tuple:
    """Canonical two-sided KV fingerprint for Slot 1: (stream_sig, core_hash, st_txt, arr_msgs).
    Changes immediately if ANY user/assistant message in today's stream is added/edited/deleted OR if identity/blocks/Reach/model/kv_pool changes."""
    st_txt, arr_msgs = _arranged_stream_prefix(spec, t, user)
    clean_msgs = [{"role": m["role"], "content": str(m.get("content") or "")} for m in arr_msgs if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()]
    ident = C.COLLAB.ident_of(t)
    model = str(ident.get("model") or "")
    loras = ",".join(ident.get("loras") or [])
    kv_pool = str((t.get("inputs") or {}).get("kv_pool") or "split").strip().lower() or "split"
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
    mpid, masset, _, _ = _configured_targets(t)
    st_entry = LIVE_RESIDENCY.setdefault(cid, {})
    st_entry["prepared"] = True
    st_entry["prepared_sig"] = cur_sig
    st_entry["stale_reason"] = ""
    if mpid: st_entry["main_pid"] = mpid
    if masset: st_entry["main_asset"] = masset
    if mpid and C.AV.lib.has("provider", mpid):
        p = C.AV.lib.get("provider", mpid)
        if not p.get("speaks"):
            try:
                await C.PROV.machine(p, "POST", "/api/cache/mark_sig", body={"model": masset, "slot": 1, "sig": cur_sig, **({"n_tokens": int(n_tokens)} if n_tokens is not None else {})}, timeout=4.0)
            except Exception:
                pass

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
    t, spec, sid = C._talk(user, cid), C._conv_spec(face), f"""cv-warm-{C._elid(cid)}"""
    is_stream = C.COLLAB.is_stream(t["id"])
    ins0 = C._turn_inputs(spec, t, user, think=False)
    dm_method0 = str(ins0.get("decision_method") or "triggers").strip().lower()
    use_decide = is_stream and dm_method0 == "model"
    s1_lbl = "1/3 loading main + decision models ..." if use_decide else "1/2 loading main model ..."
    PREPARE_JOBS[cid] = {"running": True, "stage": s1_lbl, "started": time.time(), "result": "", "ok": True}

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
                        sv = next((x for x in svcs if x.get("model") == asset or (cap == "decide" and x.get("name") == "llama:decide")), None)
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

    async def _warm_decide(ins: dict) -> str:
        dm_method = str(ins.get("decision_method") or "triggers").strip().lower()
        if dm_method != "model":
            lbl_r = "live Slot 1 triggers" if dm_method in ("", "triggers", "auto") else f"router: {dm_method}"
            LIVE_RESIDENCY.setdefault(cid, {})["decide"] = lbl_r
            return f"; {lbl_r}"
        try:
            dm_str = str(ins.get("decision_model") or "").strip()
            dp, dasset = None, ""
            if dm_str and "|" in dm_str:
                pid_d, dasset = dm_str.split("|", 1)
                if C.AV.lib.has("provider", pid_d): dp = C.AV.lib.get("provider", pid_d)
            if not (dp and dasset):
                dm_pin = {"asset": dm_str} if dm_str else None
                dm_cands = [] if dm_pin else (C._cands("judge", face.get("profiles", [])) or C._cands("decide", face.get("profiles", [])))
                if dm_pin or dm_cands:
                    db = await C.ROLES.place(C.AV.lib, "judge", {"needs": ["decide"]}, dm_cands, dm_pin, {}, user)
                    dp, dasset = C.AV.lib.get("provider", db["provider"]), db["asset"]
            if not (dp and dasset):
                # Auto-discover dedicated decide model (e.g. Kev-9B on N3) when decision_method is auto/model
                for o in C._offers_now():
                    if o["p"].get("speaks"): continue
                    for a in o["assets"]:
                        nm = str(a.get("name") or "")
                        if "decide" in (a.get("capabilities") or []) and any(k in nm.lower() for k in ("kev", "jev", "decide")):
                            dp, dasset = o["p"], nm; break
                    if dp: break
            if not (dp and dasset):
                LIVE_RESIDENCY.setdefault(cid, {})["decide"] = "decide: script"
                return "; router: script (no decide model found)"
            pn_d = dp.get("name") or dp["id"]
            # Compact 1-slot 4096-ctx role options + keep=True (NEVER 4x32K on N3!)
            d_body = {"_warm_role": "decide", "options": {"num_ctx": 4096, "parallel": 1, "keep": True}}
            await _active_warm(dp, "decide", dasset, d_body, hold=None, label=f"Decide {dasset}", expected_s=25.0)
            svcs_d = (await C.PROV.machine(dp, "GET", "/services", timeout=8.0)).get("services") or []
            up_d = any(s.get("name") == "llama:decide" and s.get("status") == "up" for s in svcs_d)
            C._recheck(dp["id"])
            LIVE_RESIDENCY.setdefault(cid, {}).update(decide_pid=dp["id"], decide_asset=dasset, decide=f"decide: {dasset[:18]}@{pn_d} ({'up' if up_d else 'not up'})")
            return f"; decide {'ready (kept)' if up_d else 'NOT UP!'} ({dasset} on {pn_d})"
        except Exception as e:
            LIVE_RESIDENCY.setdefault(cid, {})["decide"] = f"decide err"
            return f"; decide warm skipped ({type(e).__name__}: {e})"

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
            ins = C._turn_inputs(spec, t_cur, user, think=False)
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
                LIVE_RESIDENCY.setdefault(cid, {}).update(main_pid=p["id"], main_asset=asset, main_slots=live_slots_n, main=f"""main: {asset[:18]}@{p.get("name") or p["id"]} ({live_slots}s)""")
                await _stage(f"""2/{"3" if use_decide else "2"} restoring Core KV ({live_slots} slots, {live_pool}) on Slot 1 ...""")
                acct = t.get("ai") or "primary"
                inter_fn, core_fn = _core_kv_filenames(acct, live_slots_n, live_pool)
                legacy_inter, legacy_core = f"core__{acct}__interactive.bin", f"core__{acct}.bin"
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
                    if meta_ok:
                        for cand_fn in dict.fromkeys((core_fn, inter_fn, legacy_core, legacy_inter)):
                            rr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": cand_fn, "stream_sig": cur_sig if not rec_msgs else ""}, timeout=25.0)
                            if rr.get("restored"): break
                    if rr.get("restored"):
                        kv_note = "Core KV restored"
                    else:
                        why_w = "identity updated" if not meta_ok else ("n_stream mismatch" if rr.get("mismatch") else f"building {live_slots}s {live_pool}")
                        await _stage(f"""2/3 warming Slot 1 Core KV ({why_w}) ...""")
                        fres = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}], "filename": core_fn, "stream_sig": cur_sig if not rec_msgs else ""}, timeout=600.0)
                        if fres.get("saved"):
                            _core_kv_save_meta(acct, cur_h, cur_m, fres, b["provider"])
                            kv_note = f"""Core KV warmed ({fres.get("n_saved", "?")} tok)"""
                        else:
                            kv_note = f"""Core KV failed ({fres.get("reason") or rr.get("reason") or "check logs"})"""
                    if rec_msgs:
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
                            sfres = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": inter_txt}, *rec_msgs], "filename": s_fn, "stream_sig": cur_sig}, timeout=600.0)
                            if sfres.get("saved"):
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
                LIVE_RESIDENCY.setdefault(cid, {}).update(prepared=kv_ok_now, prepared_sig=(cur_sig if kv_ok_now else ""), stale_reason=("" if kv_ok_now else kv_note))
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
    return imr.raw(_span(sid, s1_lbl, cls="cv-mid"))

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
            # Clear any stale crash caps on this model before Core KV build so old crashes don't over-police memory
            try:
                ld = await C.PROV.machine(p, "GET", "/api/optimizer/learned", timeout=6.0)
                ml = (ld.get("learned") or {}).get(asset) or {}
                if any(k in ml for k in ("bad_gpu_gb", "bad_ram_gb", "boot_faults")):
                    await C.PROV.machine(p, "POST", f"/api/optimizer/forget?model={C.quote(asset)}", {}, timeout=6.0)
            except Exception:
                pass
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
    """Mobile-friendly 1-tap Logs & Crash viewer right inside Tessa's controls bar (never requires digging into Settings > Machines or selecting text inside a small div)."""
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
    """Cycles one-shot decision node override (Auto -> Force Tool Loop -> Force Deep Reason -> Chat Only); auto-resets on send."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    order = ("", "task", "reason", "chat")
    cur = str(t.get("next_route_override") or "")
    nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "task"
    C._talk_save(user, {**t, "next_route_override": nxt})
    C._changed(imr, "tessa:status")
    lbl = {"task": "Next message will FORCE a Slot 2+ tool branch", "reason": "Next message will FORCE a deep reasoning branch", "chat": "Next message will stay Chat Only"}.get(nxt, "Decision override cleared (Auto)")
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

async def _h_toggle_stats(request, payload, imr):
    """Toggles optional live per-slot telemetry strip (context fill + read/write speeds) in Collab header."""
    user, cid = C._user(request), payload["cid"]
    t = C._talk(user, cid)
    now_on = not bool(t.get("show_slot_stats"))
    C._talk_save(user, {**t, "show_slot_stats": now_on})
    C._changed(imr, "tessa:status")
    return imr.oob(C._note("Live slot stats shown." if now_on else "Live slot stats hidden."), "cv-msg")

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
    mpid, _, _, _ = _configured_targets(t)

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
    d_entries = list(reversed(DECISION_LOG.get(cid) or []))[:10]
    dec_rows = ""
    for de in d_entries:
        probs_s = f" | probs={json.dumps(de['probabilities'])}" if de.get("probabilities") else ""
        err_s = f" | err={de['error']}" if de.get("error") else ""
        if de.get("triggers"):
            t_items = [f"{x.get('kind')}:{x.get('scope') or x.get('rid') or x.get('target') or 'ok'}" + (f" ({x['build_ms']}ms+{x['cont_ms']}ms)" if x.get("cont_ms") is not None else "") for x in de["triggers"]]
            q_s = "Inline triggers fired: " + ", ".join(t_items)
        elif de.get("mode") == "triggers":
            q_s = "live Slot 1 inline triggers (no trigger emitted -> direct chat)"
        else:
            q_s = f"Q: {de['instructions']} | Choices: {list((de.get('choices') or {}).keys())}" if de.get("instructions") else "deterministic fast-path / override"
        time_parts = [x for x in (
            f'place={de["bind_ms"]}ms' if de.get("bind_ms") is not None else "",
            f'wait={de["wait_ms"]}ms' if de.get("wait_ms") is not None else "",
            f'ttft={de["ttft_ms"]}ms' if de.get("ttft_ms") is not None else "",
            f'total={de["total_ms"]}ms' if de.get("total_ms") is not None else "",
        ) if x]
        t_str = (" | " + " ".join(time_parts)) if time_parts else ""
        kv_line = f'<div class="mono cv-dim">Slot 1 KV: cached={de.get("cache_n", "?")} tok | read={de.get("prompt_n", "?")} tok ({de.get("prompt_ms", "?")}ms) | write={de.get("gen_n", "?")} tok ({de.get("tps", "?")} t/s){t_str}</div>' if (de.get("prompt_n") is not None or time_parts) else ""
        dec_rows += f"""<div class="list-row" style="font-size:.7rem;padding:.2rem .3rem">
            <div class="row" style="gap:.3rem;flex-wrap:wrap"><span class="mono cv-dim">{C._esc(de.get('at', ''))}</span><span class="chip cv-ok">{C._esc(de.get('decision', ''))}</span><b class="mono">{de.get('ms', 0)}ms</b><span class="cv-dim">{C._esc(de.get('mode', ''))} {C._esc(de.get('model') or '')}</span></div>
            <div class="cv-dim">{C._esc(q_s)}</div>
            <div class="mono">choice={C._esc(de.get('choice', ''))} ({C._esc(de.get('reason', ''))}){C._esc(probs_s)}{C._esc(err_s)}</div>{kv_line}
            <div class="cv-dim">in: &ldquo;{C._esc(str(de.get('input_preview', ''))[:100])}&rdquo;</div>
        </div>"""
    dec_h = f"""<details id="cv-bot-decide"><summary><b>Decision Node Telemetry ({len(d_entries)})</b></summary>{dec_rows or C._dim("No turns routed yet.")}</details>"""
    return f"""<div id="cv-collab-bottom" class="cv-bar-frame" data-tags="tessa:status tessa:tasks" hx-get="{bot_url}" hx-trigger="cv-refresh" hx-swap="outerHTML"><div class="cv-bar-top">{tools_row}</div><div class="cv-bar-body"><div id="cv-run-view"></div><div id="cv-tessa-logs-{C._elid(cid)}"></div>{dec_h}{plog_h}{hist_h}</div></div>"""
