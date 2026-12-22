"""figures.py - Corvid's panels over what runs measured, beside corvid.py: a chart of one figure against another (chart), what was used, by machine and asset (usage), and the pool itself: what every machine holds and what starting it would take there (fits - calculated on the Portal side via Aviary/fit.py from 1 GET /node snapshot)."""
import re, json, time, asyncio

C = None
WHEN = "t"
SINCE = {"day": 86400, "week": 7 * 86400, "month": 30 * 86400, "all": 0}

def _owner(request) -> str: return "" if C._admin(request) else C._user(request)
def _opts(pairs: list, cur: str) -> str: return "".join(f"""<option value="{C._esc(v)}"{" selected" if str(v) == str(cur) else ""}>{C._esc(label)}</option>""" for v, label in pairs)

async def p_chart(c) -> str:
    M, s, t = C.AV.measure, c.spec, c.tab
    ch = {k: t.get("ch_" + k, s.get(k, d)) for k, d in (("plan", ""), ("x", WHEN), ("y", "seconds"), ("by", "asset"), ("split", ""), ("logx", ""), ("logy", ""), ("lines", "1"))}
    names = M.names(ch["plan"])
    if ch["y"] not in names and names: ch["y"] = names[0]
    fid = f"cv-chart-f-{c.face['id']}"
    sel = lambda k, pairs, title: f"""<label class="row cv-dim" title="{C._esc(title)}">{k}<select name="ch_{k}" class="module-select">{_opts(pairs, ch[k])}</select></label>"""
    tick = lambda k, label: f"""<label class="row cv-dim"><input type="hidden" name="ch_{k}" value=""><input type="checkbox" name="ch_{k}" value="1"{" checked" if ch[k] else ""}>{label}</label>"""
    form = f"""<form id="{fid}" class="row" style="flex-wrap:wrap" onsubmit="return false">{sel("plan", [("", "(every plan)")] + M.plans(), "whose runs")}{sel("x", [(WHEN, "(when it ended)")] + [(n, n) for n in names], "across")}{sel("y", [(n, n) for n in names], "up")}{sel("by", [(k, k) for k in M.BY], "a line per")}{sel("split", [("", "(nothing)")] + [(n, n) for n in names], "and a line per value of this figure too")}{tick("logx", "log x")}{tick("logy", "log y")}{tick("lines", "lines")}{C._btn("Show", "open_tab", id=c.host, include="#" + fid)}{C._btn("Read the runs again", "measure_rebuild", "ui-btn cv-small", title="Fills the store again from every run folder there is; rows of removed runs stay", face=c.face["id"]) if C._admin(c.request) else ""}</form>"""
    if not names: return form + C._dim("No run has measured anything yet. Runs that do work through a role (a model, a knowledge group, a machine) leave their figures here as they end.")
    pts = M.points(ch["x"], ch["y"], by=ch["by"], plan=ch["plan"], owner=_owner(c.request), split=ch["split"])
    series = {}
    for p in pts: series.setdefault(" | ".join(x for x in (str(p["by"] or "-"), f"""{ch["split"]} {p["split"]:g}""" if ch["split"] and p["split"] is not None else "") if x), []).append((p["x"], p["y"], f"""{C._when(p["t"])} {p["run"]} {p["step"]}: {ch["x"]} {p["x"]:g}, {ch["y"]} {p["y"]:g}""" + (f""" on {p["provider"]}""" if p["provider"] else "")))
    svg = C.BI.Charts.xy([{"name": k, "points": v} for k, v in series.items()], "when it ended" if ch["x"] == WHEN else ch["x"], ch["y"], logx=bool(ch["logx"]) and ch["x"] != WHEN, logy=bool(ch["logy"]), lines=bool(ch["lines"]), zero=not ch["logy"], xfmt=(lambda v: time.strftime("%m-%d %H:%M", time.localtime(v))) if ch["x"] == WHEN else None)
    rows = "".join(f"""<tr><td><span style="color:{C.BI.Charts.hue(k)}">&#x25A0;</span> {C._esc(k)}</td><td>{len(v)}</td><td>{min(p[1] for p in v):.4g}</td><td>{sum(p[1] for p in v) / len(v):.4g}</td><td>{max(p[1] for p in v):.4g}</td></tr>""" for k, v in series.items())
    return f"""{form}{svg}<table class="cv-tbl"><tr><th>line</th><th>points</th><th>least {C._esc(ch["y"])}</th><th>mean</th><th>most</th></tr>{rows}</table>{C._dim(f"{len(pts)} points. Hover or press a point for the run and step it came from; the run list opens any of them.")}"""

async def p_usage(c) -> str:
    since = c.tab.get("us_since") or c.spec.get("since", "week")
    rows = C.AV.measure.usage(time.time() - SINCE[since] if SINCE[since] else 0, owner=_owner(c.request))
    pick = "".join(f"""<span class="chip cv-link{" cv-on" if k == since else ""}" {C._act("open_tab", id=c.host, us_since=k)}>{k}</span>""" for k in SINCE)
    if not rows: return f"""<div class="row">{pick}</div>{C._dim("Nothing used in this time.")}"""
    def figs(r): return ", ".join(f"""{n} {f["sum"]:.4g}""" for n, f in sorted(r["figures"].items()) if n.endswith("_n")) or "-"
    table = "".join(f"""<tr><td>{C._esc(r["provider"])}</td><td class="mono">{C._esc(r["asset"]) or "-"}</td><td>{C._esc(r["capability"])}</td><td>{r["n"]}</td><td>{r["seconds"] or 0:.1f}</td><td>{r["failed"] or ""}</td><td class="cv-dim">{C._esc(figs(r))}</td></tr>""" for r in rows)
    bars = C.BI.Charts.bars([(f"""{r["asset"] or r["capability"]} @ {r["provider"]}""", round(r["seconds"] or 0, 1), f"""{r["n"]} times, {r["seconds"] or 0:.1f} s""") for r in rows[:12]], unit=" s")
    return f"""<div class="row">{pick}</div>{bars}<table class="cv-tbl"><tr><th>machine</th><th>asset</th><th>capability</th><th>times</th><th>seconds</th><th>failed</th><th>counts (sum)</th></tr>{table}</table>"""

async def _h_measure_rebuild(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin reads the store again.", True), "cv-msg")
    n = C.AV.measure.rebuild()
    C._changed(imr, "chart", "usage")
    return imr.oob(C._note(f"Read {n} runs again from their folders."), "cv-msg")

# --- What is kept, and for how long ---

_KEEP = (("keep_runs_days", "Runs that are over", "Their folders: every step, text and picture of the run. A run that waits for someone stays."), ("keep_figures_days", "Measurements", "The rows behind the chart and usage above, and the log of the executive looks. What the planner learned about a model is not touched."))

async def p_keeping(c) -> str:
    pol, runs, n, did = C.AV.policy(), [r for r in C.AV.director.runs.values() if "~" not in r.id], C.AV.measure.counts(), C.AV.tidied
    now = {"keep_runs_days": f"""{len(runs)} now, the oldest from {C._when(min(float(r.meta["created"]) for r in runs))}""" if runs else "none now", "keep_figures_days": f"""{n["work"]} pieces of work now, since {C._when(n["since"])}"""}
    rows = "".join(f"""<label class="row" title="{C._esc(about)}">{label} <input type="number" name="{k}" value="{pol[k]:g}" min="0" step="any" class="module-select" style="width:4.5rem"> days <span class="cv-dim">{now[k]}</span></label>""" for k, label, about in _KEEP)
    if not C._admin(c.request): return rows + C._dim("Set by a portal admin.")
    last = f"""Last cleared {C._when(did["t"])}: {did["runs"]} runs, {did["work"]} measurements, {did["log"]} log lines.""" if did else "Nothing cleared since the portal started; it looks once an hour."
    return f"""<form id="cv-keep-f" onsubmit="return false">{rows}<div class="row">{C._btn("Save", "keeping_save", include="#cv-keep-f")}{C._btn("Clear now", "keeping_save", now="1", include="#cv-keep-f", confirm="Save these days and clear what is older now? It cannot be brought back.")}<span class="cv-dim">0: kept for ever. {last}</span></div></form>"""

async def _h_keeping_save(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin sets what is kept.", True), "cv-msg")
    days = {k: max(0.0, float(payload.get(k) or 0)) for k, _, _ in _KEEP}
    C.AV.lib.save("policy", {**{k: v for k, v in C.AV.policy().items() if k not in ("modified", "by", "id")}, "id": "aviary", **days}, by=C._user(request))
    did = await C.AV.tidy() if payload.get("now") else None
    C._changed(imr, "keeping", "chart", "usage", "runs")
    return imr.oob(C._note(f"""Cleared {did["runs"]} runs, {did["work"]} measurements, {did["log"]} log lines.""" if did else "Saved. What is older goes within the hour."), "cv-msg")

NOW_EVERY_S = 3

async def p_now(c) -> str:
    return f"""<div id="cv-now" hx-get="{C._P}/now?face={C._esc(c.face["id"])}" hx-trigger="load, every {NOW_EVERY_S}s" hx-swap="innerHTML">{C._dim("asking the machines ...")}</div>"""

def _speed_cell(j: dict) -> str:
    ph = j.get("phase") or ""
    if ph == "queued":
        why = j.get("why_queued") or ""
        return f"""<span class="cv-dim">{C._esc(why)}</span>""" if why else "-"
    t = j.get("timings") or {}
    r_tps = j.get("live_read_tps") or t.get("read_tps")
    w_tps = j.get("live_tps") or t.get("tps")
    if ph == "reading":
        est = j.get("prompt_est")
        rs = j.get("read_s") if j.get("read_s") is not None else j.get("age_s")
        return f"""reading ~{est} tok ({rs}s)""" if est else f"""reading ({rs}s)"""
    parts = []
    if r_tps: parts.append(f"R {r_tps} t/s")
    if w_tps: parts.append(f"W {w_tps} t/s")
    return " | ".join(parts) or "-"

def _recent_str(d: dict) -> str:
    t = d.get("timings") or {}
    bits = []
    if t.get("read_tps"):
        c_s = f""", {t["cache_n"]} cached""" if t.get("cache_n") else ""
        bits.append(f"""read {t["read_tps"]} t/s ({t.get("prompt_n", "?")} tok{c_s})""")
    elif t.get("cache_n"):
        bits.append(f"""{t["cache_n"]} cached""")
    if t.get("tps"):
        bits.append(f"""write {t["tps"]} t/s ({t.get("gen_n", "?")} tok)""")
    tail = f""" [{"; ".join(bits)}]""" if bits else ""
    return f"""{C._esc(str(d.get("model") or d.get("kind")))} {d.get("seconds")} s {C._esc(d.get("outcome") or "")}{C._esc(tail)}"""

def _server_slots(p: dict, s: dict, jobs: list, fid: str) -> tuple:
    """(html, the ids of the requests shown) of one loaded model: every slot it has, working or not, with what is on it. A request's id starts with the run that sent it, so a slot is named after the work, not after a number."""
    ST, meta, on = C.BESIDE["status_view"], s.get("slot_meta") or {}, {j["slot"]: j for j in jobs if j.get("service") == s["name"] and j.get("slot") is not None}
    n, ctx, live = int(s.get("slots") or s.get("parallel") or 1), int(s.get("ctx") or 0), any(m.get("sig") for m in meta.values())
    each = ctx if s.get("kv_pool") == "unified" else ctx // max(1, n)
    def one(i: int) -> str:
        j, sm = on.get(i), meta.get(str(i)) or {}
        r = ST.run_on(p["id"], s.get("model"), i, {**sm, **({"job": j["id"]} if j else {})})
        what = "Live conversation" if live and i == 1 else "Executive looks" if live and i == 0 else C._esc(str(r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id)[:80]) if r and j else C._esc(j["capability"]) if j else "free" + (f""", last: {C._esc(str(r.meta.get("label") or r.id)[:60])} ({C._esc(r.meta.get("state"))})""" if r else "")
        return ST.slot_row(f"S{i}", what, f"""{C._esc(j["phase"])} {j["age_s"]:.0f} s""" if j else ST.slot_state(sm)[0], "cv-mid" if j else ST.slot_state(sm)[1], " &middot; ".join(filter(None, [_speed_cell(j) if j else "", f"""{j["out_n"]} written""" if j and j.get("out_n") else "", ST._slot_line({k: v for k, v in sm.items() if not (j and (k.endswith("_tps") or k in ("job", "quiet_s")))}, each) if sm.get("n_tokens") else "", ST._miss_line(sm)])), ST.slot_acts(fid, p["id"], r, {**sm, **({"job": j["id"]} if j else {})}, bottom=False))
    why = " &middot; ".join(filter(None, [f"""{n} slot{"s" if n > 1 else ""}, {f"{ctx:,} tokens shared" if s.get("kv_pool") == "unified" else f"{each:,} tokens each"}""", f"""not more: {C._esc(s["parallel_why"])}""" if s.get("parallel_why") else "", f"""loaded {time.strftime("%H:%M", time.localtime(s["loaded_at"]))}""" if s.get("loaded_at") else "", f"""loaded again: {C._esc(s["loaded_for"])}""" if s.get("loaded_for") else ""]))
    return f"""<div class="cv-server"><div><b class="mono">{C._esc(s.get("model"))}</b> <span class="cv-dim">{why}</span></div>{"".join(one(i) for i in range(n))}</div>""", {j["id"] for j in on.values()}

def _held_str(s: dict) -> str:
    mem = float(s.get("mem_gb") or 0.0) or float(s.get("rss_gb") or 0.0)
    gpu = float(s.get("gpu_gb") or 0.0)
    g_s = f" ({gpu:.1f} GB GPU)" if gpu >= 0.2 else ""
    return f"""{C._esc(s["name"])} {mem:.1f} GB{g_s}"""

async def now_html(request, face_id: str) -> str:
    live = sorted((r for r in C.AV.director.runs.values() if r.meta.get("state") in ("running", "stopping") and (C._admin(request) or r.meta.get("owner") == C._user(request))), key=lambda r: r.meta.get("created", 0))
    rows = "".join(f"""<tr><td>{C._esc(r.plan.get("name") or r.id)}</td><td class="cv-dim">{C._esc(r.meta.get("owner", ""))}</td><td>{C._esc(", ".join(r.view()["busy"]) or "-")}</td><td>{round(time.time() - r.meta.get("created", time.time()))} s</td></tr>""" for r in live)
    out = f"""<b>Runs under way</b><table class="cv-tbl"><tr><th>run</th><th>for</th><th>steps working</th><th>for</th></tr>{rows or '<tr><td colspan="4" class="cv-dim">none</td></tr>'}</table>"""
    if not C._admin(request): return out
    async def one(p):
        try: return p, await C.PROV.machine(p, "GET", "/control/status", timeout=8.0), ""
        except C.PROV.ProviderError as e: return p, None, C.older(e, "say what it is doing")
    provs = C.AV.lib.list("provider")
    src, urls = {re.sub(r"[^A-Za-z0-9_-]", "_", q["id"])[:40]: q.get("name") or q["id"] for q in provs}, {_host(q.get("url")) for q in provs}
    got, total = await asyncio.gather(*(one(p) for p in provs if not p.get("speaks"))), {"n": 0, "tps": 0.0}
    for p, st, err in got:
        for j in (st or {}).get("requests") or []:
            if j.get("adapter") != "remote": total["n"], total["tps"] = total["n"] + 1, total["tps"] + float(j.get("live_tps") or (j.get("timings") or {}).get("tps") or 0)
    out += C._dim(f"""All machines together: {total["n"]} request(s) active/queued, writing ~{round(total["tps"])} t/s.""")
    for p, st, err in got:
        name = C._esc(p.get("name") or p["id"])
        if not st:
            out += f"""<div class="cv-machine"><b>{name}</b> {C._note(err, True)}</div>"""
            continue
        m = st.get("memory") or {}
        mine = [j for j in st.get("requests") or [] if j.get("adapter") != "remote"]
        held = ", ".join(_held_str(s) for s in st.get("services") or [] if s.get("pid"))
        recent = " | ".join(_recent_str(d) for d in list(st.get("recent") or [])[-4:])
        mem = f"""{m.get("ram_avail_gb", "?")} of {m.get("ram_total_gb", "?")} GB free""" + (f""" | GPU {m["gpu_used_gb"]} GB used""" if m.get("gpu_used_gb") else "") + (f""" | load {m["load1"]}""" if m.get("load1") is not None else "") + (f""" | {m["temp_c"]} C""" if m.get("temp_c") else "") if m else ""
        servers = [_server_slots(p, s, mine, face_id) for s in st.get("services") or [] if s.get("pid") and s.get("model") and (s.get("slots") or s.get("parallel"))]
        rest = [j for j in mine if not any(j["id"] in ids for _, ids in servers)]
        n_read = sum(1 for j in mine if j["phase"] == "reading")
        n_write = sum(1 for j in mine if j["phase"] in ("writing", "running", "loading"))
        n_wait = sum(1 for j in mine if j["phase"] == "queued")
        st_counts = ", ".join(x for x in (f"{n_read} reading" if n_read else "", f"{n_write} writing" if n_write else "", f"{n_wait} waiting") if x) or "0 working, 0 waiting"
        out += f"""<div class="cv-machine"><div class="row"><b class="grow">{name}</b><span class="cv-dim">{mem} | {st_counts}</span></div>{"".join(h for h, _ in servers)}{_streams(p["id"], rest) if rest else "" if servers else C._dim("nothing loaded")}{C._dim("holding memory: " + held) if held else ""}{C._dim("last finished: " + recent) if recent else ""}</div>"""
        out += _sources_now(name, {**st, "sources": {n: v for n, v in (st.get("sources") or {}).items() if n not in src and _host(v.get("url")) not in urls}})
    out += "".join(await asyncio.gather(*(_server_now(p) for p in provs if p.get("speaks"))))
    return out + C._dim(f"Every {NOW_EVERY_S} s. Reading = active prompt prefill (not waiting); Writing = streaming output tokens; Waiting = queued in scheduler (with exact reason shown).")

def _host(url) -> str: return re.sub(r"^\w+://", "", str(url or "")).rstrip("/").lower()

def _ctx(j: dict) -> tuple:
    x = j.get("ctx") or {}
    if not x.get("of"): return "-", "-"
    pct, reused = f""" ({round(100 * x["used"] / x["of"])}%)""" if x.get("used") else "", f""" - {x["cached"]} reused""" if x.get("cached") else ""
    return f"""{x.get("used", 0)} / {x["of"]}{pct}{reused}""", f"""{x.get("gb", 0)} GB"""

def _phase_chip(ph: str) -> str:
    cls = {"writing": "cv-ok", "reading": "cv-mid", "loading": "cv-mid", "running": "cv-ok", "queued": "cv-dim"}.get(ph, "")
    return f"""<span class="chip {cls}">{C._esc(ph)}</span>"""

def _stream(j: dict) -> str:
    used, gb = _ctx(j)
    return f"""<tr><td>{_phase_chip(j["phase"])}</td><td>{C._esc(j["capability"])}</td><td class="mono">{C._esc(str(j.get("model") or ""))}</td><td>{j["age_s"]} s</td><td>{j.get("out_n") or 0}</td><td>{_speed_cell(j)}</td><td>{C._esc(used)}</td><td>{gb}</td></tr>"""

def _streams(pid: str, jobs: list) -> str:
    by, rows = {}, ""
    for j in jobs: by.setdefault((j["capability"], str(j.get("model") or "")), []).append(j)
    for (cap, model), js in sorted(by.items()):
        work, wait = [j for j in js if j["phase"] != "queued"], [j for j in js if j["phase"] == "queued"]
        nr = sum(1 for j in work if j["phase"] == "reading")
        nw = len(work) - nr
        w_lbl = ", ".join(x for x in (f"{nr} reading" if nr else "", f"{nw} writing" if nw else "", f"{len(wait)} waiting" if wait else "") if x) or "idle"
        rows += f"""<tr class="cv-sum"><td><b>all</b></td><td>{C._esc(cap)}</td><td class="mono">{C._esc(model)}</td><td>{max((j["age_s"] for j in work), default=0)} s longest</td><td>{sum(int(j.get("out_n") or 0) for j in work)}</td><td>W {round(sum(float(j.get("live_tps") or 0) for j in work))} t/s</td><td>{w_lbl}</td><td>{round(sum(float((j.get("ctx") or {}).get("gb") or 0) for j in work), 2)} GB</td></tr>"""
        rows += "".join(_stream(j) for j in sorted(work, key=lambda j: -j["age_s"]))
        rows += f"""<tr><td colspan="8"><details id="cv-wait-{C._esc(pid)}-{C._esc(cap)}-{re.sub(r"[^A-Za-z0-9_-]", "_", model)}" open><summary class="cv-dim">{len(wait)} waiting - longest {max(j["age_s"] for j in wait)} s</summary><table class="cv-tbl">{"".join(_stream(j) for j in sorted(wait, key=lambda j: -j["age_s"]))}</table></details></td></tr>""" if wait else ""
    return f"""<table class="cv-tbl"><tr><th>state</th><th>doing</th><th>model</th><th>for</th><th>written</th><th>speed / queue reason</th><th>context: tokens held / its window</th><th>context memory</th></tr>{rows or '<tr><td colspan="8" class="cv-dim">nothing running</td></tr>'}</table>"""

def _loaded(name: str, note: str, loaded: list) -> str:
    def row(x):
        size, vram = int(x.get("size") or 0), int(x.get("vram") or 0)
        gpu = f"""{vram / 1e9:.1f} GB ({round(100 * vram / size)}%)""" if size and vram else "none (processor only)" if size else "-"
        return f"""<tr><td class="mono">{C._esc(x.get("name"))}</td><td>{C._esc(" ".join(str(v) for v in (x.get("params"), x.get("quant")) if v))}</td><td>{size / 1e9:.1f} GB</td><td>{gpu}</td><td>{C._esc(x.get("context") or "-")}</td><td class="cv-dim">{C._esc(str(x.get("until") or "")[11:16])}</td></tr>"""
    return f"""<div class="cv-machine"><div class="row"><b class="grow">{name}</b><span class="cv-dim">{note}</span></div><table class="cv-tbl"><tr><th>model</th><th>size, quant</th><th>memory</th><th>on the GPU</th><th>context</th><th>kept until</th></tr>{"".join(row(x) for x in loaded) or '<tr><td colspan="6" class="cv-dim">nothing loaded</td></tr>'}</table></div>"""

async def _server_now(p: dict) -> str:
    name = C._esc(p.get("name") or p["id"])
    try: got = (await C.PROV.ask(p, "state", timeout=8.0))["loaded"]
    except C.PROV.ProviderError as e:
        why = C._dim(f"""speaks {C._esc(p["speaks"])}: its translator says nothing of what it holds loaded (no state).""") if "has no state" in str(e) else C._note(str(e), True)
        return f"""<div class="cv-machine"><b>{name}</b> {why}</div>"""
    return _loaded(name, f"""speaks {C._esc(p["speaks"])}, reached by the portal: what it holds loaded""", got)

def _sources_now(machine: str, st: dict) -> str:
    return "".join(_loaded(f"""{C._esc(n)} <span class="cv-dim">via {machine}</span>""", f"""{C._esc(s.get("url") or "")}{" | Ollama " + C._esc(s["version"]) if s.get("version") else ""} | {s.get("working", 0)} request(s) sent there now{" | " + C._esc(s["error"]) if s.get("error") else ""}""", s.get("loaded") or []) for n, s in sorted((st.get("sources") or {}).items()))

def _starts(a: dict) -> bool: return a.get("kind", "model") == "model" and bool(a.get("capabilities")) and a.get("format") != "pool" and not str(a.get("name", "")).startswith("pool~")
def _size(n) -> str: return f"{n / 1e9:.1f} GB" if n and n > 5e7 else "-"

async def p_fits(c) -> str:
    out, pools = "", C.AV.lib.list("pool")
    for o in C._mine(c.request, await C._offers()):
        p, pname = o["p"], o["p"].get("name") or o["p"]["id"]
        if o["error"]:
            out += C._note(o["error"], True)
            continue
        if p.get("speaks") and (C.PROV.translator(p["speaks"]).get("assets") or {}).get("models") is False:
            out += f"""<div class="cv-machine"><b>{C._esc(pname)}</b> <span class="cv-dim">{len(o["assets"])} file(s) of its own - not models</span></div>"""
            continue
        own_assets = [a for a in o["assets"] if a.get("format") != "pool" and not str(a.get("name", "")).startswith("pool~")]
        rows = "".join(f"""<tr><td class="mono">{C._esc(a["name"])}{f' <span class="chip cv-mid" title="its program is installed and off">{C._esc(a["standby"])} off</span>' if a.get("standby") else ""}</td><td class="cv-dim">{C._esc(", ".join(a.get("capabilities") or [])[:90])}</td><td>{_size(a.get("size"))}</td><td class="cv-dim">{C._esc(", ".join(q.get("name") or q["id"] for q in pools if C.AV.access.holds(q, p["id"], a["name"])))}</td></tr>""" for a in own_assets)
        ask = "" if p.get("speaks") else C._btn("What fits here", "fits_ask", face=c.face["id"], pid=p["id"], title="Calculates on the portal how each model fits this machine from one live /node snapshot (VRAM/RAM split, Colibri NVMe streaming, active holders). Nothing is started.")
        out += f"""<details class="cv-machine"{" open" if len(own_assets) <= 12 else ""}><summary><b>{C._esc(pname)}</b> <span class="cv-dim">{len(own_assets)} offered</span></summary><div class="row"><span class="grow"></span>{ask}</div><div id="cv-fits-{C._esc(p["id"])}"></div><table class="cv-tbl"><tr><th>asset</th><th>does</th><th>size</th><th>in pools</th></tr>{rows}</table></details>"""
    return f"""{C._dim("Everything the machines offer that is open to you: the pool work is placed from. Fit is calculated on the portal from each machine's live /node facts and model headers.")}{out or C._dim("no provider yet")}"""

def _weighed(need: dict) -> str:
    rows, said = "".join(f"""<div class="{"" if c.get("chosen") else "cv-dim"}">{C._esc(c["label"])}</div>""" for c in need.get("choices") or []), " - " + C._esc(need["checked"]) if need.get("checked") else ""
    return f"""<details><summary>choices{said}</summary>{rows}</details>""" if rows or said else ""

async def _fits_html(face_id: str, p: dict, assets: list, admin: bool) -> str:
    """Calculates fit on the Portal side via Aviary/fit.py from 1 GET /node snapshot (zero per-model /plan RPC storm)."""
    got = await C.ROLES.fit.evaluate_node(p, [a for a in assets if _starts(a)], resources=C.AV.resources)
    chip = {"yes": ("cv-ok", "fits"), "wait": ("cv-mid", "fits when its work in progress ends"), "yes_if": ("cv-mid", "fits if held services released"), "no": ("cv-bad", "does not fit")}
    def row(a, pl, alone, err):
        if not pl: return f"""<tr><td class="mono">{C._esc(a["name"])}</td><td colspan="5">{C._note(err, True)}</td></tr>"""
        can = f"""<span class="chip {chip[alone["fits"]][0]}">{chip[alone["fits"]][1]}</span>{C._dim(C._esc(alone["needs"]["loads_as"])) if alone["needs"].get("loads_as") else ""}""" if alone else ""
        ways = "".join(C._btn(C._esc(w["label"]), "fits_apply", "ui-btn cv-small", face=face_id, pid=p["id"], set=json.dumps(w["set"]), confirm=f"""Change this machine's settings so it fits? {w.get("cost", "")}""") for w in pl.get("ways", []) if admin and w.get("fits") and not w.get("auto") and w.get("set"))
        need = pl["needs"]
        return f"""<tr><td class="mono">{C._esc(a["name"])}</td><td><span class="chip {chip[pl["fits"]][0]}">{"running" if pl.get("running") else chip[pl["fits"]][1]}</span></td><td title="{C._esc(json.dumps(need.get("parts") or {}))}">{pl.get("need_gb", need.get("ram_gb", 0)):.1f} GB <span class="cv-dim">{C._esc(need.get("source", ""))}</span></td><td class="cv-dim">{C._esc(pl.get("will", ""))}{C._dim(C._esc(need["loads_as"])) if need.get("loads_as") else ""}{_weighed(need)}</td><td class="cv-dim">{can}</td><td>{ways}</td></tr>"""
    have = next((pl["have"] for _, pl, _, _ in got if pl), None)
    mem = C._dim(f"""{have["free_gb"]} GB free of {have["ram_total_gb"]} ({have["reserve_gb"]} kept for the system; GPU ceiling {have.get("gpu_total_gb", "?")} GB); {have["free_if_idle_stopped_gb"]} if idle programs stop, {have["free_if_alone_gb"]} alone. Holding memory now: {C._esc(", ".join(f"{h['service']} {h['ram_gb']} GB{' (held)' if h.get('kept') else ''}" for h in have["holders"]) or "nothing")}.""") if have else ""
    return f"""{mem}<table class="cv-tbl"><tr><th>model</th><th>now</th><th>needs</th><th>what the portal would enact</th><th title="Calculated as if nothing else ran on the machine.">with nothing else running</th><th>ways</th></tr>{"".join(row(*g) for g in got) or "<tr><td>nothing here needs starting</td></tr>"}</table>"""

async def _h_fits_ask(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    assets = next(o["assets"] for o in C._mine(request, await C._offers()) if o["p"]["id"] == p["id"])
    return imr.oob(await _fits_html(payload["face"], p, assets, C._admin(request)), f"""cv-fits-{p["id"]}""")

async def _h_fits_apply(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes a machine's settings.", True), "cv-msg")
    p = C.AV.lib.get("provider", payload["pid"])
    try:
        for key, v in json.loads(payload["set"]).items(): await C.PROV.machine(p, "PATCH", "/settings", {"path": key, "value": v, "source": f"{C._user(request)} from the portal"}, timeout=30.0)
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), "cv-msg")
    return (await _h_fits_ask(request, payload, imr)).oob(C._note(f"""Changed on {p.get("name") or p["id"]}: {payload["set"]}"""), "cv-msg")

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_measure_rebuild": [_h_measure_rebuild], "corvid_keeping_save": [_h_keeping_save], "corvid_fits_ask": [_h_fits_ask], "corvid_fits_apply": [_h_fits_apply]})

