"""verify_view.py - Asio > Verify: Thin First-Principles Lens over Aviary's Empirical Resource, Route & Fit Engines.

Zero duplicate calculations and zero device-kind ordering:
- Route mapping & failover ranking live in `Aviary/resources.py` (`map_portal_routes`) + `Aviary/providers.py` (`ROUTES` ordered failover).
- Operating Envelope mapping lives in `Aviary/fit.py` (`envelope_for`), deriving limits directly from live `GET /node` + empirical `resources.db` measurements.
- Live calibration sweeps feed measured speeds/memory directly back into `resources.db` (`record_runtime_observation`) so placement, fit, and Asio stay unified.
- Runs an integrated Combined "All Together" Proof (Slot 2 agentic tools + Slot 0 executive clock + Decide model + Slot 1 warm Core KV interactive reply concurrently) with live Magpie `/jobs` monitoring (no arbitrary timeouts)."""
import json, time, uuid, asyncio
from pathlib import Path

C = None
STATE: dict = {}
_TASKS = set()

def init(c):
    global C
    C = c
    C.IM.scripts.update({
        "corvid_verify_run": [_h_run],
        "corvid_verify_stop": [_h_stop],
        "corvid_verify_clear": [_h_clear],
        "corvid_verify_apply_routes": [_h_apply_routes],
        "corvid_verify_apply_point": [_h_apply_point],
        "corvid_verify_link_fix": [_h_link_fix],
    })
    _load_saved()

def _state_file() -> Path: return C.DATA / "verify_last.json"

def _load_saved():
    try:
        if C and _state_file().exists():
            d = json.loads(_state_file().read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d["running"] = False
                STATE.update(d)
    except Exception:
        pass

def _save_state():
    try:
        if not C: return
        _state_file().parent.mkdir(parents=True, exist_ok=True)
        C.BI.write_json_atomic(_state_file(), {k: v for k, v in STATE.items() if not k.startswith("_")})
    except Exception:
        pass

def _spawn(coro):
    t = asyncio.create_task(coro)
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)
    return t

def _models_with(cap: str) -> list:
    out = []
    for o in C._offers_now():
        p = o["p"]
        if p.get("speaks"): continue
        pn = p.get("name") or p["id"]
        for a in o["assets"]:
            nm = str(a.get("name") or "")
            if nm and not nm.startswith("pool~") and a.get("format") != "pool" and cap in (a.get("capabilities") or []):
                out.append((f"""{p["id"]}|{nm}""", f"{nm} on {pn}"))
    return sorted(out, key=lambda x: x[1].lower())

def _parse_pick(val: str) -> tuple:
    s = str(val or "").strip()
    return tuple(s.split("|", 1)) if "|" in s else ("", s)

def _default_cfg() -> dict:
    ident = C.AV.lib.get("identity", "primary") if C.AV.lib.has("identity", "primary") else {}
    cur = STATE.get("cfg") or {}
    return {
        "identity": cur.get("identity") or ("primary" if C.AV.lib.has("identity", "primary") else ""),
        "main": cur.get("main") if "main" in cur else str(ident.get("model") or ""),
        "decide": cur.get("decide") or "",
        "min_ctx": int(cur.get("min_ctx") or 32768),
        "min_streams": int(cur.get("min_streams") or 3),
        "objective": cur.get("objective") or "balanced",
        "auto_commit": cur.get("auto_commit", False),
    }

async def _monitored_call(p: dict, coro, label: str, expected_s: float = 30.0, is_load: bool = False):
    """Real Engine-Liveness Watchdog over Magpie /jobs + /api/llama/slots + /control/status.
    Never kills a healthy slow-SSD model load (tracks GPU+RAM growth & process liveness) or a healthy prompt prefill (`reading` with llama-server slot actively processing)."""
    task = asyncio.ensure_future(coro)
    t0 = time.perf_counter()
    check_s = max(30.0, min(2.0 * max(15.0, expected_s), expected_s + 60.0))
    hard_cap_s = max(300.0 if is_load else 240.0, check_s * 2.5)
    last_sig, stall_hits = None, 0
    try:
        while not task.done():
            if STATE.get("_stop"):
                task.cancel()
                try: await C.PROV.machine(p, "POST", "/control/kill", {"scope": "requests"}, timeout=6.0)
                except Exception: pass
                raise asyncio.CancelledError("Stopped by user")
            el = round(time.perf_counter() - t0, 1)
            prog, cur_sig, actively_alive = "", None, False
            try:
                jdoc = await C.PROV.machine(p, "GET", "/jobs", timeout=5.0)
                live = [j for j in (jdoc.get("jobs") or []) if j.get("phase") not in ("done", "error", "cancelled")]
                # Prefer active (reading/writing/loading) job over a queued background job!
                act_j = next((j for j in live if j.get("phase") != "queued"), live[0] if live else None)
                if act_j:
                    cu = act_j.get("ctx") or {}
                    ph = act_j.get("phase") or "working"
                    why_q = f" [{act_j['why_queued']}]" if ph == "queued" and act_j.get("why_queued") else ""
                    prog = f" | {ph} ({act_j.get('out_n', 0)} out, ctx {cu.get('used', 0)}/{cu.get('of', '?')}, {len(live)} job){why_q}"
                    cur_sig = (act_j.get("id"), ph, act_j.get("out_n"), cu.get("used"))
                if el > check_s:
                    # Active engine-level liveness check via /api/llama/slots (fallback to /control/status)
                    try:
                        ls = await C.PROV.machine(p, "GET", "/api/llama/slots", timeout=5.0)
                        gpu_g = float(ls.get("gpu_used_gb") or 0.0)
                        rss_g = float(ls.get("rss_gb") or 0.0)
                        if is_load:
                            if ls.get("status") == "starting" and ls.get("alive"):
                                actively_alive = True
                                cur_sig = ("loading", round(gpu_g, 1), round(rss_g, 1))
                                prog = f" | loading (GPU {gpu_g:.1f}GB, RSS {rss_g:.1f}GB)"
                        elif ls.get("processing", 0) > 0:
                            # llama-server confirms at least one slot is actively prefilling/decoding!
                            if act_j and act_j.get("phase") == "reading" and el < hard_cap_s:
                                actively_alive = True
                                prog += f" [slot active]"
                            else:
                                cur_sig = ("slots", tuple((s.get("id"), s.get("n_decoded"), s.get("n_past")) for s in ls.get("slots") or [] if s.get("processing")))
                        elif is_load and not ls.get("alive") and ls.get("status") != "stopped":
                            cur_sig = ("dead", ls.get("status"))
                    except Exception:
                        # Older Magpie without /api/llama/slots: fall back to /control/status GPU+RSS
                        cs = await C.PROV.machine(p, "GET", "/control/status", timeout=5.0)
                        gpu_g = float((cs.get("memory") or {}).get("gpu_used_gb") or 0.0)
                        if is_load:
                            cur_sig = ("loading", round(gpu_g, 1))
                            if any(s.get("status") == "starting" for s in (cs.get("services") or [])):
                                actively_alive = True
                        elif act_j and act_j.get("phase") == "reading" and el < hard_cap_s:
                            actively_alive = True
            except Exception:
                pass
            STATE["current"] = f"{label} ({el}s{prog})"
            if el > hard_cap_s:
                task.cancel()
                try: await C.PROV.machine(p, "POST", "/control/kill", {"scope": "requests"}, timeout=6.0)
                except Exception: pass
                raise RuntimeError(f"Active watchdog aborted `{label}` after exceeding hard cap {hard_cap_s:.0f}s (state={cur_sig})")
            if el > check_s:
                if actively_alive:
                    stall_hits = 0
                elif cur_sig is not None and cur_sig == last_sig:
                    stall_hits += 1
                else:
                    stall_hits = 0
                last_sig = cur_sig
                if stall_hits >= 5:
                    task.cancel()
                    try: await C.PROV.machine(p, "POST", "/control/kill", {"scope": "requests"}, timeout=6.0)
                    except Exception: pass
                    raise RuntimeError(f"Active watchdog aborted stalled step `{label}` after {el}s (zero engine progress across 5 checks; state={cur_sig})")
            await asyncio.sleep(2.5)
        return await task
    finally:
        if not task.done(): task.cancel()

async def _resolve_main(cfg: dict, user: str) -> tuple:
    pid, asset = _parse_pick(cfg.get("main", ""))
    if pid and asset and C.AV.lib.has("provider", pid): return C.AV.lib.get("provider", pid), asset
    ident = C.AV.lib.get("identity", cfg["identity"]) if cfg.get("identity") and C.AV.lib.has("identity", cfg["identity"]) else {}
    pid, asset = _parse_pick(str(ident.get("model") or ""))
    if pid and asset and C.AV.lib.has("provider", pid): return C.AV.lib.get("provider", pid), asset
    b = await C.ROLES.place(C.AV.lib, "main", {"needs": ["chat"]}, C._cands("main", ["default"]), None, {}, user)
    return C.AV.lib.get("provider", b["provider"]), b["asset"]

async def _resolve_decide(cfg: dict, user: str) -> tuple:
    want = str(cfg.get("decide") or "").strip().lower()
    if want in ("none", "skip", "script", "off"):
        return None, ""
    pid, asset = _parse_pick(cfg.get("decide", ""))
    if pid and asset and C.AV.lib.has("provider", pid): return C.AV.lib.get("provider", pid), asset
    cands = C._cands("judge", ["default"]) or C._cands("decide", ["default"])
    if cands:
        try:
            b = await C.ROLES.place(C.AV.lib, "judge", {"needs": ["decide"]}, cands, None, {}, user)
            return C.AV.lib.get("provider", b["provider"]), b["asset"]
        except Exception:
            pass
    for val, _ in _models_with("decide"):
        p2, a2 = _parse_pick(val)
        if any(k in a2.lower() for k in ("kev", "jev", "decide")): return C.AV.lib.get("provider", p2), a2
    return None, ""

async def _execute_all(user: str, cfg: dict, mode: str):
    from tools.aviary import fit as FIT
    STATE.clear()
    STATE.update({
        "running": True, "_stop": False, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "finished": "", "current": "Mapping cluster route parameter space ...", "cfg": cfg,
        "route_map": {}, "envelope": {}, "gauges": {}, "checks": [], "together": {}, "actions": [], "enacted": [], "error_detail": "",
    })
    _save_state()
    try:
        STATE["current"] = "Phase 1/5: Measuring ALL candidate routes across every node (stated vs actual) ..."
        rmap = await C.AV.resources.map_portal_routes(measure_bw=(mode != "quick"), mb=4, objective=cfg["objective"], apply_live=True)
        STATE["route_map"] = {k: v for k, v in rmap.items() if k != "nodes"}
        touched_ps = []
        if cfg.get("auto_commit"):
            c_rt = C.AV.resources.apply_ordered_routes(rmap, user=user)
            STATE["actions"].extend(c_rt)
            STATE["enacted"].extend(c_rt)
        _save_state()
        if mode == "routes_only": return

        p, asset = await _resolve_main(cfg, user)
        touched_ps.append(p)
        pn = p.get("name") or p["id"]
        STATE["current"] = f"Phase 2/5: Computing backend Operating Envelope (fit.py) for {asset} on {pn} ..."
        if cfg.get("auto_commit"):
            try:
                ld = await C.PROV.machine(p, "GET", "/api/optimizer/learned", timeout=8.0)
                ml = (ld.get("learned") or {}).get(asset) or {}
                if any(k in ml for k in ("bad_gpu_gb", "bad_ram_gb", "boot_faults")):
                    await C.PROV.machine(p, "POST", f"/api/optimizer/forget?model={C.quote(asset)}", {}, timeout=8.0)
                    msg_c = f"Cleared stale crash cap on {pn} for {asset}: {list(ml.keys())}"
                    STATE["actions"].append(msg_c)
                    STATE["enacted"].append(msg_c)
            except Exception:
                pass

        env = await FIT.envelope_for(p, asset, resources=C.AV.resources, min_ctx=cfg["min_ctx"], min_streams=cfg["min_streams"])
        STATE["envelope"] = env
        _save_state()

        rec = env.get("recommended") or {"slots": cfg["min_streams"], "per_q8": cfg["min_ctx"]}
        test_slots = max(cfg["min_streams"], int(rec["slots"]))
        test_ctx = max(cfg["min_ctx"], min(int(rec.get("per_q8") or cfg["min_ctx"]), 65536))
        warm_opts = {"portal_plan": True, "min_slots": test_slots, "parallel": test_slots, "num_ctx": test_ctx, "kv_cache_type": "q8_0"}
        t0 = time.perf_counter()
        exp_load = max(60.0, float(env.get("weights_gb") or 15.0) / max(float(env.get("disk_gb_s") or 0.14), 0.10) + 15.0)
        await _monitored_call(p, C.PROV.warm(p, "chat", asset, {"options": warm_opts}, hold=None), f"Loading {asset} on {pn}", expected_s=exp_load, is_load=True)
        load_s = round(time.perf_counter() - t0, 2)

        svcs = (await C.PROV.machine(p, "GET", "/services", timeout=10.0)).get("services") or []
        sv = next((x for x in svcs if x.get("model") == asset and x.get("status") == "up"), None) or {}
        plan_d = sv.get("plan") or {}
        plan_p, plan_e = plan_d.get("params") or {}, plan_d.get("est") or {}
        live_slots = int(sv.get("slots") or (sv.get("meta") or {}).get("parallel") or 1)
        live_ngl = plan_p.get("ngl")
        live_kv = (sv.get("meta") or {}).get("kv") or plan_p.get("kv_cache_type") or "?"
        live_pool = (sv.get("meta") or {}).get("kv_pool") or "split"
        live_ctx_tot = int((sv.get("meta") or {}).get("ctx") or plan_p.get("ctx") or 0)
        ngl_diag = ""
        if live_ngl == 0 and env.get("gpu_budget_gb", 0) > 0:
            ngl_diag = f"Loaded ngl=0 on GPU node {pn} (gpu_budget={plan_e.get('gpu_budget_gb')} GB, rules={plan_d.get('rules')}, notes={plan_d.get('notes')})"

        sys_probe = "You are running a Portal Server Asio calibration probe. Answer concisely in one short sentence.\n" + ("Static identity invariant: preserve prefix tokens across turns.\n" * 35)
        m_probe = [{"role": "system", "content": sys_probe}, {"role": "user", "content": "Reply with exactly: CAL_OK"}]
        r1 = await _monitored_call(p, C.PROV.run(p, "chat", {"model": asset, "messages": m_probe, "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 24, "temperature": 0, "reasoning_budget": 0}}), "B=1 cold prefill")
        u1 = r1.get("usage") or {}
        t_w = time.perf_counter()
        r2 = await _monitored_call(p, C.PROV.run(p, "chat", {"model": asset, "messages": [*m_probe, {"role": "assistant", "content": (r1.get("text") or "CAL_OK").strip()}, {"role": "user", "content": "Follow-up delta check: confirm in one short sentence."}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 32, "temperature": 0, "reasoning_budget": 0}}), "B=1 warm delta")
        warm_wall = round(time.perf_counter() - t_w, 2)
        u2 = r2.get("usage") or {}
        prefill_tps = round(u1["prompt_n"] / (u1["prompt_ms"] / 1000.0), 1) if u1.get("prompt_n") and u1.get("prompt_ms") else 0.0
        decode_b1 = round(u2["gen_n"] / (u2["gen_ms"] / 1000.0), 1) if u2.get("gen_n") and u2.get("gen_ms") else (round(u1["gen_n"] / (u1["gen_ms"] / 1000.0), 1) if u1.get("gen_n") and u1.get("gen_ms") else 0.0)

        kv_fn = f"core___asio_cal__s{live_slots}_{live_pool}.bin"
        t_fin = time.perf_counter()
        fin = await _monitored_call(p, C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": sys_probe}], "filename": kv_fn}, timeout=300.0), "Core KV save")
        fin_s = round(time.perf_counter() - t_fin, 2)
        await C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "user", "content": "Wipe slot."}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 2, "reasoning_budget": 0}})
        t_res = time.perf_counter()
        rst = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": kv_fn}, timeout=30.0)
        rst_ms = round((time.perf_counter() - t_res) * 1000, 1)
        t_hi = time.perf_counter()
        r_hi = await _monitored_call(p, C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "system", "content": sys_probe}, {"role": "user", "content": "hi"}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 24, "temperature": 0, "reasoning_budget": 0}}), "Post-restore 'hi'")
        hi_s = round(time.perf_counter() - t_hi, 2)
        u_hi = r_hi.get("usage") or {}
        t_cl = time.perf_counter()
        cln = await C.PROV.machine(p, "POST", "/api/cache/clone", body={"from_slot": 1, "to_slot": 2}, timeout=30.0) if live_slots >= 2 else {"cloned": False}
        cln_ms = round((time.perf_counter() - t_cl) * 1000, 1)

        b_meas = {}
        for b_n in ([2, 4] if live_slots >= 4 else [2] if live_slots >= 2 else []):
            async def _one_b(i: int):
                sl = i if i < live_slots else 0
                r = await C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "user", "content": f"Stream {i}: write numbers 1 to 25 separated by commas."}], "think": False, "options": {"id_slot": sl, "cache_prompt": False, "num_predict": 50, "temperature": 0, "reasoning_budget": 0}})
                u = r.get("usage") or {}
                return int(u.get("gen_n") or 0), (round(u["gen_n"] / (u["gen_ms"] / 1000.0), 1) if u.get("gen_n") and u.get("gen_ms") else 0.0)
            tb = time.perf_counter()
            outs = await _monitored_call(p, asyncio.gather(*(_one_b(i) for i in range(b_n))), f"Batch B={b_n}")
            wb = round(time.perf_counter() - tb, 2)
            b_meas[f"B={b_n}"] = {"wall_s": wb, "agg_tps": round(sum(x[0] for x in outs) / max(wb, 0.01), 1), "min_stream_tps": min((x[1] for x in outs if x[1]), default=0.0)}

        dp, dasset = await _resolve_decide(cfg, user)
        dec_g = {"configured": False, "skipped": str(cfg.get("decide") or "").strip().lower() in ("none", "skip", "script", "off")}
        warmed_same_node_decide = None
        if dp and dasset:
            touched_ps.append(dp)
            same_node = (dp["id"] == p["id"])
            if same_node: warmed_same_node_decide = dp
            await _monitored_call(dp, C.PROV.warm(dp, "decide", dasset, {"_warm_role": "decide", "options": {"num_ctx": 4096, "parallel": 1, "keep": not same_node}}, hold=None), f"Warming decide {dasset}", expected_s=45.0, is_load=True)
            ts = time.perf_counter()
            dr = await C.PROV.run(dp, "decide", {"model": dasset, "instructions": "Route message.", "state": "create a new Muninn project", "input": "create a new Muninn project", "choices": {"chat": "Casual chat", "task": "Needs tools or projects", "reason": "Deep reasoning"}})
            dms = round((time.perf_counter() - ts) * 1000, 1)
            dsvcs = (await C.PROV.machine(dp, "GET", "/services", timeout=8.0)).get("services") or []
            dec_g = {"configured": True, "provider": dp.get("name") or dp["id"], "asset": dasset, "ms": dms, "mode": (dr.get("result") or {}).get("mode"), "resident": any(s.get("name") == "llama:decide" and s.get("status") == "up" for s in dsvcs)}

        ex_b = {"model": asset, "messages": [{"role": "system", "content": "Slot 0 executive clock. Reply with {\"action\":\"idle\"}."}, {"role": "user", "content": "Clock: 12:00:00 | Active: 0"}], "think": False, "options": {"id_slot": 0, "cache_prompt": True, "num_predict": 20, "temperature": 0, "reasoning_budget": 0}}
        await C.PROV.run(p, "chat", ex_b)
        te0 = time.perf_counter()
        await C.PROV.run(p, "chat", {**ex_b, "messages": [{"role": "system", "content": "Slot 0 executive clock. Reply with {\"action\":\"idle\"}."}, {"role": "user", "content": "Clock: 12:00:15 | Active: 0"}]})
        exec_min_s = round(time.perf_counter() - te0, 2)

        C.AV.resources.record_runtime_observation(p["id"], asset, {
            "prefill_tps": prefill_tps, "decode_tps": decode_b1, "load_s": load_s, "warm_s": warm_wall,
            "ram_gb_loaded": sv.get("rss_gb") or plan_e.get("ram_gb"), "gpu_gb_loaded": plan_e.get("gpu_gb"),
            "kv_ratio": plan_e.get("kv_correction"), "kv_restore_ms": rst_ms, "clone_ms": cln_ms,
        })
        STATE["envelope"] = await FIT.envelope_for(p, asset, resources=C.AV.resources, min_ctx=cfg["min_ctx"], min_streams=cfg["min_streams"])
        STATE["gauges"] = {
            "load_s": load_s, "slots": live_slots, "ctx_tot": live_ctx_tot, "kv": live_kv, "kv_pool": live_pool,
            "ngl": live_ngl, "layers": env.get("layers"), "ngl_diag": ngl_diag, "gpu_budget_gb": plan_e.get("gpu_budget_gb"), "gpu_est_gb": plan_e.get("gpu_gb"),
            "prefill_tps": prefill_tps, "decode_b1": decode_b1, "warm_append_s": warm_wall, "warm_cache_n": int(u2.get("cache_n") or 0),
            "kv_finalize_s": fin_s, "kv_method": fin.get("method"), "kv_tokens": fin.get("n_saved"),
            "kv_restore_ms": rst_ms, "kv_restore_ok": bool(rst.get("restored")), "hi_s": hi_s, "hi_cache_n": int(u_hi.get("cache_n") or 0), "hi_read_n": int(u_hi.get("prompt_n") or 0),
            "clone_ms": cln_ms, "clone_ok": bool(cln.get("cloned")),
            "batching": b_meas, "decide": dec_g, "exec_min_s": exec_min_s,
        }
        _save_state()

        STATE["current"] = "Phase 4/5: Checking User Parity, Scope Bounding, Shadow Staging, Muninn & On-Hand Forwarding ..."
        checks = []
        sc = C.ENV["services"]["scope"]
        ident = C.AV.lib.get("identity", cfg["identity"]) if cfg.get("identity") and C.AV.lib.has("identity", cfg["identity"]) else {}
        acct = str(ident.get("account") or C.COLLAB.AI_USER)
        sid = sc["spawn"](acct, f"cal-{uuid.uuid4().hex[:5]}", also=[user], note="asio cal")
        try:
            ungr, _ = sc["why"](sid, "file:/_cal_never_granted", "edit")
            checks.append({"name": "User Parity & Scope Bounding", "ok": (acct in sc["accounts"]()) and (not sc["admin"](acct)) and (not ungr), "text": f"`{acct}` non-admin; ephemeral sub-user `{sid}` bounded."})
        finally:
            sc["end"](acct, sid)
        if C.AV.lib.has("space", "mine"):
            fm, sh = C.AV.space("mine", user)
            pr_rel = f".asio_cal_{uuid.uuid4().hex[:6]}.txt"
            try:
                sh.stage(pr_rel, "probe\n", author="asio_cal", tag="cal")
                ok_sh = (not fm.resolve(pr_rel).exists()) and any(e.get("path") == pr_rel for e in sh.pending())
                sh.reject(pr_rel)
                checks.append({"name": "Personal Space & Shadow Staging", "ok": ok_sh, "text": f"Staged/diffed/rejected inside `{fm.root}` without touching live disk."})
            finally:
                sh.reject(pr_rel); fm.resolve(pr_rel).unlink(missing_ok=True)
        try:
            from tools.muninn import projects as PR
            PR.set_collab_focus(user, "_asio_cal", acct, f"{user}/_cal_slug")
            f1 = any(k == (PR._clean_user(user), "_asio_cal") for k in PR.COLLAB_FOCUS)
            PR.set_collab_focus(user, "_asio_cal", acct, "")
            f2 = not any(k == (PR._clean_user(user), "_asio_cal") for k in PR.COLLAB_FOCUS)
            checks.append({"name": "Muninn & Collab Focus-Read", "ok": f1 and f2, "text": f"{len(PR.projects(user))} owner project(s); focus-read verified."})
        except Exception as e:
            checks.append({"name": "Muninn & Collab Focus-Read", "ok": False, "text": str(e)})
        t_blks = [{"text": "S", "level": "system", "order": 1}, {"file": "skills/__missing_cal__.md", "space": "mine", "level": "known", "order": 2}]
        _, _, kc = C.STEPS.arrange(C.AV.lib, t_blks, "B", [], {}, owner=user, include_known=False)
        _, _, kt = C.STEPS.arrange(C.AV.lib, t_blks, "B", [{"role": "user", "content": "hi"}], {}, owner=user, include_known=True)
        tpl = C.AV.lib.get("pipeline", "ai_user_turn") if C.AV.lib.has("pipeline", "ai_user_turn") else {}
        bl_st = next((s for s in (tpl.get("steps") or []) if s.get("id") == "branch_launch"), {})
        checks.append({"name": "Context Blocks & Slot 2+ On-Hand Forwarding", "ok": (kc == [] and len(kt) == 1 and "unavailable" in kt[0]["text"].lower() and "known" in (bl_st.get("needs") or [])), "text": "Core KV skips On-hand; missing On-hand non-fatal; Slot 2+ receives known blocks."})
        offers = C._offers_now()
        eco = {c: sum(1 for o in offers for a in o["assets"] if c in (a.get("capabilities") or [])) for c in ("speech_to_text", "text_to_speech", "knowledge_query", "vision", "web_search", "image_generate", "pose_read")}
        checks.append({"name": "Ecosystem Capabilities (Severable)", "ok": True, "text": " | ".join(f"{k}: {v}" for k, v in eco.items())})
        STATE["checks"] = checks
        _save_state()

        if mode == "quick": return

        STATE["current"] = "Phase 5/5: Running Combined 'All Together' Proof (Slot 2 Tools + Slot 0 Clock + Decide + Slot 1 Warm Chat) ..."
        await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": kv_fn}, timeout=25.0)
        branch_plan = {
            "id": "asio_together_branch", "name": "Asio Together: Slot 2 Tool Branch",
            "roles": {"main": {"needs": ["chat"]}}, "params": {},
            "steps": [{
                "id": "work", "type": "agent", "needs": [], "gives": ["text", "calls", "rounds_used"],
                "config": {
                    "role": "main", "mode": "task", "rounds": 4, "num_ctx": min(16384, test_ctx),
                    "system": "Step 1: call `read_block` with id='together_key'. Step 2: immediately call `finish` with status='done' and include the exact key in summary. Stay brief.",
                    "messages": [{"role": "user", "content": "Read together_key and call finish immediately."}],
                    "known": [{"kind": "context", "id": "together_key", "name": "Together Key", "about": "Key for combined proof", "text": "KEY=TOGETHER_PASS_99"}],
                    "body": {"think": False, "options": {"id_slot": 2 if live_slots >= 2 else 0, "num_predict": 120, "reasoning_budget": 0}},
                    "give": {"text": "text", "calls": "calls", "rounds_used": "rounds"},
                },
            }],
        }
        t_tog = time.perf_counter()
        br_rid = await C.AV.start(branch_plan, {}, owner=user, pins={"main": {"provider": p["id"], "asset": asset}}, priority=0)
        try:
            await asyncio.sleep(0.35)
            async def _slot1_interactive():
                td0 = time.perf_counter()
                dec_ms_live = 0.0
                if dp and dasset:
                    await C.PROV.run(dp, "decide", {"model": dasset, "instructions": "Route.", "state": "hi quick check", "input": "hi quick check", "choices": {"chat": "chat", "task": "task"}})
                    dec_ms_live = round((time.perf_counter() - td0) * 1000, 1)
                ts1 = time.perf_counter()
                rs1 = await C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "system", "content": sys_probe}, {"role": "user", "content": "Quick check while Slot 2 works: reply in 1 short sentence."}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 30, "temperature": 0, "reasoning_budget": 0}})
                s1_end = time.perf_counter()
                u_s1 = rs1.get("usage") or {}
                return {"decide_ms": dec_ms_live, "wall_s": round(s1_end - ts1, 2), "end_t": s1_end, "cache_n": int(u_s1.get("cache_n") or 0), "prompt_n": int(u_s1.get("prompt_n") or 0), "decode_tps": round(u_s1["gen_n"] / (u_s1["gen_ms"] / 1000.0), 1) if u_s1.get("gen_n") and u_s1.get("gen_ms") else 0.0}
            async def _slot0_tick():
                ts0 = time.perf_counter()
                await C.PROV.run(p, "chat", ex_b)
                return round(time.perf_counter() - ts0, 2)
            async def _wait_branch():
                return await C.AV.director.wait(br_rid), time.perf_counter()

            s1_res, s0_s, (br_st, br_end) = await _monitored_call(p, asyncio.gather(_slot1_interactive(), _slot0_tick(), _wait_branch()), "Combined Slot 0+1+2 + Decide", expected_s=120.0)
            br_r = C.AV.director.runs[br_rid]
            br_calls = [c.get("name") for c in (br_r.data.get("calls") or []) if isinstance(c, dict)]
            br_ok = (br_st == "done" and "read_block" in br_calls and "TOGETHER_PASS_99" in str(br_r.data.get("text") or ""))
            culprit = ""
            if live_ngl == 0 and env.get("gpu_budget_gb", 0) > 0: culprit = f"Loaded ngl=0/{env.get('layers')} (CPU only) despite GPU ceiling {env.get('gpu_budget_gb')} GB."
            elif s1_res["cache_n"] == 0: culprit = "Slot 1 missed Core KV cache (cache_n=0) under concurrent load."
            elif not (s1_res["end_t"] < br_end) and (br_end - t_tog) > (s1_res["wall_s"] + 2.0): culprit = "Slot 1 waited behind Slot 2 instead of finishing concurrently."
            STATE["together"] = {
                "ok": br_ok and s1_res["cache_n"] > 0 and (live_ngl != 0 or not env.get("gpu_budget_gb")),
                "total_s": round(time.perf_counter() - t_tog, 2),
                "slot1": s1_res, "slot0_s": s0_s,
                "slot2": {"state": br_st, "wall_s": round(br_end - t_tog, 2), "rounds": br_r.data.get("rounds_used"), "calls": br_calls, "verified": br_ok},
                "slot1_finished_first": s1_res["end_t"] < br_end, "culprit": culprit,
            }
        finally:
            if br_rid in C.AV.director.runs and C.AV.director.runs[br_rid].meta["state"] in C.LIVE: C.AV.director.stop(br_rid, now=True)
            try: C.AV.director.remove(br_rid)
            except Exception: pass
    except asyncio.CancelledError:
        STATE["actions"].append("Calibration stopped by user.")
    except Exception as e:
        failed_at = STATE.get("current") or "unknown phase"
        STATE["error"] = f"Failed during [{failed_at}]: {type(e).__name__}: {e}"
        diag = []
        for tp in list(locals().get("touched_ps") or []):
            try:
                svs = (await C.PROV.machine(tp, "GET", "/services", timeout=5.0)).get("services") or []
                cr = await C.PROV.machine(tp, "GET", "/api/optimizer/last_crash", timeout=5.0)
                diag.append(f"""{tp.get("name") or tp["id"]}: services={[(s.get("name"), s.get("status"), s.get("active")) for s in svs]} | last_crash={cr.get("kind") or "none"}""")
            except Exception: pass
        STATE["error_detail"] = "\n".join(diag)
    finally:
        # Guaranteed cleanup: NEVER leave test requests or focus holds blocking N2/N3 for Tessa!
        for tp in {tp["id"]: tp for tp in (locals().get("touched_ps") or [])}.values():
            try:
                jdoc = await C.PROV.machine(tp, "GET", "/jobs", timeout=4.0)
                live_rem = [j for j in (jdoc.get("jobs") or []) if j.get("phase") not in ("done", "error", "cancelled")]
                if live_rem:
                    await C.PROV.machine(tp, "POST", "/control/kill", {"scope": "requests"}, timeout=6.0)
                    await asyncio.sleep(0.8)
            except Exception: pass
        if (wdp := locals().get("warmed_same_node_decide")):
            try: await C.PROV.machine(wdp, "POST", "/services/llama:decide/stop", {}, timeout=10.0)
            except Exception: pass
            try: await C.PROV.machine(tp, "POST", "/warm/let_go", body={}, timeout=4.0)
            except Exception: pass
        STATE["running"] = False
        STATE["current"] = ""
        STATE["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save_state()
        await C._push_changed(user, "verify", "providers", "machines", "resources")

def _md_report() -> str:
    rmap, env, g, tog = STATE.get("route_map") or {}, STATE.get("envelope") or {}, STATE.get("gauges") or {}, STATE.get("together") or {}
    lines = [
        f"# Asio Parameter-Space Calibration & Verification Report ({STATE.get('finished') or STATE.get('started') or ''})",
        f"Main: `{env.get('model', '?')}` on `{env.get('provider_name', '?')}` | RAM `{env.get('ram_total_gb', '?')} GB` | GPU budget `{env.get('gpu_budget_gb', '?')} GB` | KV pool `~{env.get('kv_room_gb', '?')} GB` (`~{env.get('pool_q8', 0):,}` tok @ Q8_0, `~{env.get('pool_f16', 0):,}` @ F16, kv_ratio=`{env.get('kv_ratio', 1.0)}`)",
        "", "## 1. Measured Ordered Route Lists (Purely Performance-Ranked, Zero Device Bias)",
    ]
    for pid, info in (rmap.get("providers") or {}).items():
        rlist = ", ".join(f"`{r['iface']}@{r['ip']}` ({r.get('to_mb_s') or r.get('negotiated_mbit', 0)/8:.1f} MB/s, {r.get('rtt_ms', '?')}ms)" for r in info.get("routes") or [] if r.get("reachable"))
        lines.append(f"- **{info['name']}** (current `{info['current_url']}`): {rlist or 'no reachable routes'}")
    for d in rmap.get("deficits") or []:
        lines.append(f"- **[HARDWARE DEFICIT]** {d['name']}:{d['iface']} negotiated {d['negotiated_mbit']}M vs stated {d['stated_mbit']}M ({d['cause']}) — {'0 operational impact (bypassed via ' + d['active_route'] + ')' if d['bypassed'] else 'ACTIVE BOTTLENECK'}")
    if env.get("rows"):
        lines += ["", "## 2. Backend Operating Envelope (fit.py + resources.db)", "| Streams | Q8_0 Split/Slot | F16 Split/Slot | Unified Task Max | GPU Layers | Floor |", "|-|-|-|-|-|-|"]
        for r in env["rows"]:
            lines.append(f"| {r['slots']} | {r['per_q8']:,} | {r['per_f16']:,} | {r['unified_task_max']:,} | {r['ngl']}/{r['of_layers']} | {'YES' if r['meets_floor'] else 'no'} |")
    if g:
        lines += [
            "", "## 3. Measured Engine & KV Gauges (Folded into resources.db)",
            f"- **Loaded:** {g.get('slots')} slots ({g.get('kv_pool')}), `{g.get('ctx_tot', 0):,}` total ctx, kv=`{g.get('kv')}`, **`ngl={g.get('ngl')}/{g.get('layers')}`** (load `{g.get('load_s')}s`)",
            f"- **B=1:** prefill `{g.get('prefill_tps')} t/s`, decode `{g.get('decode_b1')} t/s`, warm append `{g.get('warm_append_s')}s` (cached `{g.get('warm_cache_n')}`)",
            f"- **Core KV:** save `{g.get('kv_finalize_s')}s` (`{g.get('kv_method')}`, `{g.get('kv_tokens')}` tok) -> restore `{g.get('kv_restore_ms')}ms` -> `'hi'` `{g.get('hi_s')}s` (cached `{g.get('hi_cache_n')}`, read `{g.get('hi_read_n')}`) | clone `{g.get('clone_ms')}ms`",
            f"- **Batching:** `{g.get('batching')}` | **Decide:** `{g.get('decide')}` | **Slot 0 Min Tick Gauge:** `{g.get('exec_min_s')}s`",
        ]
        if g.get("ngl_diag"): lines.append(f"- **GPU DIAG:** {g['ngl_diag']}")
    if tog:
        s1, s2 = tog.get("slot1") or {}, tog.get("slot2") or {}
        lines += [
            "", "## 4. Combined 'All Together' Concurrent Proof",
            f"- **Result:** `{'PASS' if tog.get('ok') else 'OBSTACLE'}` (total `{tog.get('total_s')}s`, Slot 1 finished before Slot 2: `{tog.get('slot1_finished_first')}`)",
            f"- **Slot 1:** decide `{s1.get('decide_ms')}ms` + reply `{s1.get('wall_s')}s` (cached `{s1.get('cache_n')}`, read `{s1.get('prompt_n')}`, decode `{s1.get('decode_tps')} t/s`)",
            f"- **Slot 0:** `{tog.get('slot0_s')}s` | **Slot 2 Tools:** `{s2.get('state')}` in `{s2.get('wall_s')}s`, calls=`{s2.get('calls')}`, verified=`{s2.get('verified')}`",
        ]
        if tog.get("culprit"): lines.append(f"- **Culprit:** {tog['culprit']}")
    return "\n".join(lines)

async def p_verify(c) -> str:
    cfg, running, fid = _default_cfg(), bool(STATE.get("running")), c.face["id"]
    poll = C.BESIDE["status_view"]._again(c, 2) if running and c.key else ""
    chats = [("", "(Identity model)")] + _models_with("chat")
    decs = [("", "(Auto-discover decide model)"), ("none", "Skip / Script-only (no decide model)")] + _models_with("decide")
    idents = [("", "(none)")] + [(i["id"], f"{i.get('name') or i['id']} ({i.get('account') or 'default'})") for i in C.AV.lib.list("identity")]
    opt = lambda pairs, cur: "".join(f"""<option value="{C._esc(v)}"{" selected" if str(v) == str(cur) else ""}>{C._esc(lbl)}</option>""" for v, lbl in pairs)
    form_id = "cv-verify-f"

    top = f"""<form id="{form_id}" class="list-row" onsubmit="return false">
        <div class="row" style="flex-wrap:wrap;gap:.35rem">
            <label class="grow">Entity<select name="identity" class="module-select" style="width:100%">{opt(idents, cfg["identity"])}</select></label>
            <label class="grow">Main model<select name="main" class="module-select" style="width:100%">{opt(chats, cfg["main"])}</select></label>
            <label class="grow">Decide model<select name="decide" class="module-select" style="width:100%">{opt(decs, cfg["decide"])}</select></label>
        </div>
        <div class="row" style="flex-wrap:wrap;gap:.45rem;margin-top:.35rem;align-items:center">
            <label>Min Ctx Floor<input type="number" name="min_ctx" value="{cfg["min_ctx"]}" min="8192" step="4096" class="module-select" style="width:7em"></label>
            <label>Min Streams Floor<input type="number" name="min_streams" value="{cfg["min_streams"]}" min="1" max="16" class="module-select" style="width:4.5em"></label>
            <label>Route Objective<select name="objective" class="module-select">{opt([("balanced", "Balanced (speed + RTT)"), ("throughput", "Max Throughput (MB/s)"), ("latency", "Min Latency (RTT)")], cfg["objective"])}</select></label>
            <label><input type="checkbox" name="auto_commit" value="1"{" checked" if cfg["auto_commit"] else ""}> Auto-commit best routes &amp; clear stale caps</label>
        </div>
        <div class="row" style="flex-wrap:wrap;gap:.35rem;margin-top:.4rem">
            {f'<span class="chip cv-mid">&#x23F3; {C._esc(STATE.get("current") or "working ...")}</span><span class="grow"></span>' + C._btn("Stop", "verify_stop", "ui-btn cv-small cv-danger", face=fid) if running else
             C._btn("Map Space, Calibrate & Run Combined Proof", "verify_run", "ui-btn", face=fid, mode="full", include="#" + form_id) +
             C._btn("Map Routes Only", "verify_run", "ui-btn cv-small", face=fid, mode="routes_only", include="#" + form_id) +
             C._btn("Envelope + Gauges (No Combined)", "verify_run", "ui-btn cv-small", face=fid, mode="quick", include="#" + form_id) +
             '<span class="grow"></span>' + (C._btn("Clear", "verify_clear", "ui-btn cv-small", face=fid) if STATE.get("finished") else "")}
        </div>
    </form>"""

    err_det = f"""<pre class="quote-block mono cv-log">{C._esc(STATE["error_detail"])}</pre>""" if STATE.get("error_detail") else ""
    err_h = (C._note(STATE["error"], True) + err_det) if STATE.get("error") else ""
    enacted_list = STATE.get("enacted") or []
    enacted_h = (f"""<div class="list-row"><b>Enacted Changes (Persisted to Portal/Nodes):</b>""" + "".join(f"""<div class="cv-note">&#x2713; {C._esc(x)}</div>""" for x in enacted_list) + "</div>") if enacted_list else ("""<div class="cv-dim" style="margin:.25rem 0"><b>Enacted Changes:</b> none (measurement/read-only run — click an Apply/Commit button below to persist changes).</div>""" if STATE.get("finished") else "")

    rmap, r_h = STATE.get("route_map") or {}, ""
    if rmap.get("providers"):
        any_change = any(info.get("would_change") for info in rmap["providers"].values())
        commit_btn = C._btn("Approve & Commit Ordered Routes to Portal", "verify_apply_routes", "ui-btn cv-small", face=fid) if any_change else '<span class="chip cv-ok">Active routes match measured best</span>'
        blocks = ""
        for pid, info in rmap["providers"].items():
            rows = ""
            for rank, r in enumerate(info.get("routes") or [], 1):
                st_s = f"{r['stated_mbit']}M stated / {r['negotiated_mbit']}M neg" if r.get("stated_mbit") else "configured"
                ms_s = f"{r.get('to_mb_s', '-')} / {r.get('from_mb_s', '-')} MB/s | {r.get('rtt_ms', '-')}ms" if r.get("reachable") else "unreachable from portal"
                chip = '<span class="chip cv-ok">#1 best</span>' if (rank == 1 and r.get("reachable")) else ('<span class="chip">failover #' + str(rank) + '</span>' if r.get("reachable") else '<span class="chip cv-dim">unreachable</span>')
                rows += f"""<tr><td>{chip}</td><td class="mono">{C._esc(r["iface"])} ({C._esc(r["ip"])})</td><td>{C._esc(st_s)}</td><td class="mono">{C._esc(ms_s)}</td><td class="mono">{r["score"] if r.get("reachable") else "-"}</td></tr>"""
            blocks += f"""<details class="list-row"{" open" if info.get("would_change") else ""}><summary class="row"><b>{C._esc(info["name"])}</b><span class="mono cv-dim grow">{C._esc(" -> ".join(info.get("ordered_urls") or [info["current_url"]]))}</span></summary><table class="cv-tbl" style="width:100%"><tr><th>Order</th><th>Route</th><th>Stated / Neg</th><th>Measured (Up/Down | RTT)</th><th>Score</th></tr>{rows}</table></details>"""
        defs_h = ""
        for d in rmap.get("deficits") or []:
            fix_b = C._btn(f"Try {d['fix_how']}", "verify_link_fix", "ui-btn cv-small", face=fid, pid=d["pid"], iface=d["iface"], how=d["fix_how"]) if d.get("software_fixable") else ""
            defs_h += f"""<div class="row cv-dim" style="gap:.35rem;margin:.15rem 0">&#x1F527; <b>{C._esc(d["name"])}:{C._esc(d["iface"])}</b> {d["negotiated_mbit"]}M / {d["stated_mbit"]}M ({C._esc(d["cause"])}) — {"0 operational impact (bypassed via " + C._esc(d["active_route"]) + ")" if d["bypassed"] else "ACTIVE BOTTLENECK"}{fix_b}</div>"""
        acts_h = "".join(f"""<div class="cv-note">{C._esc(a)}</div>""" for a in STATE.get("actions") or [])
        r_h = f"""<div class="list-row"><div class="row" style="gap:.35rem;flex-wrap:wrap"><b class="grow">1. Empirical Route Parameter Space (resources.py -&gt; providers.py)</b>{commit_btn}</div>{acts_h}{blocks}{defs_h}</div>"""

    env, e_h = STATE.get("envelope") or {}, ""
    if env.get("rows"):
        e_rows = ""
        for r in env["rows"]:
            ap_s = C._btn("Apply split", "verify_apply_point", "ui-btn cv-small", face=fid, slots=r["slots"], num_ctx=r["per_q8"], kv_type="q8_0", kv_pool="") if r["meets_floor"] else ""
            ap_u = C._btn("Apply unified", "verify_apply_point", "ui-btn cv-small", face=fid, slots=r["slots"], num_ctx=cfg["min_ctx"], branch_num_ctx=r["unified_task_max"], kv_type="q8_0", kv_pool="unified") if (r["meets_floor"] and env.get("has_kvu") and r["unified_task_max"] >= cfg["min_ctx"]) else ""
            e_rows += f"""<tr><td><b>{r["slots"]}</b></td><td class="mono">{r["per_q8"]:,}</td><td class="mono">{r["per_f16"]:,}</td><td class="mono">{f'{r["unified_task_max"]:,}' if r["unified_task_max"] else "-"}</td><td>{r["ngl"]}/{r["of_layers"]}</td><td>{ap_s}{ap_u}</td></tr>"""
        e_h = f"""<div class="list-row"><b>2. Derived Operating Envelope (fit.py + resources.db) — {C._esc(env.get("model", ""))} on {C._esc(env.get("provider_name", ""))}</b>
            {C._dim(f'RAM {env.get("ram_total_gb")} GB | GPU ceiling {env.get("gpu_budget_gb")} GB | Weights {env.get("weights_gb")} GB | KV pool ~{env.get("kv_room_gb")} GB (~{env.get("pool_q8", 0):,} tok @ Q8_0, kv_ratio={env.get("kv_ratio", 1.0)} | max {env.get("max_streams_at_floor")} streams >= {cfg["min_ctx"]:,})')}
            <table class="cv-tbl" style="width:100%"><tr><th>Streams</th><th>Q8_0 Split/Slot</th><th>F16 Split/Slot</th><th>Unified Task Max</th><th>GPU Layers</th><th>Commit to Entity</th></tr>{e_rows}</table></div>"""

    g, g_h = STATE.get("gauges") or {}, ""
    if g:
        ngl_chip = """<span class="chip cv-bad">ngl=0 (CPU!)</span>""" if g.get("ngl_diag") else f"""<span class="chip cv-ok">ngl={g.get("ngl")}/{g.get("layers") or "?"}</span>"""
        kv_chip = """<span class="chip cv-ok">KV Reuse OK</span>""" if (g.get("hi_cache_n") or 0) > 0 else """<span class="chip cv-bad">KV Reuse Broken</span>"""
        dec = g.get("decide") or {}
        dec_s = f"""{dec.get("asset")} on {dec.get("provider")}: {dec.get("ms")}ms ({dec.get("mode")}), resident={dec.get("resident")}""" if dec.get("configured") else "script only"
        b_s = " | ".join(f"""{k}: agg {v["agg_tps"]} t/s, min {v["min_stream_tps"]} t/s ({v["wall_s"]}s)""" for k, v in (g.get("batching") or {}).items()) or "single slot"
        g_h = f"""<div class="list-row"><div class="row" style="gap:.35rem;flex-wrap:wrap"><b>3. Live Engine &amp; KV Gauges (Recorded to resources.db)</b>{ngl_chip}{kv_chip}</div>
            {C._note(g["ngl_diag"], True) if g.get("ngl_diag") else ""}
            <table class="cv-tbl" style="width:100%">
                <tr><td><b>Loaded</b></td><td>{g.get("slots")} slots ({C._esc(g.get("kv_pool"))}) | {g.get("ctx_tot", 0):,} total ctx | kv={C._esc(g.get("kv"))} | load {g.get("load_s")}s</td></tr>
                <tr><td><b>B=1 Speed</b></td><td>Prefill <b>{g.get("prefill_tps")} t/s</b> | Decode <b>{g.get("decode_b1")} t/s</b> | Warm append <b>{g.get("warm_append_s")}s</b> (cached {g.get("warm_cache_n")} tok)</td></tr>
                <tr><td><b>Core KV</b></td><td>Save {g.get("kv_finalize_s")}s ({C._esc(g.get("kv_method"))}, {g.get("kv_tokens")} tok) -&gt; Restore <b>{g.get("kv_restore_ms")}ms</b> -&gt; 'hi' <b>{g.get("hi_s")}s</b> (cached {g.get("hi_cache_n")}, read {g.get("hi_read_n")}) | Clone 1-&gt;2: {g.get("clone_ms")}ms</td></tr>
                <tr><td><b>Batching &amp; Decide</b></td><td>{C._esc(b_s)} | Decide: {C._esc(dec_s)}</td></tr>
                <tr><td><b>Exec Clock Gauge</b></td><td>Slot 0 min tick <b>{g.get("exec_min_s")}s</b> (informational gauge — set clock to any interval &gt;= {max(5, int((g.get("exec_min_s") or 3) * 2))}s)</td></tr>
            </table></div>"""

    tog, t_h = STATE.get("together") or {}, ""
    if tog:
        s1, s2 = tog.get("slot1") or {}, tog.get("slot2") or {}
        t_chip = """<span class="chip cv-ok">ALL TOGETHER: PASS</span>""" if tog.get("ok") else """<span class="chip cv-bad">ALL TOGETHER: OBSTACLE</span>"""
        t_h = f"""<div class="list-row"><div class="row" style="gap:.35rem"><b>4. Combined "All Together" Concurrent Proof</b>{t_chip}<span class="cv-dim">total {tog.get("total_s")}s</span></div>
            {C._note("Culprit: " + tog["culprit"], True) if tog.get("culprit") else ""}
            <table class="cv-tbl" style="width:100%">
                <tr><td><b>Slot 1 (Interactive)</b></td><td>Decide {s1.get("decide_ms")}ms + Reply <b>{s1.get("wall_s")}s</b> | cached {s1.get("cache_n")}, read {s1.get("prompt_n")}, decode {s1.get("decode_tps")} t/s | Finished before Slot 2: <b>{tog.get("slot1_finished_first")}</b></td></tr>
                <tr><td><b>Slot 0 (Exec Tick)</b></td><td><b>{tog.get("slot0_s")}s</b> concurrent</td></tr>
                <tr><td><b>Slot 2 (Tools)</b></td><td>{C._esc(s2.get("state"))} in <b>{s2.get("wall_s")}s</b> | rounds={s2.get("rounds")} | calls={C._esc(s2.get("calls"))} | verified={s2.get("verified")}</td></tr>
            </table></div>"""

    c_h = ""
    if STATE.get("checks"):
        rows = "".join(f"""<div class="row" style="gap:.35rem;margin:.15rem 0"><span class="chip {'cv-ok' if x['ok'] else 'cv-bad'}">{'OK' if x['ok'] else 'FAIL'}</span><b>{C._esc(x["name"])}:</b><span class="cv-dim grow">{C._esc(x["text"])}</span></div>""" for x in STATE["checks"])
        c_h = f"""<div class="list-row"><b>5. First-Principles Governance &amp; Ecosystem</b>{rows}</div>"""

    rep_h = f"""<details class="list-row"><summary class="cv-dim"><b>Copyable Markdown Calibration Report</b></summary><textarea class="cm-input mono" rows="12" style="width:100%" readonly>{C._esc(_md_report())}</textarea></details>""" if STATE.get("finished") else ""
    return f"""<div id="cv-verify" {poll}>{C._dim("Backed directly by Aviary's empirical resources.db, ordered-route providers.py, and fit.py solver. Specify bare-minimum floors only; all limits and route orders derive from tested data.")}{top}{err_h}{enacted_h}{r_h}{e_h}{g_h}{t_h}{c_h}{rep_h}</div>"""

async def _h_run(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin runs cluster calibration.", True), "cv-msg")
    if STATE.get("running"): return imr.oob(C._note("Calibration is already running.", False), "cv-msg")
    cfg = {
        "identity": str(payload.get("identity") or ""),
        "main": str(payload.get("main") or ""),
        "decide": str(payload.get("decide") or ""),
        "min_ctx": max(8192, int(payload.get("min_ctx") or 32768)),
        "min_streams": max(1, min(16, int(payload.get("min_streams") or 3))),
        "objective": str(payload.get("objective") or "balanced"),
        "auto_commit": str(payload.get("auto_commit") or "") in ("1", "on", "true", "True"),
    }
    _spawn(_execute_all(C._user(request), cfg, str(payload.get("mode") or "full")))
    await asyncio.sleep(0.02)
    return await C._refresh(request, imr, payload["face"], C._note("Started parameter-space calibration & verification."))

async def _h_stop(request, payload, imr):
    STATE["_stop"] = True
    return await C._refresh(request, imr, payload["face"], C._note("Stopping calibration ..."))

async def _h_clear(request, payload, imr):
    STATE.clear(); _save_state()
    return await C._refresh(request, imr, payload["face"], C._note("Cleared calibration state."))

async def _h_apply_routes(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin commits provider routes.", True), "cv-msg")
    rmap = STATE.get("route_map") or {}
    changed = C.AV.resources.apply_ordered_routes(rmap, user=C._user(request))
    for info in (rmap.get("providers") or {}).values():
        if info.get("ordered_urls"): info["current_url"] = info["ordered_urls"][0]; info["would_change"] = False
    STATE.setdefault("actions", []).extend(changed)
    STATE.setdefault("enacted", []).extend(changed)
    _save_state()
    C._changed(imr, "verify", "providers", "machines")
    return await C._refresh(request, imr, payload["face"], C._note("Committed ordered routes: " + ("; ".join(changed) or "already optimal.")))

async def _h_link_fix(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin runs node link fixes.", True), "cv-msg")
    p = C.AV.lib.get("provider", payload["pid"])
    try:
        res = await C.PROV.machine(p, "POST", "/node/link_fix", {"iface": payload["iface"], "how": payload["how"], "password": ""}, timeout=15.0)
        return imr.oob(C._note(res.get("said") or f"Applied {payload['how']} on {payload['iface']}."), "cv-msg")
    except Exception as e:
        return imr.oob(C._note(f"Link fix requires node root helper or physical check: {e}", True), "cv-msg")

async def _h_apply_point(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin updates entity operations.", True), "cv-msg")
    user, cfg = C._user(request), _default_cfg()
    ident = C.AV.lib.get("identity", cfg.get("identity") or "primary") if C.AV.lib.has("identity", cfg.get("identity") or "primary") else {}
    acct = str(ident.get("account") or C.COLLAB.AI_USER)
    cid = f"stream-{acct}"
    if not C.COLLAB.path(cid).exists(): return imr.oob(C._note(f"Stream {cid} not initialized yet — open Collab once.", True), "cv-msg")
    t = C._talk(user, cid)
    ins = {**(t.get("inputs") or {}), "at_once": int(payload["slots"]), "num_ctx": int(payload["num_ctx"]), "kv_type": str(payload.get("kv_type") or "q8_0"), "kv_pool": str(payload.get("kv_pool") or "")}
    if payload.get("branch_num_ctx"): ins["branch_num_ctx"] = int(payload["branch_num_ctx"])
    C._talk_save(user, {**t, "inputs": ins})
    STATE.setdefault("enacted", []).append(f"""Entity {acct}: {ins["at_once"]} slots x {ins["num_ctx"]:,} ({ins["kv_type"]}, {ins["kv_pool"] or "split"})""")
    _save_state()
    C._changed(imr, "tessa:status", "tessa:core_kv", "settings", "verify")
    return imr.oob(C._note(f"""Committed to {acct}: {ins["at_once"]} slots x {ins["num_ctx"]:,} ({ins["kv_type"]}, {ins["kv_pool"] or "split"})."""), "cv-msg")
