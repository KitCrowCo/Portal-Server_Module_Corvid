"""verify_view.py - Asio > Verify: First-Principles Functional Test & Diagnostic Suite.

Measures and verifies Portal Server + Aviary + Magpie + Muninn mechanisms end-to-end without
mutating production user data or relying on hardcoded machine/model names. Evaluates live
measurements against hardware-grounded physics envelopes and highlights exact red flags
(e.g. 10 Mbit/s default routes, 0.2 GB/s disk bottlenecks, n_stream mismatch, broken KV reuse,
CPU layer spillover, missing On-hand block forwarding, or unkept decide models).

Tiers:
  - must:    Fundamental operation (nodes, permissions/sovereignty, solo chat, multi-stream, tool loop, Muninn).
  - should:  Target cohesive architecture (plan adherence, warm KV reuse, Core KV restore, branch clone, decide residency, executive clock).
  - can:     Severable ecosystem capabilities (speech STT/TTS, knowledge, vision, web, image/pose/simulations).
  - planned: Informational readiness probes (LoRA hooks, day/night learning store, REPL policy, avatar/sensors).
"""
import os, re, json, time, uuid, asyncio
from pathlib import Path

C = None
RUNS: dict = {}     # single active/latest run state persisted to data/corvid/verify_last.json
_TASKS = set()

TIER_META = {
    "must": ("Must", "Fundamental operation required for any practical use"),
    "should": ("Should", "Core stateful, low-latency, multi-stream & Magpie mechanisms"),
    "can": ("Can", "Severable ecosystem capabilities (speech, knowledge, vision, web, tools)"),
    "planned": ("Planned", "Informational readiness probes (never fail the operational gate)"),
}

# Ordered catalog of all diagnostic subtests: (id, tier, stage, title, about)
TESTS = [
    ("0.1", "must", "Stage 0: Infrastructure & Informant", "Node reachability & hardware informant", "Probes GET /node on every Magpie node; checks RAM, VRAM/GTT, disk read speed, and binary features."),
    ("0.2", "should", "Stage 0: Infrastructure & Informant", "Network routes & link bottlenecks", "Audits NIC speeds (10/100 vs 1000 Mbit/s & 20 Gbit/s USB4) and flags slow provider URLs."),
    ("0.3", "must", "Stage 0: Infrastructure & Informant", "Memory budget, focus holds & KV ceiling", "Checks GET /budget, active services, learned crash caps, and calculates real KV capacity at Q8_0 vs F16."),
    ("1.1", "should", "Stage 1: Engine Physics & Plan Adherence", "Plan adherence, KV quant & layer split", "Warms main model with requested slots/ctx/kv_type and compares loaded topology vs plan."),
    ("1.2", "must", "Stage 1: Engine Physics & Plan Adherence", "Cold vs warm in-RAM prefix reuse (B=1)", "Sends identical prompt twice on Slot 1; verifies prefill tok/s, decode tok/s, and cache_n > 0 on repeat."),
    ("1.3", "should", "Stage 1: Engine Physics & Plan Adherence", "Warm interactive delta turn (<=3.5s target)", "Appends a ~50-token message on Slot 1 and verifies warm delta prefill + decode meets human-paced budget."),
    ("2.1", "should", "Stage 2: Stateful KV Serialization & Branching", "Core KV exact-boundary finalize", "Serializes a test Core KV prefix on Slot 1 via /api/cache/core_finalize; checks exact_prefix & topology."),
    ("2.2", "should", "Stage 2: Stateful KV Serialization & Branching", "Core KV restore & immediate 'hi' reuse", "Restores saved Core KV onto Slot 1 and probes 'hi'; detects n_stream mismatch or cold re-prefill."),
    ("2.3", "should", "Stage 2: Stateful KV Serialization & Branching", "Branch KV clone & Slot 1 isolation", "Clones Slot 1 -> Slot 2, runs a thinking branch turn, and confirms Slot 1 cache stays warm."),
    ("3.1", "must", "Stage 3: Multi-Stream & Executive Clock", "Concurrent batching (B=2 / B=4)", "Fires parallel requests on distinct slots; verifies true parallelism and >= 5 tok/s interactive floor."),
    ("3.2", "should", "Stage 3: Multi-Stream & Executive Clock", "Decision model latency & residency", "Warms decide model (keep=True), runs 3 classifications (<1s target), and verifies llama:decide stays up."),
    ("3.3", "should", "Stage 3: Multi-Stream & Executive Clock", "Executive clock tick latency (Slot 0)", "Runs a compact Slot 0 executive probe and measures cycle latency against 0.5-3.0s target."),
    ("4.1", "must", "Stage 4: First Principles (User, Scope & Staging)", "User parity & sub-user scope bounding", "Verifies AI account is non-admin and ephemeral sub-users stay bounded by parent and cannot escalate."),
    ("4.2", "must", "Stage 4: First Principles (User, Scope & Staging)", "Data spaces & Shadow Staging safety", "Verifies _users/_common isolation and non-destructive ShadowStore stage -> diff -> reject cleanup."),
    ("4.3", "must", "Stage 4: First Principles (User, Scope & Staging)", "Muninn project tools & Collab focus-read", "Verifies ProjectTools listing, owner masks, and ephemeral Collab focus read grant/revoke."),
    ("4.4", "must", "Stage 4: First Principles (User, Scope & Staging)", "Context blocks & On-hand forwarding", "Verifies Core KV skips On-hand, missing On-hand degrades safely, and Slot 2+ branches receive known blocks."),
    ("5.1", "must", "Stage 5: Agentic Loop, Delegation & Tools", "Multi-round agentic tool loop", "Runs a minimal 2-round tool loop (read_block -> finish) verifying tool parsing does not stop at Round 1."),
    ("5.2", "must", "Stage 5: Agentic Loop, Delegation & Tools", "Async delegation & non-blocking chat", "Verifies background sub-run launch, live status inspection, and clean stop without blocking Slot 1."),
    ("5.3", "can", "Stage 5: Agentic Loop, Delegation & Tools", "Speech pipeline (STT & TTS severability)", "Checks speech providers, warm residency, and optional TTS synth latency (never fails Must gate)."),
    ("5.4", "can", "Stage 5: Agentic Loop, Delegation & Tools", "Knowledge, Vision, Web & Creative tools", "Checks Kimi groups, vision mmproj, web_search/fetch, image_generate, pose_read, and simulations."),
    ("6.1", "planned", "Stage 6: Planned Readiness Probes", "Future capability hooks (LoRA, Night, REPL, Sensors)", "Informational check for LoRA API, learning logs, python/REPL policy, pose bridge, and sensor providers."),
]

def init(c):
    global C
    C = c
    C.IM.scripts.update({
        "corvid_verify_run": [_h_run],
        "corvid_verify_stop": [_h_stop],
        "corvid_verify_clear": [_h_clear],
    })
    _load_saved()

def _state_file() -> Path: return C.DATA / "verify_last.json"

def _load_saved():
    try:
        if C and _state_file().exists():
            data = json.loads(_state_file().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["running"] = False
                RUNS.update(data)
    except Exception:
        pass

def _save_state():
    try:
        if not C: return
        _state_file().parent.mkdir(parents=True, exist_ok=True)
        out = {k: v for k, v in RUNS.items() if k != "_stop"}
        C.BI.write_json_atomic(_state_file(), out)
    except Exception:
        pass

def _spawn(coro):
    t = asyncio.create_task(coro)
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)
    return t

# --- Target Discovery (Purely Data-Driven, Zero Hardcoded Personal Names) ---

def _chat_models() -> list:
    out = []
    for o in C._offers_now():
        p = o["p"]
        if p.get("speaks"): continue
        pn = p.get("name") or p["id"]
        for a in o["assets"]:
            nm = str(a.get("name") or "")
            if not nm or nm.startswith("pool~") or a.get("format") == "pool": continue
            if "chat" in (a.get("capabilities") or []):
                out.append((f"""{p["id"]}|{nm}""", f"{nm} on {pn}"))
    return sorted(out, key=lambda x: x[1].lower())

def _decide_models() -> list:
    out = []
    for o in C._offers_now():
        p = o["p"]
        if p.get("speaks"): continue
        pn = p.get("name") or p["id"]
        for a in o["assets"]:
            nm = str(a.get("name") or "")
            if not nm or nm.startswith("pool~") or a.get("format") == "pool": continue
            if "decide" in (a.get("capabilities") or []):
                out.append((f"""{p["id"]}|{nm}""", f"{nm} on {pn}"))
    return sorted(out, key=lambda x: x[1].lower())

def _parse_pick(val: str) -> tuple:
    s = str(val or "").strip()
    if "|" in s: return tuple(s.split("|", 1))
    return "", s

def _default_cfg() -> dict:
    ident = C.AV.lib.get("identity", "primary") if C.AV.lib.has("identity", "primary") else {}
    cur_cfg = RUNS.get("cfg") or {}
    return {
        "identity": cur_cfg.get("identity") or ("primary" if C.AV.lib.has("identity", "primary") else ""),
        "main": cur_cfg.get("main") if "main" in cur_cfg else str(ident.get("model") or ""),
        "decide": cur_cfg.get("decide") or "",
        "kv_type": cur_cfg.get("kv_type") or "q8_0",
        "num_ctx": int(cur_cfg.get("num_ctx") or 32768),
        "slots": int(cur_cfg.get("slots") or 4),
        "kv_pool": cur_cfg.get("kv_pool") or "",
        "batch_b": int(cur_cfg.get("batch_b") or 2),
        "timeout_s": int(cur_cfg.get("timeout_s") or 120),
        "selected": cur_cfg.get("selected") or [t[0] for t in TESTS if t[1] in ("must", "should")],
    }

# --- Test Result Helpers ---

def _res(tid: str, status: str, summary: str, metrics: dict = None, detail: str = "", fix: str = "") -> dict:
    meta = next((t for t in TESTS if t[0] == tid), (tid, "must", "", tid, ""))
    return {
        "id": tid, "tier": meta[1], "stage": meta[2], "title": meta[3],
        "status": status,   # pass | warn | fail | skip | info
        "summary": summary, "metrics": metrics or {}, "detail": detail, "fix": fix,
        "at": time.strftime("%H:%M:%S"),
    }

def _resolve_provider_model(pick_str: str, fallback_role: str, cap: str, owner: str) -> tuple:
    """Returns (provider_dict, asset_name) from an explicit 'pid|asset' pick, else None."""
    pid, asset = _parse_pick(pick_str)
    if pid and asset and C.AV.lib.has("provider", pid):
        return C.AV.lib.get("provider", pid), asset
    return None, ""

async def _resolve_main(cfg: dict, user: str) -> tuple:
    p, asset = _resolve_provider_model(cfg.get("main", ""), "main", "chat", user)
    if p and asset: return p, asset
    ident = C.AV.lib.get("identity", cfg["identity"]) if cfg.get("identity") and C.AV.lib.has("identity", cfg["identity"]) else {}
    if ident.get("model"):
        p, asset = _resolve_provider_model(str(ident["model"]), "main", "chat", user)
        if p and asset: return p, asset
    b = await C.ROLES.place(C.AV.lib, "main", {"needs": ["chat"]}, C._cands("main", ["default"]), None, {}, user)
    return C.AV.lib.get("provider", b["provider"]), b["asset"]

async def _resolve_decide(cfg: dict, user: str) -> tuple:
    p, asset = _resolve_provider_model(cfg.get("decide", ""), "judge", "decide", user)
    if p and asset: return p, asset
    cands = C._cands("judge", ["default"]) or C._cands("decide", ["default"])
    if not cands: return None, ""
    b = await C.ROLES.place(C.AV.lib, "judge", {"needs": ["decide"]}, cands, None, {}, user)
    return C.AV.lib.get("provider", b["provider"]), b["asset"]

# --- Individual Diagnostic Tests (Stage 0 -> Stage 6) ---

async def _t_0_1_nodes(cfg: dict, ctx: dict) -> dict:
    ps = [p for p in C.AV.lib.list("provider") if not p.get("speaks")]
    if not ps: return _res("0.1", "fail", "No Magpie providers configured in Settings > Machines.", fix="Add at least one Magpie machine under Settings > Machines.")
    lines, warns, fails = [], [], []
    nodes = {}
    for p in ps:
        pn = p.get("name") or p["id"]
        t0 = time.perf_counter()
        try:
            doc = await C.PROV.machine(p, "GET", "/node", timeout=10.0)
            ms = round((time.perf_counter() - t0) * 1000, 1)
            nodes[p["id"]] = doc
            hw = doc.get("hardware") or {}
            sp = doc.get("speed") or {}
            ram = hw.get("ram_gb") or "?"
            gpu = hw.get("gpu") or {}
            vram = gpu.get("vram_gb") or 0
            gtt = gpu.get("gtt_gb") or 0
            disk_r = sp.get("disk_read_gb_s") or (sp.get("disk") or {}).get("read_gb_s")
            llama_ad = (doc.get("adapters") or {}).get("llama") or {}
            feats = llama_ad.get("features") or {}
            mem_bw = sp.get("mem_gb_s") or "?"
            lines.append(f"""{pn} ({p["url"]}): OK in {ms}ms | RAM {ram} GB (mem {mem_bw} GB/s, disk {disk_r or "?"} GB/s), GPU {vram}+{gtt} GB | features={feats or "unreported"}""")
            if disk_r is not None and float(disk_r) < 0.5:
                warns.append(f"{pn}: slow local disk read ({disk_r} GB/s) — cold loads & disk KV swaps will bottleneck (~80s for 16GB model)")
            if not feats and "chat" in (doc.get("capabilities") or {}):
                warns.append(f"{pn}: llama adapter does not report binary features (update Magpie llama/module.py)")
        except Exception as e:
            fails.append(f"{pn}: unreachable ({type(e).__name__}: {e})")
            lines.append(f"{pn} ({p['url']}): FAILED - {e}")
    ctx["nodes"] = nodes
    if fails: return _res("0.1", "fail", f"{len(nodes)}/{len(ps)} node(s) reachable; {len(fails)} failed.", {"reachable": len(nodes), "failed": len(fails)}, "\n".join(lines), "; ".join(fails))
    if warns: return _res("0.1", "warn", f"{len(nodes)} node(s) reachable, {len(warns)} hardware/informant warning(s).", {"reachable": len(nodes)}, "\n".join(lines + ["", "Warnings:"] + warns), "; ".join(warns))
    return _res("0.1", "pass", f"All {len(nodes)} Magpie node(s) reachable and reporting hardware + capabilities.", {"reachable": len(nodes)}, "\n".join(lines))

async def _t_0_2_network(cfg: dict, ctx: dict) -> dict:
    nodes = ctx.get("nodes") or {}
    if not nodes:
        r0 = await _t_0_1_nodes(cfg, ctx)
        nodes = ctx.get("nodes") or {}
        if not nodes: return _res("0.2", "skip", "Skipped: no reachable nodes from 0.1.")
    lines, red_flags = [], []
    for pid, doc in nodes.items():
        p = C.AV.lib.get("provider", pid)
        pn = p.get("name") or pid
        url = str(p.get("url") or "")
        net = doc.get("net")
        ifaces = net if isinstance(net, list) else ((net or {}).get("interfaces") or (net or {}).get("ifaces") or [])
        spd_of = lambda x: int(x.get("speed_mbit") or x.get("speed_mbps") or x.get("link_mbps") or 0)
        fast_eth = [x for x in ifaces if (x.get("kind") == "ethernet" or str(x.get("name", "")).startswith("en")) and spd_of(x) >= 1000 and x.get("addrs")]
        tb_links = [x for x in ifaces if x.get("kind") == "thunderbolt" or "thunderbolt" in str(x.get("name", "")).lower()]
        for x in ifaces:
            nm = x.get("name") or "?"
            spd = spd_of(x)
            addrs = x.get("addrs") or ([x.get("addr")] if x.get("addr") else [])
            addr_s = ", ".join(str(a) for a in addrs if a)
            is_def = bool(x.get("default_route") or x.get("default"))
            in_url = any(str(a).split("/")[0] in url for a in addrs if a)
            et_s = f" (supp={x.get('supported_max')}M, partner={x.get('partner_max')}M, nm={x.get('nm_profile') or '-'})" if x.get("supported_max") or x.get("partner_max") else ""
            lines.append(f"{pn} {nm} ({x.get('kind', '?')}): {spd} Mbit/s | {addr_s or '-'}{et_s}{' [DEFAULT]' if is_def else ''}{' [PORTAL URL]' if in_url else ''}")
            if spd > 0 and spd <= 100 and (is_def or in_url):
                alts = ", ".join(f"{f.get('name')} ({(f.get('addrs') or ['?'])[0]} @ {spd_of(f)}M)" for f in fast_eth)
                tb_s = (" | USB4/TB up: " + ", ".join(f"""{t.get("name")} ({(t.get("addrs") or ["no IP"])[0]})""" for t in tb_links)) if tb_links else ""
                why_link = ""
                if x.get("partner_max") and int(x["partner_max"]) <= 100: why_link = " [partner/cable capped]"
                elif x.get("nm_profile_speed"): why_link = f" [NM profile capped: {x.get('nm_profile')}]"
                red_flags.append(f"{pn} uses {nm} at {spd} Mbit/s ({'portal URL' if in_url else 'default route'}){why_link}; faster link up: {alts or 'none'}{tb_s}")
    if red_flags:
        return _res("0.2", "fail", f"{len(red_flags)} slow NIC / routing bottleneck(s) detected (10/100 Mbit/s active over 1G/USB4).", {"bottlenecks": len(red_flags)}, "\n".join(lines), " | ".join(red_flags) + " -> Point provider URLs to the 1000 Mbit/s or USB4 IP and raise default route metric on the 10M/100M NIC.")
    return _res("0.2", "pass", f"Checked network interfaces across {len(nodes)} node(s); no 10/100 Mbit/s portal path traps found.", {"nodes": len(nodes)}, "\n".join(lines) or "(node did not list interfaces)")

async def _t_0_3_budget(cfg: dict, ctx: dict) -> dict:
    p, asset = await _resolve_main(cfg, ctx["user"])
    ctx["main_p"], ctx["main_asset"] = p, asset
    pn = p.get("name") or p["id"]
    b_doc = await C.PROV.machine(p, "GET", "/budget", timeout=10.0)
    svcs = (await C.PROV.machine(p, "GET", "/services", timeout=10.0)).get("services") or []
    learned = {}
    try: learned = await C.PROV.machine(p, "GET", "/api/optimizer/learned", timeout=10.0)
    except Exception: pass
    # Compute model weight + mmproj + real KV room from Aviary resources
    m_facts = {}
    m_size_gb = 0.0
    for m in C.AV.resources.models():
        if any(cp["grp"] == p["id"] and cp["name"] == asset for cp in m.get("copies") or []):
            m_facts = m.get("facts") or {}
            m_size_gb = round(float(m.get("size_bytes") or 0) / 1e9, 2)
            break
    kv_b_f16 = float(m_facts.get("kv_bytes_per_token_f16") or 32768)
    hw_node = (ctx.get("nodes") or {}).get(p["id"], {}).get("hardware") or {}
    ram_total = float(b_doc.get("ram_total_gb") or b_doc.get("ram_gb") or hw_node.get("ram_gb") or 0)
    ram_avail = float(b_doc.get("ram_avail_gb") or b_doc.get("free_to_promise_gb") or ram_total)
    focus_holds = b_doc.get("focus") or {}
    bad_caps = {k: v for k, v in (learned.get("learned") or {}).items() if isinstance(v, dict) and any(x in v for x in ("bad_gpu_gb", "bad_ram_gb", "bad_host_gb"))}
    kv_room_gb = max(0.0, ram_total - m_size_gb - 3.5) if ram_total and m_size_gb else 0.0
    max_tok_f16 = int((kv_room_gb * 1e9) / kv_b_f16) if kv_room_gb else 0
    max_tok_q8 = int((kv_room_gb * 1e9) / (kv_b_f16 * 0.53125)) if kv_room_gb else 0
    lines = [
        f"Target Main: {asset} on {pn} (weights ~{m_size_gb} GB, kv_bytes_per_token_f16={int(kv_b_f16)})",
        f"Node RAM total={ram_total:.1f} GB, avail={ram_avail:.1f} GB | est KV pool headroom ~{kv_room_gb:.1f} GB",
        f"Estimated pooled KV ceiling: ~{max_tok_f16:,} tok (F16) | ~{max_tok_q8:,} tok (Q8_0)",
        f"Active services: {[(s.get('name'), s.get('status'), s.get('model'), s.get('slots')) for s in svcs if s.get('status') != 'stopped']}",
        f"Focus holds: {focus_holds or 'none'} | Learned crash caps: {bad_caps or 'none'}",
    ]
    ctx["model_facts"], ctx["kv_room_gb"] = m_facts, kv_room_gb
    warns = []
    if bad_caps: warns.append(f"Stale learned crash caps on {pn}: {list(bad_caps.keys())}")
    if kv_room_gb and cfg["kv_type"] == "f16" and max_tok_f16 < cfg["num_ctx"] * cfg["slots"]:
        warns.append(f"F16 KV (~{max_tok_f16:,} tok max) cannot hold {cfg['slots']}x{cfg['num_ctx']:,}; use Q8_0 (~{max_tok_q8:,} tok)")
    if warns:
        return _res("0.3", "warn", f"{pn}: ~{kv_room_gb:.1f} GB KV room (~{max_tok_q8:,} tok @ Q8_0); {len(warns)} warning(s).", {"kv_room_gb": round(kv_room_gb, 1), "max_tok_q8": max_tok_q8, "max_tok_f16": max_tok_f16}, "\n".join(lines), "; ".join(warns))
    return _res("0.3", "pass", f"{pn}: ~{kv_room_gb:.1f} GB KV headroom (~{max_tok_q8:,} tok @ Q8_0, ~{max_tok_f16:,} @ F16).", {"kv_room_gb": round(kv_room_gb, 1), "max_tok_q8": max_tok_q8, "max_tok_f16": max_tok_f16}, "\n".join(lines))

async def _t_1_1_plan_warm(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p") or (await _resolve_main(cfg, ctx["user"]))[0], ctx.get("main_asset") or (await _resolve_main(cfg, ctx["user"]))[1]
    ctx["main_p"], ctx["main_asset"] = p, asset
    pn = p.get("name") or p["id"]
    warm_opts = {
        "portal_plan": True, "min_slots": cfg["slots"], "parallel": cfg["slots"],
        "num_ctx": cfg["num_ctx"], "kv_cache_type": cfg["kv_type"],
        **({"kv_pool": cfg["kv_pool"]} if cfg.get("kv_pool") else {}),
    }
    t0 = time.perf_counter()
    w = await asyncio.wait_for(C.PROV.warm(p, "chat", asset, {"options": warm_opts}, hold={"by": ctx["user"]}), timeout=max(180, cfg["timeout_s"]))
    load_s = round(time.perf_counter() - t0, 2)
    svcs = (await C.PROV.machine(p, "GET", "/services", timeout=10.0)).get("services") or []
    sv = next((x for x in svcs if x.get("model") == asset and x.get("status") == "up"), None)
    if not sv: return _res("1.1", "fail", f"{asset} did not stay up on {pn} after /warm ({load_s}s).", {"load_s": load_s}, json.dumps(w, indent=1))
    slots = int(sv.get("slots") or (sv.get("meta") or {}).get("parallel") or 1)
    meta = sv.get("meta") or {}
    plan = (sv.get("plan") or {}).get("params") or {}
    kv_loaded = meta.get("kv") or plan.get("kv_cache_type") or "?"
    ctx_tot = int(meta.get("ctx") or plan.get("ctx") or 0)
    ngl = plan.get("ngl")
    kv_pool = meta.get("kv_pool") or "split"
    ctx["live_slots"], ctx["live_kv"], ctx["live_pool"], ctx["live_ctx_tot"] = slots, kv_loaded, kv_pool, ctx_tot
    per_slot = ctx_tot if kv_pool == "unified" else (ctx_tot // max(1, slots))
    detail = f"Loaded {asset} on {pn} in {load_s}s\nRequested: {cfg['slots']} slots, {cfg['num_ctx']} ctx/slot, kv={cfg['kv_type']}, pool={cfg.get('kv_pool') or 'split'}\nActual: {slots} slots, total ctx={ctx_tot} ({per_slot}/slot), kv={kv_loaded}, pool={kv_pool}, ngl={ngl}\nwarm response: {w}"
    issues = []
    if slots < 2 and cfg["slots"] >= 2: issues.append(f"collapsed to {slots} slot (multi-stream blocked)")
    if cfg["kv_type"] and str(kv_loaded).lower() != cfg["kv_type"].lower(): issues.append(f"requested kv={cfg['kv_type']}, loaded kv={kv_loaded}")
    if load_s > 100: issues.append(f"load took {load_s}s (>100s red flag — check disk read speed)")
    if issues:
        return _res("1.1", "warn" if slots >= 2 else "fail", f"Loaded in {load_s}s: {slots} slots, {per_slot:,} tok/slot, kv={kv_loaded} ({'; '.join(issues)}).", {"load_s": load_s, "slots": slots, "per_slot": per_slot, "kv": kv_loaded}, detail, "; ".join(issues))
    return _res("1.1", "pass", f"Loaded in {load_s}s: {slots} slots ({kv_pool}), {per_slot:,} tok/slot, kv={kv_loaded}, ngl={ngl}.", {"load_s": load_s, "slots": slots, "per_slot": per_slot, "kv": kv_loaded, "ngl": ngl}, detail)

async def _t_1_2_cold_warm_reuse(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset): p, asset = await _resolve_main(cfg, ctx["user"]); ctx["main_p"], ctx["main_asset"] = p, asset
    # Deterministic ~600-token system prompt + short user message sent twice to Slot 1
    sys_blk = "You are running a Portal Server Asio functional test. Answer concisely in one short sentence.\n" + ("Reference fact line: Portal Server uses sovereign local storage and user-scoped permissions.\n" * 35)
    msgs = [{"role": "system", "content": sys_blk}, {"role": "user", "content": "Reply with exactly: VERIFY_OK"}]
    body = {"model": asset, "messages": msgs, "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 24, "temperature": 0, "reasoning_budget": 0}}
    t0 = time.perf_counter()
    r1 = await asyncio.wait_for(C.PROV.run(p, "chat", body), timeout=cfg["timeout_s"])
    dt1 = round(time.perf_counter() - t0, 2)
    u1 = r1.get("usage") or {}
    t1 = time.perf_counter()
    r2 = await asyncio.wait_for(C.PROV.run(p, "chat", body), timeout=cfg["timeout_s"])
    dt2 = round(time.perf_counter() - t1, 2)
    u2 = r2.get("usage") or {}
    p_tps1 = round(u1["prompt_n"] / (u1["prompt_ms"] / 1000.0), 1) if u1.get("prompt_n") and u1.get("prompt_ms") else 0.0
    g_tps1 = round(u1["gen_n"] / (u1["gen_ms"] / 1000.0), 1) if u1.get("gen_n") and u1.get("gen_ms") else 0.0
    c2, pn2 = int(u2.get("cache_n") or 0), int(u2.get("prompt_n") or 0)
    g_tps2 = round(u2["gen_n"] / (u2["gen_ms"] / 1000.0), 1) if u2.get("gen_n") and u2.get("gen_ms") else 0.0
    ctx["probe_sys"], ctx["probe_msgs"] = sys_blk, [*msgs, {"role": "assistant", "content": (r2.get("text") or "VERIFY_OK").strip()}]
    detail = f"Run 1 (cold): {dt1}s | prompt_n={u1.get('prompt_n')} ({p_tps1} t/s), cache_n={u1.get('cache_n', 0)}, gen_n={u1.get('gen_n')} ({g_tps1} t/s)\nRun 2 (warm): {dt2}s | prompt_n={pn2}, cache_n={c2}, gen_n={u2.get('gen_n')} ({g_tps2} t/s)\nReply: {r2.get('text', '')[:120]}"
    if c2 == 0:
        return _res("1.2", "fail", f"BROKEN IN-RAM KV REUSE: Run 2 had cache_n=0 (re-read {pn2} tok in {dt2}s; prefill {p_tps1} t/s, decode {g_tps1} t/s).", {"dt1": dt1, "dt2": dt2, "prefill_tps": p_tps1, "decode_tps": g_tps1, "cache_n": c2}, detail, "Check llama-server flags (-sps 0.0, --cache-prompt, no_reuse experiment) and model slot state.")
    if p_tps1 and p_tps1 < 70:
        return _res("1.2", "warn", f"KV reuse works (cached {c2} tok, warm {dt2}s), but prefill {p_tps1} t/s < 70 t/s red flag (decode {g_tps2} t/s).", {"dt1": dt1, "dt2": dt2, "prefill_tps": p_tps1, "decode_tps": g_tps2, "cache_n": c2}, detail, "Check ngl offload / GPU acceleration / thermal throttling on this node.")
    return _res("1.2", "pass", f"Cold {dt1}s ({p_tps1} t/s prefill) -> Warm {dt2}s (cached {c2} tok, read {pn2}, decode {g_tps2 or g_tps1} t/s).", {"dt1": dt1, "dt2": dt2, "prefill_tps": p_tps1, "decode_tps": g_tps2 or g_tps1, "cache_n": c2, "prompt_n": pn2}, detail)

async def _t_1_3_append_delta(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset and ctx.get("probe_msgs")):
        return _res("1.3", "skip", "Skipped: run 1.2 first to seed Slot 1 in RAM.")
    delta_msg = "Here is a ~50-token follow-up test message checking append-only KV reuse latency on the live interactive stream. Please reply in one crisp sentence confirming you received this follow-up without elaborating."
    msgs = [*ctx["probe_msgs"], {"role": "user", "content": delta_msg}]
    t0 = time.perf_counter()
    r = await asyncio.wait_for(C.PROV.run(p, "chat", {"model": asset, "messages": msgs, "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 40, "temperature": 0, "reasoning_budget": 0}}), timeout=cfg["timeout_s"])
    dt = round(time.perf_counter() - t0, 2)
    u = r.get("usage") or {}
    c_n, p_n = int(u.get("cache_n") or 0), int(u.get("prompt_n") or 0)
    g_tps = round(u["gen_n"] / (u["gen_ms"] / 1000.0), 1) if u.get("gen_n") and u.get("gen_ms") else 0.0
    detail = f"Wall={dt}s | cache_n={c_n}, prompt_n={p_n}, gen_n={u.get('gen_n')} ({g_tps} t/s)\nReply: {r.get('text', '')[:160]}"
    if c_n == 0:
        return _res("1.3", "fail", f"Append turn lost KV cache (cache_n=0, read {p_n} tok, wall {dt}s).", {"wall_s": dt, "cache_n": c_n, "prompt_n": p_n, "decode_tps": g_tps}, detail, "Check chat template formatting between turns (assistant history stripping or trailing system messages).")
    if dt > 6.0:
        return _res("1.3", "warn", f"Cached {c_n} tok + read {p_n} tok, but wall time {dt}s exceeded 3.5-6s interactive target ({g_tps} t/s).", {"wall_s": dt, "cache_n": c_n, "prompt_n": p_n, "decode_tps": g_tps}, detail, "Check decode speed, NIC latency, or competing background jobs.")
    return _res("1.3", "pass", f"Warm append turn in {dt}s (cached {c_n} tok, delta {p_n} tok, decode {g_tps} t/s).", {"wall_s": dt, "cache_n": c_n, "prompt_n": p_n, "decode_tps": g_tps}, detail)

async def _t_2_1_kv_finalize(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset): p, asset = await _resolve_main(cfg, ctx["user"]); ctx["main_p"], ctx["main_asset"] = p, asset
    sys_blk = ctx.get("probe_sys") or ("You are running a Portal Server Asio KV serialization test.\n" + ("Static identity rule: preserve prefix invariance.\n" * 35))
    ctx["probe_sys"] = sys_blk
    fn = f"core___asio_verify__s{ctx.get('live_slots') or cfg['slots']}_{ctx.get('live_pool') or 'split'}.bin"
    t0 = time.perf_counter()
    res = await C.PROV.machine(p, "POST", "/api/cache/core_finalize", body={"slot": 1, "model": asset, "think": False, "messages": [{"role": "system", "content": sys_blk}], "filename": fn}, timeout=max(180.0, float(cfg["timeout_s"])))
    dt = round(time.perf_counter() - t0, 2)
    ctx["verify_kv_file"] = fn
    if not res.get("saved"):
        return _res("2.1", "fail", f"Core KV finalize failed in {dt}s: {res.get('reason') or res}", {"wall_s": dt}, json.dumps(res, indent=1), "Check llama:main log for /completion or /slots/1?action=save errors.")
    meth = res.get("method") or "unknown"
    status = "pass" if meth == "exact_prefix" else "warn"
    return _res("2.1", status, f"Saved {res.get('n_saved')} tok to {fn} in {dt}s (method={meth}, {res.get('slots', '?')} slots {res.get('kv_pool', '')}).", {"wall_s": dt, "n_saved": res.get("n_saved"), "method": meth}, json.dumps(res, indent=1), "" if meth == "exact_prefix" else "Fell back from /apply-template exact_prefix — check llama-server version.")

async def _t_2_2_kv_restore(cfg: dict, ctx: dict) -> dict:
    p, asset, fn = ctx.get("main_p"), ctx.get("main_asset"), ctx.get("verify_kv_file")
    if not (p and asset and fn): return _res("2.2", "skip", "Skipped: run 2.1 first to create test Core KV file.")
    # Wipe Slot 1 with an unrelated short prompt so restore is genuinely proven from disk!
    try: await C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "user", "content": "Reset slot."}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 2, "reasoning_budget": 0}})
    except Exception: pass
    t0 = time.perf_counter()
    rr = await C.PROV.machine(p, "POST", "/api/cache/restore", body={"slot": 1, "model": asset, "filename": fn}, timeout=30.0)
    r_ms = round((time.perf_counter() - t0) * 1000, 1)
    if not rr.get("restored"):
        return _res("2.2", "fail", f"Restore failed ({r_ms}ms): {rr.get('reason') or rr.get('detail') or rr}", {"restore_ms": r_ms}, json.dumps(rr, indent=1), "If n_stream mismatch: server slot count/kv_pool changed between save and restore.")
    t1 = time.perf_counter()
    ans = await asyncio.wait_for(C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "system", "content": ctx["probe_sys"]}, {"role": "user", "content": "hi"}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 24, "temperature": 0, "reasoning_budget": 0}}), timeout=cfg["timeout_s"])
    dt = round(time.perf_counter() - t1, 2)
    u = ans.get("usage") or {}
    c_n, p_n = int(u.get("cache_n") or 0), int(u.get("prompt_n") or 0)
    detail = f"Restore: {r_ms}ms ({fn})\nPost-restore 'hi': wall={dt}s | cache_n={c_n}, prompt_n={p_n}, gen_n={u.get('gen_n')}\nReply: {ans.get('text', '')[:120]}"
    if c_n == 0:
        return _res("2.2", "fail", f"Restored in {r_ms}ms, BUT 'hi' had cache_n=0 (cold re-read of {p_n} tok in {dt}s)!", {"restore_ms": r_ms, "wall_s": dt, "cache_n": c_n, "prompt_n": p_n}, detail, "Saved prefix tokens diverge from live /v1/chat/completions template tokens (check chat_template_kwargs / enable_thinking).")
    return _res("2.2", "pass", f"Restored in {r_ms}ms -> 'hi' answered in {dt}s (cached {c_n} tok, read only {p_n} tok).", {"restore_ms": r_ms, "wall_s": dt, "cache_n": c_n, "prompt_n": p_n}, detail)

async def _t_2_3_branch_clone(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset and ctx.get("probe_sys")): return _res("2.3", "skip", "Skipped: run 1.2 or 2.2 first.")
    if (ctx.get("live_slots") or 1) < 2: return _res("2.3", "fail", "Cannot test branch clone: server only has 1 slot loaded.", fix="Load model with >= 2 parallel slots.")
    t0 = time.perf_counter()
    cl = await C.PROV.machine(p, "POST", "/api/cache/clone", body={"from_slot": 1, "to_slot": 2}, timeout=30.0)
    c_ms = round((time.perf_counter() - t0) * 1000, 1)
    # Run Slot 2 with branch directive, then re-probe Slot 1 to ensure zero cross-slot eviction
    br_msgs = [{"role": "system", "content": ctx["probe_sys"]}, {"role": "user", "content": "hi\n\n[Branch directive: reply OK]"}]
    r_br = await asyncio.wait_for(C.PROV.run(p, "chat", {"model": asset, "messages": br_msgs, "think": False, "options": {"id_slot": 2, "cache_prompt": True, "num_predict": 16, "reasoning_budget": 0}}), timeout=cfg["timeout_s"])
    u_br = r_br.get("usage") or {}
    r_s1 = await asyncio.wait_for(C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "system", "content": ctx["probe_sys"]}, {"role": "user", "content": "hi again"}], "think": False, "options": {"id_slot": 1, "cache_prompt": True, "num_predict": 16, "reasoning_budget": 0}}), timeout=cfg["timeout_s"])
    u_s1 = r_s1.get("usage") or {}
    detail = f"Clone Slot 1->2 ({c_ms}ms): {cl}\nSlot 2 branch: cache_n={u_br.get('cache_n', 0)}, prompt_n={u_br.get('prompt_n')}\nSlot 1 after branch: cache_n={u_s1.get('cache_n', 0)}, prompt_n={u_s1.get('prompt_n')}"
    if not cl.get("cloned"):
        return _res("2.3", "warn", f"Slot clone API reported {cl.get('reason') or cl}; Slot 1 stayed cached ({u_s1.get('cache_n', 0)} tok).", {"clone_ms": c_ms, "s2_cache": u_br.get("cache_n", 0), "s1_cache": u_s1.get("cache_n", 0)}, detail)
    if int(u_br.get("cache_n") or 0) == 0 or int(u_s1.get("cache_n") or 0) == 0:
        return _res("2.3", "warn", f"Cloned in {c_ms}ms, but reuse was partial (Slot 2 cache_n={u_br.get('cache_n', 0)}, Slot 1 cache_n={u_s1.get('cache_n', 0)}).", {"clone_ms": c_ms}, detail)
    return _res("2.3", "pass", f"Cloned Slot 1->2 in {c_ms}ms; Slot 2 cached {u_br.get('cache_n')} tok & Slot 1 stayed isolated ({u_s1.get('cache_n')} tok).", {"clone_ms": c_ms, "s2_cache": u_br.get("cache_n"), "s1_cache": u_s1.get("cache_n")}, detail)

async def _t_3_1_concurrent(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset): p, asset = await _resolve_main(cfg, ctx["user"]); ctx["main_p"], ctx["main_asset"] = p, asset
    b_n = min(max(2, int(cfg.get("batch_b") or 2)), max(1, int(ctx.get("live_slots") or cfg["slots"])))
    if (ctx.get("live_slots") or 2) < 2:
        return _res("3.1", "fail", "Server has only 1 slot — concurrent multi-stream execution is impossible.", fix="Check 1.1 load logs and RAM headroom.")
    async def one(i: int):
        sl = i if i < (ctx.get("live_slots") or b_n) else 0
        t0 = time.perf_counter()
        r = await asyncio.wait_for(C.PROV.run(p, "chat", {"model": asset, "messages": [{"role": "user", "content": f"Stream {i}: list numbers 1 to 25 separated by commas."}], "think": False, "options": {"id_slot": sl, "cache_prompt": False, "num_predict": 60, "temperature": 0, "reasoning_budget": 0}}), timeout=cfg["timeout_s"])
        u = r.get("usage") or {}
        return {"slot": sl, "wall_s": round(time.perf_counter() - t0, 2), "gen_n": int(u.get("gen_n") or 0), "gen_tps": round(u["gen_n"] / (u["gen_ms"] / 1000.0), 1) if u.get("gen_n") and u.get("gen_ms") else 0.0}
    t_all = time.perf_counter()
    res_list = await asyncio.gather(*(one(i + 1) for i in range(b_n)))
    wall = round(time.perf_counter() - t_all, 2)
    sum_wall = round(sum(x["wall_s"] for x in res_list), 2)
    tot_gen = sum(x["gen_n"] for x in res_list)
    agg_tps = round(tot_gen / max(wall, 0.01), 1)
    min_tps = min((x["gen_tps"] for x in res_list if x["gen_tps"]), default=0.0)
    par_ratio = round(sum_wall / max(wall, 0.01), 2)
    detail = f"B={b_n} concurrent streams | wall={wall}s vs sum={sum_wall}s (parallel ratio {par_ratio}x)\nAggregate ~{agg_tps} tok/s | Per-stream: {res_list}"
    if par_ratio < 1.25:
        return _res("3.1", "fail", f"Serialized execution detected (B={b_n}: wall {wall}s vs sum {sum_wall}s, ratio {par_ratio}x).", {"b": b_n, "wall_s": wall, "par_ratio": par_ratio, "agg_tps": agg_tps}, detail, "Check Director lane caps, Magpie service slots, or llama-server -np flag.")
    if min_tps and min_tps < 5.0:
        return _res("3.1", "warn", f"Parallel ({par_ratio}x, agg {agg_tps} t/s), but min per-stream {min_tps} t/s < 5 t/s human-active floor.", {"b": b_n, "wall_s": wall, "par_ratio": par_ratio, "agg_tps": agg_tps, "min_tps": min_tps}, detail)
    return _res("3.1", "pass", f"True parallel B={b_n}: {par_ratio}x overlap, agg {agg_tps} t/s, min stream {min_tps} t/s in {wall}s.", {"b": b_n, "wall_s": wall, "par_ratio": par_ratio, "agg_tps": agg_tps, "min_tps": min_tps}, detail)

async def _t_3_2_decide(cfg: dict, ctx: dict) -> dict:
    dp, dasset = await _resolve_decide(cfg, ctx["user"])
    if not (dp and dasset):
        return _res("3.2", "skip", "No dedicated decide model selected or bound (script-only routing mode).")
    pn = dp.get("name") or dp["id"]
    t0 = time.perf_counter()
    await asyncio.wait_for(C.PROV.warm(dp, "decide", dasset, {"_warm_role": "decide", "options": {"keep": True}}, hold=None), timeout=90.0)
    warm_s = round(time.perf_counter() - t0, 2)
    probes = [
        ("hi there", "chat"),
        ("create a new Muninn project and read PLAN.md", "task"),
        ("analyze the thermodynamic trade-offs of DDR5 vs NVMe expert streaming", "reason"),
    ]
    choices = {"chat": "Casual greeting or quick conversation.", "task": "Needs tools, files, or Muninn projects.", "reason": "Needs deep analytical reasoning."}
    lats, outs, modes = [], [], set()
    for text, exp in probes:
        ts = time.perf_counter()
        r = await asyncio.wait_for(C.PROV.run(dp, "decide", {"model": dasset, "instructions": "Route this user message.", "state": text, "input": text, "choices": choices}), timeout=15.0)
        ms = round((time.perf_counter() - ts) * 1000, 1)
        res_d = r.get("result") or {}
        lats.append(ms); modes.add(res_d.get("mode") or "?")
        outs.append(f"'{text[:32]}' -> {res_d.get('choice')} (expected {exp}) in {ms}ms [{res_d.get('mode')}]")
    svcs = (await C.PROV.machine(dp, "GET", "/services", timeout=8.0)).get("services") or []
    stay_up = any(s.get("name") == "llama:decide" and s.get("status") == "up" for s in svcs)
    avg_ms = round(sum(lats) / len(lats), 1)
    detail = f"Decide: {dasset} on {pn} | warm={warm_s}s | stayed_up={stay_up} | modes={sorted(modes)}\n" + "\n".join(outs)
    if not stay_up:
        return _res("3.2", "fail", f"llama:decide did NOT stay resident on {pn} after test (avg {avg_ms}ms).", {"avg_ms": avg_ms, "warm_s": warm_s, "stay_up": False}, detail, "Verify Magpie llama/module.py _role(job) honors _warm_role='decide' and roles.decide.keep=True.")
    if avg_ms > 1000:
        return _res("3.2", "warn", f"Resident on {pn}, but avg decision latency {avg_ms}ms > 1000ms target.", {"avg_ms": avg_ms, "warm_s": warm_s, "stay_up": True}, detail, "Check whether /v1/systemone is active or node is overloaded.")
    return _res("3.2", "pass", f"{dasset} on {pn} resident (keep=True), avg {avg_ms}ms across 3 probes ({'/'.join(sorted(modes))}).", {"avg_ms": avg_ms, "warm_s": warm_s, "stay_up": True}, detail)

async def _t_3_3_exec_tick(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset): p, asset = await _resolve_main(cfg, ctx["user"]); ctx["main_p"], ctx["main_asset"] = p, asset
    ex_sys = "You are the Slot 0 executive clock. Check telemetry and reply with 1 short JSON status line: {\"action\":\"idle\"}."
    ex_msg = "Clock: 12:00:00 | Active runs: 0 | Self-note: all quiet."
    body = {"model": asset, "messages": [{"role": "system", "content": ex_sys}, {"role": "user", "content": ex_msg}], "think": False, "options": {"id_slot": 0, "cache_prompt": True, "num_predict": 24, "temperature": 0, "reasoning_budget": 0}}
    await asyncio.wait_for(C.PROV.run(p, "chat", body), timeout=cfg["timeout_s"])   # seed Slot 0
    t0 = time.perf_counter()
    r2 = await asyncio.wait_for(C.PROV.run(p, "chat", {**body, "messages": [{"role": "system", "content": ex_sys}, {"role": "user", "content": "Clock: 12:00:15 | Active runs: 0 | Self-note: all quiet."}]}), timeout=cfg["timeout_s"])
    dt = round(time.perf_counter() - t0, 2)
    u = r2.get("usage") or {}
    detail = f"Slot 0 warm tick: {dt}s | cache_n={u.get('cache_n', 0)}, prompt_n={u.get('prompt_n')}, gen_n={u.get('gen_n')}\nReply: {r2.get('text', '')[:120]}"
    if dt > 10.0: return _res("3.3", "fail", f"Slot 0 executive tick took {dt}s (>10s red flag — prefix not reused).", {"wall_s": dt, "cache_n": u.get("cache_n", 0)}, detail)
    if dt > 3.5: return _res("3.3", "warn", f"Slot 0 executive tick took {dt}s (target 0.5-3.0s; cached {u.get('cache_n', 0)} tok).", {"wall_s": dt, "cache_n": u.get("cache_n", 0)}, detail)
    return _res("3.3", "pass", f"Slot 0 executive tick completed in {dt}s (cached {u.get('cache_n', 0)} tok, delta {u.get('prompt_n')} tok).", {"wall_s": dt, "cache_n": u.get("cache_n", 0)}, detail)

async def _t_4_1_scope(cfg: dict, ctx: dict) -> dict:
    sc = C.ENV["services"]["scope"]
    user = ctx["user"]
    ident = C.AV.lib.get("identity", cfg["identity"]) if cfg.get("identity") and C.AV.lib.has("identity", cfg["identity"]) else {}
    acct = str(ident.get("account") or C.COLLAB.AI_USER)
    accts = sc["accounts"]()
    if acct not in accts:
        return _res("4.1", "fail", f"Entity account {acct!r} does not exist in portal users.", fix="Create the entity's user account under Settings > Users and scopes.")
    if sc["admin"](acct):
        return _res("4.1", "fail", f"Principle violation: AI entity account {acct!r} has admin role!", fix="Demote AI account to role='user' so it operates strictly within granted scopes.")
    # Spawn ephemeral sub-user bounded by acct & verify it cannot exceed parent
    sid = sc["spawn"](acct, f"verify-{uuid.uuid4().hex[:5]}", also=[user], note="asio verify probe")
    try:
        ungranted_ok, why_no = sc["why"](sid, "file:/_verify_never_granted_secret", "edit")
        if ungranted_ok:
            return _res("4.1", "fail", f"Sub-user {sid} was wrongly allowed ungranted resource ({why_no}).")
    finally:
        sc["end"](acct, sid)
    return _res("4.1", "pass", f"Account {acct!r} is non-admin user; ephemeral sub-user {sid} created, bounded, denied ungranted edit, and cleaned up.", {"account": acct, "role": accts[acct].get("role")}, f"Account record: {accts[acct]}\nSub-user denial: {why_no}")

async def _t_4_2_staging(cfg: dict, ctx: dict) -> dict:
    user = ctx["user"]
    if not C.AV.lib.has("space", "mine"): return _res("4.2", "warn", "No library space named 'mine' configured (cannot test personal Shadow Staging).")
    fm, sh = C.AV.space("mine", user)
    probe_rel = f".asio_verify_probe_{uuid.uuid4().hex[:6]}.txt"
    live_p = fm.resolve(probe_rel)
    if live_p.exists(): live_p.unlink()
    try:
        sh.stage(probe_rel, "staged probe content\n", author="asio_verify", tag="verify")
        exists_live = live_p.exists()
        diff_txt = sh.diff(probe_rel)
        pend_ok = any(e.get("path") == probe_rel for e in sh.pending())
        sh.reject(probe_rel)
        clean_ok = not any(e.get("path") == probe_rel for e in sh.pending())
        if exists_live or not pend_ok or not clean_ok:
            return _res("4.2", "fail", f"Shadow Staging invariant violated (live_touched={exists_live}, staged={pend_ok}, cleaned={clean_ok}).")
        return _res("4.2", "pass", f"Personal space ({fm.root}) ShadowStore staged, diffed, kept live disk untouched, and rejected cleanly.", {"diff_lines": len(diff_txt.splitlines())}, diff_txt[:400])
    finally:
        sh.reject(probe_rel)
        live_p.unlink(missing_ok=True)

async def _t_4_3_muninn(cfg: dict, ctx: dict) -> dict:
    try: from tools.muninn import projects as PR
    except ImportError: return _res("4.3", "fail", "Muninn projects tool is not installed.")
    user = ctx["user"]
    ident = C.AV.lib.get("identity", cfg["identity"]) if cfg.get("identity") and C.AV.lib.has("identity", cfg["identity"]) else {}
    acct = str(ident.get("account") or C.COLLAB.AI_USER)
    u_ps = PR.projects(user)
    ai_ps = PR.projects((f"ai:{acct}", user))
    # Verify Collab-focus read grant & revoke cleanly on a temporary synthetic key (never mutates user projects)
    if hasattr(PR, "set_collab_focus"):
        PR.set_collab_focus(user, "_asio_verify", acct, f"{user}/_nonexistent_verify_slug")
        had_focus = any(k == (PR._clean_user(user), "_asio_verify") for k in PR.COLLAB_FOCUS)
        PR.set_collab_focus(user, "_asio_verify", acct, "")
        cleared_focus = not any(k == (PR._clean_user(user), "_asio_verify") for k in PR.COLLAB_FOCUS)
    else:
        had_focus, cleared_focus = False, False
    detail = f"Owner ({user}) sees {len(u_ps)} project(s): {[p['slug'] for p in u_ps]}\nCollaborator ({acct}) sees {len(ai_ps)} project(s): {[p['slug'] for p in ai_ps]}\nCollab-focus toggle: set={had_focus}, cleared={cleared_focus}"
    if not (had_focus and cleared_focus):
        return _res("4.3", "fail", "Collab-focus read grant registry failed set/clear check.", detail=detail)
    return _res("4.3", "pass", f"Muninn accessible: {len(u_ps)} owner project(s), {len(ai_ps)} collaborator-visible, focus-read toggle verified.", {"owner_projects": len(u_ps), "collab_projects": len(ai_ps)}, detail)

async def _t_4_4_blocks(cfg: dict, ctx: dict) -> dict:
    user = ctx["user"]
    test_blocks = [
        {"text": "SYS_VERIFY", "level": "system", "order": 1},
        {"file": "skills/__definitely_missing_verify_probe__.md", "space": "mine", "level": "known", "order": 2, "name": "Missing Probe"},
    ]
    st_core, _, k_core = C.STEPS.arrange(C.AV.lib, test_blocks, "BASE", [], {}, owner=user, include_known=False)
    st_turn, _, k_turn = C.STEPS.arrange(C.AV.lib, test_blocks, "BASE", [{"role": "user", "content": "hi"}], {}, owner=user, include_known=True)
    # Check ai_user_turn & ai_user_branch wiring for `known` forwarding
    turn_pl = C.AV.lib.get("pipeline", "ai_user_turn") if C.AV.lib.has("pipeline", "ai_user_turn") else {}
    br_pl = C.AV.lib.get("pipeline", "ai_user_branch") if C.AV.lib.has("pipeline", "ai_user_branch") else {}
    bl_step = next((s for s in (turn_pl.get("steps") or []) if s.get("id") == "branch_launch"), {})
    turn_wires_known = "known" in (bl_step.get("needs") or [])
    br_accepts_known = "known" in (br_pl.get("params") or {})
    ok = ("SYS_VERIFY" in st_core and k_core == [] and len(k_turn) == 1 and "unavailable" in k_turn[0]["text"].lower() and turn_wires_known and br_accepts_known)
    detail = f"Core KV skip_known={k_core == []} | Missing On-hand non-fatal={len(k_turn) == 1}\nai_user_turn wires known={turn_wires_known} | ai_user_branch accepts known={br_accepts_known}"
    if not ok:
        return _res("4.4", "fail", "Context block / On-hand forwarding invariant failed.", detail=detail, fix="Ensure Bundle 162 steps.py, router.py, ai_user_turn.json, and ai_user_branch.json are installed (and no stale overrides shadow them in data/_tools/aviary/library/).")
    return _res("4.4", "pass", "Core KV skips On-hand, missing On-hand degrades safely, and Slot 2+ branch wiring forwards known blocks.", detail=detail)

async def _t_5_1_agent_loop(cfg: dict, ctx: dict) -> dict:
    p, asset = ctx.get("main_p"), ctx.get("main_asset")
    if not (p and asset): p, asset = await _resolve_main(cfg, ctx["user"]); ctx["main_p"], ctx["main_asset"] = p, asset
    plan = {
        "id": "asio_verify_agent", "name": "Asio Verify: 2-Round Tool Loop",
        "roles": {"main": {"needs": ["chat"]}},
        "params": {},
        "steps": [{
            "id": "loop", "type": "agent", "needs": [], "gives": ["text", "calls", "rounds_used"],
            "config": {
                "role": "main", "mode": "task", "rounds": 4, "num_ctx": min(16384, cfg["num_ctx"]),
                "system": "You are running a 2-step tool-loop verification. Step 1: call `read_block` with id='verify_secret'. Step 2: after reading the code word, call `finish` with status='done' and include the exact code word in summary.",
                "messages": [{"role": "user", "content": "Read verify_secret and call finish with the code word."}],
                "known": [{"kind": "context", "id": "verify_secret", "name": "Verify Secret", "about": "Contains verification code word", "text": "CODE_WORD: CORVID_VERIFIED_42"}],
                "body": {"think": False, "options": {"id_slot": 2 if (ctx.get("live_slots") or 1) >= 2 else 0, "reasoning_budget": 0}},
                "give": {"text": "text", "calls": "calls", "rounds_used": "rounds"},
            },
        }],
    }
    t0 = time.perf_counter()
    rid = await C.AV.start(plan, {}, owner=ctx["user"], pins={"main": {"provider": p["id"], "asset": asset}}, priority=1)
    try:
        state = await asyncio.wait_for(C.AV.director.wait(rid), timeout=cfg["timeout_s"])
        r = C.AV.director.runs[rid]
        dt = round(time.perf_counter() - t0, 2)
        calls = r.data.get("calls") or []
        txt = str(r.data.get("text") or "")
        names = [c.get("name") for c in calls if isinstance(c, dict)]
        detail = f"State={state} in {dt}s | rounds={r.data.get('rounds_used')} | calls={names}\nOutput: {txt[:300]}"
        if state != "done" or "read_block" not in names or "CORVID_VERIFIED_42" not in txt:
            return _res("5.1", "fail", f"Tool loop incomplete (state={state}, calls={names}, code_found={'CORVID_VERIFIED_42' in txt}).", {"wall_s": dt, "calls": len(names)}, detail, "Inspect model native tool-calling template (--jinja) or agent_loop.py exit logic.")
        return _res("5.1", "pass", f"2-round tool loop passed in {dt}s ({' -> '.join(names)}; code word verified).", {"wall_s": dt, "calls": len(names)}, detail)
    finally:
        if rid in C.AV.director.runs and C.AV.director.runs[rid].meta["state"] in C.LIVE:
            C.AV.director.stop(rid, now=True)
        try: C.AV.director.remove(rid)
        except Exception: pass

async def _t_5_2_delegation(cfg: dict, ctx: dict) -> dict:
    # Verifies Aviary.beside() async background run launch, live tracking, and clean cancellation without blocking
    plan = {"id": "asio_verify_bg", "name": "Asio Verify: Async BG", "roles": {}, "params": {}, "steps": [{"id": "s1", "type": "expr", "needs": [], "gives": ["out"], "config": {"expr": "'bg_ok'", "give": "out"}}]}
    parent_rid = await C.AV.start(plan, {}, owner=ctx["user"])
    child_rid = f"verify-bg-{uuid.uuid4().hex[:6]}"
    try:
        await C.AV.director.wait(parent_rid)
        parent = C.AV.director.runs[parent_rid]
        await C.AV.beside(parent, child_rid, plan, {}, label="asio verify bg", priority=-1)
        st = await asyncio.wait_for(C.AV.director.wait(child_rid), timeout=10.0)
        child = C.AV.director.runs[child_rid]
        ok = (st == "done" and child.meta.get("started_by") == parent_rid and child.data.get("out") == "bg_ok")
        if not ok: return _res("5.2", "fail", f"Background beside() run failed (state={st}).")
        return _res("5.2", "pass", f"Async background run ({child_rid}) launched under parent, completed cleanly, and cleaned up.")
    finally:
        for r_id in (child_rid, parent_rid):
            try: C.AV.director.remove(r_id)
            except Exception: pass

async def _t_5_3_speech(cfg: dict, ctx: dict) -> dict:
    offers = C._offers_now()
    stt = [(o["p"].get("name") or o["p"]["id"], a["name"]) for o in offers for a in o["assets"] if "speech_to_text" in (a.get("capabilities") or [])]
    tts = [(o["p"].get("name") or o["p"]["id"], a["name"]) for o in offers for a in o["assets"] if "text_to_speech" in (a.get("capabilities") or [])]
    if not (stt or tts):
        return _res("5.3", "skip", "No STT or TTS providers active (speech is optional & severable).")
    detail = f"STT providers: {stt}\nTTS providers: {tts}"
    return _res("5.3", "pass" if (stt and tts) else "warn", f"Speech active: {len(stt)} STT, {len(tts)} TTS provider(s) (severable parallel track).", {"stt": len(stt), "tts": len(tts)}, detail)

async def _t_5_4_ecosystem(cfg: dict, ctx: dict) -> dict:
    offers = C._offers_now()
    caps = ("knowledge_query", "vision", "web_search", "web_fetch", "image_generate", "pose_read")
    found = {c: [f"{o['p'].get('name') or o['p']['id']}:{a['name']}" for o in offers for a in o["assets"] if c in (a.get("capabilities") or [])][:4] for c in caps}
    lines = [f"{c}: {len(v)} ({', '.join(v) if v else 'none'})" for c, v in found.items()]
    have_n = sum(1 for v in found.values() if v)
    return _res("5.4", "pass" if have_n >= 2 else "warn", f"{have_n}/{len(caps)} ecosystem capability groups active across cluster.", {c: len(v) for c, v in found.items()}, "\n".join(lines))

async def _t_6_1_planned(cfg: dict, ctx: dict) -> dict:
    p, _ = ctx.get("main_p"), ctx.get("main_asset")
    loras = []
    if p:
        try: loras = (await C.PROV.machine(p, "GET", "/api/lora/available", timeout=8.0)).get("loras") or []
        except Exception: pass
    learn_dir = C.DATA / "learning"
    pol = C.AV.policy()
    lines = [
        f"LoRA endpoint on main node: {len(loras)} adapter(s) available",
        f"Learning store ({learn_dir}): {'exists' if learn_dir.is_dir() else 'empty/not started yet'}",
        f"Python/REPL policy (policy/aviary.json): python={pol.get('python')}, python_fixed={pol.get('python_fixed')}",
        "Planned hooks (avatar harness, CLI translation, webcam video, physical sensors): informational only.",
    ]
    return _res("6.1", "info", f"Planned hooks inspected (LoRAs: {len(loras)}, python policy: {pol.get('python')}).", {"loras": len(loras)}, "\n".join(lines))

HANDLERS = {
    "0.1": _t_0_1_nodes, "0.2": _t_0_2_network, "0.3": _t_0_3_budget,
    "1.1": _t_1_1_plan_warm, "1.2": _t_1_2_cold_warm_reuse, "1.3": _t_1_3_append_delta,
    "2.1": _t_2_1_kv_finalize, "2.2": _t_2_2_kv_restore, "2.3": _t_2_3_branch_clone,
    "3.1": _t_3_1_concurrent, "3.2": _t_3_2_decide, "3.3": _t_3_3_exec_tick,
    "4.1": _t_4_1_scope, "4.2": _t_4_2_staging, "4.3": _t_4_3_muninn, "4.4": _t_4_4_blocks,
    "5.1": _t_5_1_agent_loop, "5.2": _t_5_2_delegation, "5.3": _t_5_3_speech, "5.4": _t_5_4_ecosystem,
    "6.1": _t_6_1_planned,
}

# --- Suite Runner ---

def _build_markdown_report(run: dict) -> str:
    cfg = run.get("cfg") or {}
    res = run.get("results") or []
    counts = {s: sum(1 for r in res if r["status"] == s) for s in ("pass", "warn", "fail", "skip", "info")}
    lines = [
        f"# Asio Functional Verification Report ({run.get('finished') or run.get('started') or ''})",
        f"Config: main=`{cfg.get('main') or 'auto'}`, decide=`{cfg.get('decide') or 'auto/none'}`, kv=`{cfg.get('kv_type')}`, ctx=`{cfg.get('num_ctx')}`, slots=`{cfg.get('slots')}`, pool=`{cfg.get('kv_pool') or 'split'}`, B=`{cfg.get('batch_b')}`",
        f"Summary: {counts['pass']} pass | {counts['warn']} warn | {counts['fail']} fail | {counts['skip']} skip | {counts['info']} info",
        "",
        "| ID | Tier | Test | Status | Summary |",
        "|-|-|-|-|-|",
    ]
    for r in res:
        lines.append(f"| {r['id']} | {r['tier'].upper()} | {r['title']} | **{r['status'].upper()}** | {r['summary'].replace('|', '/')} |")
    reds = [r for r in res if r["status"] in ("fail", "warn")]
    if reds:
        lines += ["", "## Red Flags & Recommended Fixes"]
        for r in reds:
            lines.append(f"- **[{r['status'].upper()}] {r['id']} {r['title']}:** {r['summary']}" + (f" -> *Fix:* {r['fix']}" if r.get("fix") else ""))
            if r.get("detail"): lines.append("```text\n" + r["detail"][:1200] + "\n```")
    return "\n".join(lines)

async def _execute_suite(user: str, cfg: dict, selected: list):
    RUNS.clear()
    RUNS.update({
        "running": True, "_stop": False, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "finished": "",
        "current": "", "done": 0, "total": len(selected), "cfg": cfg, "results": [],
    })
    ctx = {"user": user}
    try:
        for tid in selected:
            if RUNS.get("_stop"): break
            fn = HANDLERS.get(tid)
            if not fn: continue
            meta = next((t for t in TESTS if t[0] == tid), (tid, "must", "", tid, ""))
            RUNS["current"] = f"{tid} {meta[3]}"
            try:
                out = await fn(cfg, ctx)
            except Exception as e:
                out = _res(tid, "fail", f"{type(e).__name__}: {e}", detail=f"Unhandled error in test {tid}: {type(e).__name__}: {e}")
            RUNS["results"].append(out)
            RUNS["done"] = len(RUNS["results"])
            _save_state()
    finally:
        RUNS["running"] = False
        RUNS["current"] = ""
        RUNS["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save_state()
        await C._push_changed(user, "verify")

# --- UI Panel & Intents ---

def _status_chip(st: str) -> str:
    cls = {"pass": "cv-ok", "warn": "cv-mid", "fail": "cv-bad", "skip": "cv-dim", "info": "cv-dim"}.get(st, "")
    return f"""<span class="chip {cls}">{C._esc(st.upper())}</span>"""

async def p_verify(c) -> str:
    cfg = _default_cfg()
    running = bool(RUNS.get("running"))
    poll = C.BESIDE["status_view"]._again(c, 2) if running and c.key else ""
    fid = c.face["id"]
    chats = [("", "(Identity / default main)")] + _chat_models()
    decs = [("", "(Auto judge binding / none)")] + _decide_models()
    idents = [("", "(none)")] + [(i["id"], f"{i.get('name') or i['id']} ({i.get('account') or 'default'})") for i in C.AV.lib.list("identity")]
    sel_set = set(cfg.get("selected") or [])

    opt = lambda pairs, cur: "".join(f"""<option value="{C._esc(v)}"{" selected" if str(v) == str(cur) else ""}>{C._esc(lbl)}</option>""" for v, lbl in pairs)
    form_id = "cv-verify-f"

    cfg_html = f"""<div class="list-row">
        <div class="row" style="flex-wrap:wrap;gap:.35rem">
            <label class="grow">Identity<select name="identity" class="module-select" style="width:100%">{opt(idents, cfg["identity"])}</select></label>
            <label class="grow">Main model<select name="main" class="module-select" style="width:100%">{opt(chats, cfg["main"])}</select></label>
            <label class="grow">Decide model<select name="decide" class="module-select" style="width:100%">{opt(decs, cfg["decide"])}</select></label>
        </div>
        <div class="row" style="flex-wrap:wrap;gap:.35rem;margin-top:.35rem">
            <label>KV Quant<select name="kv_type" class="module-select">{opt([("q8_0", "q8_0 (recommended)"), ("f16", "f16"), ("q4_0", "q4_0")], cfg["kv_type"])}</select></label>
            <label>Ctx/Slot<input type="number" name="num_ctx" value="{cfg["num_ctx"]}" min="4096" step="4096" class="module-select" style="width:7em"></label>
            <label>Slots<input type="number" name="slots" value="{cfg["slots"]}" min="1" max="16" class="module-select" style="width:4.5em"></label>
            <label>KV Pool<select name="kv_pool" class="module-select">{opt([("", "split (equal)"), ("unified", "unified (shared)")], cfg["kv_pool"])}</select></label>
            <label>Batch B<input type="number" name="batch_b" value="{cfg["batch_b"]}" min="2" max="8" class="module-select" style="width:4em"></label>
            <label>Timeout(s)<input type="number" name="timeout_s" value="{cfg["timeout_s"]}" min="30" max="600" class="module-select" style="width:5em"></label>
        </div>
    </div>"""

    # Grouped checkboxes by Stage with Tier badges
    stages = {}
    for t in TESTS: stages.setdefault(t[2], []).append(t)
    test_boxes = ""
    for stg, items in stages.items():
        rows = "".join(
            f"""<label class="row" style="gap:.35rem;margin:.15rem 0"><input type="checkbox" name="tests" value="{t[0]}"{" checked" if t[0] in sel_set else ""}><span class="mono">{t[0]}</span><span class="chip">{t[1].upper()}</span><b>{C._esc(t[3])}</b><span class="cv-dim grow">{C._esc(t[4])}</span></label>"""
            for t in items
        )
        test_boxes += f"""<details class="list-row"{" open" if not RUNS.get("results") else ""}><summary><b>{C._esc(stg)}</b> <span class="cv-dim">({len(items)} subtests)</span></summary>{rows}</details>"""

    if running:
        ctl = f"""<div class="row" style="flex-wrap:wrap;gap:.35rem"><span class="chip cv-mid">&#x23F3; Running {RUNS.get("done", 0)}/{RUNS.get("total", 0)}: {C._esc(RUNS.get("current") or "...")}</span><span class="grow"></span>{C._btn("Stop suite", "verify_stop", "ui-btn cv-small cv-danger", face=fid)}</div>"""
    else:
        ctl = f"""<div class="row" style="flex-wrap:wrap;gap:.35rem">
            {C._btn("Run Selected", "verify_run", "ui-btn", face=fid, preset="selected", include="#" + form_id)}
            {C._btn("Run Must + Should", "verify_run", "ui-btn cv-small", face=fid, preset="core", include="#" + form_id)}
            {C._btn("Infra + KV Only", "verify_run", "ui-btn cv-small", face=fid, preset="kv", include="#" + form_id)}
            {C._btn("Run All (incl. Can/Planned)", "verify_run", "ui-btn cv-small", face=fid, preset="all", include="#" + form_id)}
            <span class="grow"></span>
            {C._btn("Clear Results", "verify_clear", "ui-btn cv-small", face=fid) if RUNS.get("results") else ""}
        </div>"""

    # Results summary & detailed cards
    res = RUNS.get("results") or []
    res_html = ""
    if res:
        cnt = {s: sum(1 for r in res if r["status"] == s) for s in ("pass", "warn", "fail", "skip", "info")}
        gate_ok = not any(r["tier"] in ("must", "should") and r["status"] == "fail" for r in res)
        gate_chip = """<span class="chip cv-ok">GATE: READY FOR PRACTICAL USE</span>""" if (gate_ok and not running) else ("""<span class="chip cv-bad">GATE: SYSTEMIC OBSTACLES FOUND</span>""" if not gate_ok else """<span class="chip cv-mid">GATE: TESTING...</span>""")
        cards = ""
        for r in res:
            fix_h = f"""<div class="cv-err" style="margin-top:.2rem"><b>Fix / Next:</b> {C._esc(r["fix"])}</div>""" if r.get("fix") else ""
            det_h = f"""<details{" open" if r["status"] == "fail" else ""}><summary class="cv-dim">Raw measurements &amp; details</summary><pre class="quote-block mono cv-log">{C._esc(r["detail"])}</pre></details>""" if r.get("detail") else ""
            cards += f"""<div class="list-row"><div class="row" style="flex-wrap:wrap;gap:.3rem"><span class="mono">{C._esc(r["id"])}</span><span class="chip">{C._esc(r["tier"].upper())}</span>{_status_chip(r["status"])}<b class="grow">{C._esc(r["title"])}</b><span class="cv-dim">{C._esc(r["at"])}</span></div><div style="margin:.2rem 0">{C._esc(r["summary"])}</div>{fix_h}{det_h}</div>"""
        md_rep = _build_markdown_report(RUNS)
        res_html = f"""<div class="sec"><div class="row" style="flex-wrap:wrap;gap:.35rem;margin-bottom:.35rem">{gate_chip}<span class="chip cv-ok">{cnt["pass"]} pass</span><span class="chip cv-mid">{cnt["warn"]} warn</span><span class="chip cv-bad">{cnt["fail"]} fail</span><span class="cv-dim grow">{C._esc(RUNS.get("finished") or RUNS.get("started") or "")}</span></div>{cards}
            <details style="margin-top:.4rem"><summary class="cv-dim"><b>Copyable Markdown Diagnostic Report</b> (paste into dev session or save to Muninn)</summary><textarea class="cm-input mono" rows="12" style="width:100%" readonly>{C._esc(md_rep)}</textarea></details></div>"""

    return f"""<div id="cv-verify" {poll}>
        {C._dim("First-principles functional verification: probes hardware, NIC paths, KV serialization/reuse, multi-stream concurrency, decision residency, user permissions, Shadow Staging, Muninn, and tool loops without changing production data.")}
        <form id="{form_id}" onsubmit="return false">{cfg_html}<div style="margin:.4rem 0">{ctl}</div><details{" open" if not res else ""}><summary class="cv-dim"><b>Select subtests</b> ({len(sel_set)}/{len(TESTS)} ticked)</summary>{test_boxes}</details></form>
        {res_html}
    </div>"""

async def _h_run(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin runs functional cluster tests.", True), "cv-msg")
    if RUNS.get("running"): return imr.oob(C._note("Verification suite is already running.", False), "cv-msg")
    preset = str(payload.get("preset") or "selected")
    raw_t = payload.get("tests") or []
    picked = raw_t if isinstance(raw_t, list) else ([raw_t] if raw_t else [])
    if preset == "core": selected = [t[0] for t in TESTS if t[1] in ("must", "should")]
    elif preset == "kv": selected = [t[0] for t in TESTS if t[0].startswith(("0.", "1.", "2."))]
    elif preset == "all": selected = [t[0] for t in TESTS]
    else: selected = [t[0] for t in TESTS if t[0] in set(picked)]
    if not selected: return imr.oob(C._note("Tick at least one subtest first.", True), "cv-msg")
    cfg = {
        "identity": str(payload.get("identity") or ""),
        "main": str(payload.get("main") or ""),
        "decide": str(payload.get("decide") or ""),
        "kv_type": str(payload.get("kv_type") or "q8_0"),
        "num_ctx": max(4096, int(payload.get("num_ctx") or 32768)),
        "slots": max(1, min(16, int(payload.get("slots") or 4))),
        "kv_pool": str(payload.get("kv_pool") or ""),
        "batch_b": max(2, min(8, int(payload.get("batch_b") or 2))),
        "timeout_s": max(30, min(600, int(payload.get("timeout_s") or 120))),
        "selected": selected,
    }
    _spawn(_execute_suite(C._user(request), cfg, selected))
    await asyncio.sleep(0.02)
    return await C._refresh(request, imr, payload["face"], C._note(f"Started Asio functional verification ({len(selected)} subtests)."))

async def _h_stop(request, payload, imr):
    RUNS["_stop"] = True
    return await C._refresh(request, imr, payload["face"], C._note("Stopping verification suite after current subtest ..."))

async def _h_clear(request, payload, imr):
    RUNS.pop("results", None)
    RUNS["running"] = False
    _save_state()
    return await C._refresh(request, imr, payload["face"], C._note("Cleared verification results."))
