"""resources_view.py - Asio's view of the resources (Aviary's resources.py): every machine's parts and the path to it, every distinct model with where its copies are, and each figure as stated beside measured. Tests run from here (the characterizer) and fill the measured side.
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""
import json, asyncio
from pathlib import PurePosixPath
from urllib.parse import urlsplit, unquote

C = None
_TASKS = set()   # strong references to all background copy/pull/test tasks so Python GC never cancels them mid-run
PULLS = _TASKS
TESTS = {}   # provider id -> {"running": bool, "notes": [...], "result": {...}}

def _spawn(coro):
    t = asyncio.create_task(coro)
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)
    return t

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_res_sync": [_h_sync], "corvid_res_test": [_h_test], "corvid_res_test_all": [_h_test_all], "corvid_res_copy": [_h_copy], "corvid_res_bring": [_h_bring], "corvid_res_info": [_h_info], "corvid_res_caps": [_h_caps], "corvid_res_projfind": [_h_projfind], "corvid_res_projget": [_h_projget], "corvid_res_rename": [_h_rename], "corvid_res_label": [_h_label], "corvid_res_remove": [_h_remove], "corvid_res_pull": [_h_pull], "corvid_res_dl": [_h_dl], "corvid_res_dl_rm": [_h_dl_rm], "corvid_res_naming": [_h_naming], "corvid_res_forget": [_h_forget], "corvid_res_unstore": [_h_unstore], "corvid_res_tests_clear": [_h_tests_clear]})

# --- Figures as text ---

def _disks(places: list) -> str:
    disks = {}
    for p in places: disks.setdefault(p["attrs"].get("dev") or (p["attrs"].get("free_gb"), p["attrs"].get("total_gb")), []).append(p)
    one = lambda ps: f"""<div title="{C._esc(chr(10).join(f'{p["name"]}: {p["attrs"].get("path", "")}' for p in ps))}"><b>{_num(ps[0]["attrs"].get("free_gb"))}</b> free of {_num(ps[0]["attrs"].get("total_gb"))} GB ({_num(round((ps[0]["attrs"].get("total_gb") or 0) - (ps[0]["attrs"].get("free_gb") or 0), 1))} used) <span class="cv-dim">{C._esc(", ".join(p["name"] for p in ps))}</span></div>"""
    return "".join(one(ps) for ps in disks.values()) or '<span class="cv-dim">not read yet</span>'

def _num(v, unit: str = "") -> str: return "-" if v is None else f"""{v:,.1f}{" " + unit if unit else ""}""" if isinstance(v, float) else f"""{v:,}{" " + unit if unit else ""}"""

def _busy(figs: dict, key: str, unit: str) -> str:
    b = figs.get(key + "_busy") or {}
    mark = f""" <span class="chip cv-mid" title="{C._esc(b.get("source") or "")}">&#x26A0; {_num(b["stated"], unit)} while busy</span>""" if b.get("stated") is not None else ""
    return _fig(figs.get(key), unit) + mark

def _reached(machine: str, parts: list) -> str:
    return "".join(f"""<tr><td class="cv-dim">&#x21B3; {C._esc(p["name"])}</td><td colspan="8" class="cv-dim">a server {C._esc(machine)} passes work on to: {C._esc(p["attrs"].get("url") or "")}{" | Ollama " + C._esc(p["attrs"]["version"]) if p["attrs"].get("version") else ""} | {p["attrs"].get("models") or 0} model(s){" | " + C._esc(p["attrs"]["error"]) if p["attrs"].get("error") else ""}. Its machine is not measured (nothing of Magpie runs there); what it holds loaded and what is sent there now are in Now.</td></tr>""" for p in parts if p["kind"] == "source")

def _gpus(parts: list) -> str:
    def one(a):
        if a.get("integrated"): return f"""<div class="cv-dim" title="shares the system memory: the part set aside is taken from RAM at boot, and the GTT is more RAM it may map when needed">iGPU {C._esc(a.get("vendor") or "")}: {_num(a.get("vram_gb"), "GB")} set aside + up to {_num(a.get("gtt_gb"), "GB")} shared</div>"""
        return f"""<div class="cv-dim" title="{"its own memory" if a.get("integrated") is False else "whether it has memory of its own is not known"}">GPU {C._esc(a.get("vendor") or "")}: {_num(a.get("vram_gb"), "GB")}{" own" if a.get("integrated") is False else ""}</div>"""
    return "".join(one(p["attrs"]) for p in parts if p["kind"] == "gpu" and p.get("attrs"))

def _fig(f: dict, unit: str = "") -> str:
    if not f: return '<span class="cv-dim">-</span>'
    st, me = f.get("stated"), f.get("measured")
    meas = f"""<b>{_num(me, unit)}</b> <span class="cv-dim" title="{f["n"]} test(s); confidence {f["conf"]}">({f["n"]})</span>""" if me is not None else ""
    said = f"""<span class="cv-dim" title="{C._esc(f.get("source") or "")}">says {_num(st, unit)}</span>""" if st is not None else ""
    return f"{meas} {said}".strip()

# --- Network ---

SHAPING = ("tbf", "htb", "hfsc", "cake", "cbq", "netem")

def _why_slow(n: dict, sp: int) -> str:
    ours, theirs, top, nm = n.get("offered_max"), n.get("partner_max"), n.get("supported_max"), {k: n[k] for k in ("nm_profile_speed", "nm_profile_duplex", "nm_profile_autoneg") if n.get(k)}
    if not (nm.get("nm_profile_speed") or nm.get("nm_profile_duplex")): nm = {}
    fw = "" if n.get("firmware") is None or n["firmware"].strip() else " - it runs without its firmware file (ethtool -i shows none): install or update linux-firmware, then restart the machine"
    if nm: return f"""link at {sp} Mbit/s: the NetworkManager profile "{n.get("nm_profile", "")}" sets {", ".join(f"{k[11:]} {v}" for k, v in nm.items())} - fix: Settings > Machines > the machine > Links between machines > Profile negotiates itself"""
    if n.get("autoneg") == "off": return f"link at {sp} Mbit/s with auto-negotiation off on this machine"
    if ours and top and ours <= sp < top: return f"""link at {sp} Mbit/s: this machine offers only {ours} though it supports {top}"""
    if theirs and theirs <= sp: return f"link at {sp} Mbit/s: the other end (switch port, or the cable's pairs) offered only {theirs}"
    if ours and theirs and min(ours, theirs) > sp: return f"""link at {sp} Mbit/s though both ends offer {min(ours, theirs)}: the driver ({n.get("driver") or "?"}) or firmware{fw}{" - Energy-Efficient Ethernet is " + n["eee"] if n.get("eee", "").startswith("enabled") else ""}"""
    return f"link at {sp} Mbit/s (a cable, port or setting holding it below gigabit){fw}"

def _net_notes(n: dict, mates: list = ()) -> list:
    sp, out = n.get("speed_mbit"), []
    if n.get("default_route") and sp and (fast := max((m for m in mates if m is not n and m.get("state") == "up" and (m.get("speed_mbit") or 0) > sp and any(not x.startswith("169.254.") for x in m.get("addrs") or [])), key=lambda m: m["speed_mbit"], default=None)): out.append(f"""default route goes out here at {sp} Mbit/s while {fast["name"]} is up at {fast["speed_mbit"]}""")
    if n.get("kind") == "ethernet" and n.get("state") == "up" and not n.get("addrs"): out.append("connected but has no address")
    if n.get("kind") == "ethernet" and sp and sp < 1000: out.append(_why_slow(n, sp))
    if n.get("duplex") == "half": out.append("half duplex")
    if n.get("qdisc") in SHAPING: out.append(f"""sends through a {n["qdisc"]} queue""")
    if (e := n.get("rx_errors", 0) + n.get("tx_errors", 0)): out.append(f"{e} errors since boot")
    if (d := n.get("tx_dropped", 0)): out.append(f"{d} sends dropped since boot")
    return out

def net_html(R, machines: list, figs: dict) -> str:
    def irow(g, n):
        a = n["attrs"]
        notes = _net_notes(a, [x["attrs"] for x in R.parts(g["id"]) if x["kind"] == "net"])
        sp = f"""{a["speed_mbit"]} Mbit/s""" if a.get("speed_mbit") else ("-" if a.get("state") == "up" else a.get("state") or "-")
        flag = f"""<span class="chip cv-bad" title="{C._esc("; ".join(notes))}">{C._esc(notes[0])}{f" (+{len(notes) - 1})" if len(notes) > 1 else ""}</span>""" if notes else '<span class="chip cv-ok">ok</span>' if a.get("state") == "up" else ""
        return f"""<tr><td><b>{C._esc(g["name"])}</b></td><td class="mono">{C._esc(a["name"])}</td><td>{C._esc(a.get("kind") or "")}</td><td class="cv-dim">{C._esc(a.get("driver") or "")}</td><td>{C._esc(sp)}</td><td>{C._esc(a.get("duplex") or "")}</td><td>{a.get("mtu") or ""}</td><td class="cv-dim">{C._esc(a.get("qdisc") or "")}</td><td class="mono">{C._esc(", ".join(a.get("addrs") or []))}</td><td>{flag}</td></tr>"""
    rows = "".join(irow(g, n) for g in machines for n in R.parts(g["id"]) if n["kind"] == "net")
    ifs = f"""<b>Network interfaces</b> <span class="cv-dim">as each machine reported at the last read</span><div class="scroll-pane"><table class="cv-tbl"><tr><th>machine</th><th>interface</th><th>kind</th><th>driver</th><th>link</th><th>duplex</th><th>MTU</th><th>queue</th><th>addresses</th><th></th></tr>{rows}</table></div>""" if rows else C._dim("No interfaces reported yet.")
    lanes = [ln for g in machines for ln in R.parts(g["id"]) if ln["kind"] == "lane"]
    def lrow(ln):
        f = figs.get(ln["id"], {})
        return f"""<tr><td>{C._esc(ln["name"])}</td><td class="mono cv-dim">{C._esc(ln["attrs"].get("a_addr"))} &#x2192; {C._esc(ln["attrs"].get("b_addr"))}</td><td>{_fig(f.get("to_mb_s"), "MB/s")}</td><td>{_fig(f.get("from_mb_s"), "MB/s")}</td><td>{_fig(f.get("rtt_ms"), "ms")}</td></tr>"""
    lt = f"""<b>Lanes between machines</b><div class="scroll-pane"><table class="cv-tbl"><tr><th>lane</th><th>addresses</th><th>to</th><th>from</th><th>round trip</th></tr>{"".join(lrow(ln) for ln in lanes)}</table></div>""" if lanes else ""
    return f"""<details><summary><b>Network</b> <span class="cv-dim">interfaces and lanes</span></summary>{ifs}{lt}</details>"""

# --- Panel ---

async def p_resources(c) -> str:
    R, admin = C.AV.resources, C._admin(c.request)
    if not R.groups(): await R.sync()
    figs, provs = R.figures(prefix=True), {p["id"]: p for p in C.AV.lib.list("provider")}
    machines, servers = [g for g in R.groups() if g["kind"] == "machine"], [g for g in R.groups() if g["kind"] == "server"]
    def sline(g):
        n, files = len([1 for m in R.models() for cp in m["copies"] if cp["grp"] == g["id"]]), next((p["attrs"].get("count") for p in R.parts(g["id"]) if p["kind"] == "files"), None)
        holds = f"{files} file(s) of its own" if files is not None else f"{n} model(s) (below)"
        return f"""<tr><td><b>{C._esc(g["name"])}</b></td><td colspan="8" class="cv-dim">speaks {C._esc((provs.get(g.get("provider") or g["id"]) or {}).get("speaks") or "its own language")}, not Magpie. Holds {holds}.</td></tr>"""
    def mline(g):
        gid, parts = g["id"], R.parts(g["id"])
        cpu, ram = figs.get(f"{gid}/cpu", {}), figs.get(f"{gid}/ram", {})
        store, link, t = _disks([p for p in parts if p["kind"] == "storage"]), figs.get(f"portal~{gid}", {}), TESTS.get(gid, {})
        test = f"""<span class="cv-dim">{C._esc(t["notes"][-1] if t.get("notes") else "testing ...")}</span>""" if t.get("running") else C._btn("Test the machine", "res_test", "ui-btn cv-small", face=c.face["id"], pid=gid, part="system") + C._btn("Test its models", "res_test", "ui-btn cv-small", face=c.face["id"], pid=gid, part="models") if admin and gid in provs else ""
        clear = C._btn("&#x2715; results", "res_forget", "ui-btn cv-small", face=c.face["id"], grp=gid, confirm=f"""Clear the test results of {g["name"]}?""") if admin else ""
        return f"""<tr><td><b>{C._esc(g["name"])}</b></td><td>{_fig(cpu.get("threads"))}</td><td>{_fig(cpu.get("cpu_mb_s_all"), "MB/s")}</td><td>{_fig(ram.get("total_gb"), "GB")}{_gpus(parts)}</td><td>{_busy(ram, "mem_gb_s", "GB/s")}</td><td>{_fig(figs.get(f"{gid}/storage/models", {}).get("disk_read_gb_s"), "GB/s")}</td><td>{_fig(link.get("to_mb_s"), "MB/s")} / {_fig(link.get("from_mb_s"), "MB/s")}{" | " + _fig(link.get("rtt_ms"), "ms") if link.get("rtt_ms") else ""}</td><td class="cv-dim">{store}</td><td>{test}{clear}</td></tr>{_reached(g["name"], parts)}"""
    head = """<tr><th>machine</th><th>threads</th><th>processor (hashing)</th><th>memory</th><th>memory rate (copy)</th><th>disk read (models)</th><th>path from / to this portal | round trip</th><th>storage free / total</th><th></th></tr>"""
    ms = [m for m in R.models() if not any(str(cp.get("name", "")).startswith("pool~") for cp in m.get("copies") or [])]
    def speed(m, g):
        here = figs.get(f"""{m["id"]}@{g["id"]}""", {})
        f, mem = here.get("decode_tps"), here.get("ram_gb_loaded")
        held = f"""<br><span class="cv-dim">{_num(mem["measured"], "GB")} loaded</span>""" if mem and mem.get("measured") is not None else ""
        if f and f.get("measured") is not None: return _fig(f, "t/s") + held
        if "chat" not in m["facts"].get("capabilities", []): return '<span class="cv-dim">n/a</span>'
        e = R.estimate(m["id"], g["id"])
        return f"""<span class="cv-dim" title="estimate from {C._esc(e.get("from", ""))}">~{_num(e["decode_tps"])}</span>""" if e else '<span class="cv-dim">-</span>'
    def manage(m):
        have, mid = {cp["grp"]: cp["name"] for cp in m["copies"]}, m["id"]
        to = [g for g in machines if g["id"] not in have]
        pick = f"""<select name="dst" class="module-select" style="width:auto">{"".join(f'<option value="{g["id"]}">{C._esc(g["name"])}</option>' for g in to)}</select>""" if to else ""
        src = next(iter(have))
        moves = f"""<form class="row" onsubmit="return false" id="cv-mv-{abs(hash(mid))}">{pick}{C._btn("Copy", "res_copy", "ui-btn cv-small", face=c.face["id"], mid=mid, src=src, include=f"#cv-mv-{abs(hash(mid))}")}{C._btn("Move", "res_copy", "ui-btn cv-small", face=c.face["id"], mid=mid, src=src, move="1", include=f"#cv-mv-{abs(hash(mid))}")}</form>""" if pick else ""
        rm = lambda g, n: C._btn(f"""Remove {"the last copy" if len(have) == 1 else "copy"} on {C._esc(next((x["name"] for x in machines if x["id"] == g), g))}""", "res_remove", "ui-btn cv-small", face=c.face["id"], mid=mid, grp=g, name=n, last="1" if len(have) == 1 else "", confirm=f"Remove {n}?")
        return f"""<details class="cv-dim"><summary>manage</summary>{moves}<div class="row" style="flex-wrap:wrap">{"".join(rm(g, n) for g, n in have.items())}</div></details>"""
    def mrow(m):
        fx, here = m["facts"], {cp["grp"] for cp in m["copies"]}
        names = ", ".join(sorted({cp["name"] for cp in m["copies"]}))
        kv = figs.get(m["id"], {}).get("kv_bytes_per_token_f16", {})
        cells = "".join(f"""<td{' class="cv-dim"' if g["id"] not in here else ""}>{speed(m, g)}</td>""" for g in machines)
        unread = f"""<br><span class="cv-dim" title="{C._esc(fx["unread"])}">header not read</span>""" if fx.get("unread") else ""
        return f"""<tr><td class="mono">{C._esc(names)}{unread}{manage(m) if admin else ""}</td><td>{C._esc(str(fx.get("general.architecture") or "-"))}</td><td>{_num(fx.get("params_b"), "B")}{f' <span class="cv-dim">{fx["experts_used"]}/{fx["experts"]} experts</span>' if fx.get("experts") else ""}</td><td>{_num(fx.get("bpw"))}</td><td>{_num(round(m["size"] / 1e9, 1), "GB")}</td><td>{_fig(kv, "B") if kv else "-"}</td><td>{_num(fx.get("context_length"))}</td>{cells}</tr>"""
    mhead = f"""<tr><th>model (names it has)</th><th>architecture</th><th>parameters</th><th>bits/weight</th><th>size</th><th>KV per token</th><th>trained context</th>{"".join(f'<th>{C._esc(g["name"])} t/s</th>' for g in machines)}</tr>"""
    def path(a, b):
        if a["id"] == b["id"]: return '<td class="cv-dim">-</td>'
        f = figs.get(f"""{a["id"]}~{b["id"]}""", {}).get("to_mb_s") or figs.get(f"""{b["id"]}~{a["id"]}""", {}).get("from_mb_s")
        lag = figs.get(f"""{a["id"]}~{b["id"]}""", {}).get("rtt_ms") or figs.get(f"""{b["id"]}~{a["id"]}""", {}).get("rtt_ms")
        lane = max(((k.split("@", 1)[1], v["to_mb_s"]) for k, v in figs.items() if k.startswith(f"""{a["id"]}~{b["id"]}@""") and (v.get("to_mb_s") or {}).get("best")), key=lambda x: x[1]["best"], default=None)
        other = f"""<br><span class="cv-dim">fastest lane {C._esc(lane[0])}:</span> {_fig(lane[1], "MB/s")}""" if lane and (not f or lane[1]["best"] > (f.get("best") or 0) * 1.2) else ""
        return f"""<td>{_fig(f, "MB/s")}{" | " + _fig(lag, "ms") if lag else ""}{other}</td>""" if f or other else '<td class="cv-dim">-</td>'
    paths = f"""<b>Paths between machines</b><div class="scroll-pane"><table class="cv-tbl"><tr><th>from &#x2192; to</th>{"".join(f'<th>{C._esc(g["name"])}</th>' for g in machines)}</tr>{"".join(f'<tr><td><b>{C._esc(a["name"])}</b></td>{"".join(path(a, b) for b in machines)}</tr>' for a in machines)}</table></div>""" if len(machines) > 1 else ""
    poll = f"""<div id="cv-res-tests" hx-get="{C._P}/res_tests?face={c.face["id"]}" hx-trigger="load, every 3s" hx-swap="innerHTML"></div>""" if TESTS else ""
    every = C._btn("Test every machine", "res_test_all", face=c.face["id"], part="system") + C._btn("Test every machine's models", "res_test_all", face=c.face["id"], part="models") if admin and not any(t.get("running") for t in TESTS.values()) else ""
    some = f"""<details><summary class="cv-dim">Test a set of machines (the paths among them)</summary><form class="row" style="flex-wrap:wrap" id="cv-test-set" onsubmit="return false">{"".join(f'<label class="chip"><input type="checkbox" name="ids" value="{C._esc(g["provider"])}"> {C._esc(g["name"])}</label>' for g in machines if g.get("provider") and C.AV.lib.has("provider", g["provider"]) and not C.AV.lib.get("provider", g["provider"]).get("speaks"))}<label class="cv-dim"><input type="checkbox" name="models" value="1"> their models too</label>{C._btn("Test these", "res_test_all", "ui-btn cv-small", face=c.face["id"], include="#cv-test-set")}</form></details>""" if every else ""
    forget = C._btn("Clear every test result", "res_forget", "ui-btn cv-danger", face=c.face["id"], confirm="Clear the test results of every machine, model and path?") if admin else ""
    top = f"""<div class="row">{C._btn("Read the machines again", "res_sync", face=c.face["id"])}{every}<span class="grow"></span>{forget}</div>{some}"""
    return f"""{poll}{top}{C._dim("Bold: measured (number of tests). Grey 'says': stated. ~: estimated.")}<div class="scroll-pane"><table class="cv-tbl cv-roomy">{head}{"".join(mline(g) for g in machines) or '<tr><td colspan="9" class="cv-dim">no machine yet</td></tr>'}{"".join(sline(g) for g in servers)}</table></div>{paths}{net_html(R, machines, figs)}<b>Models</b><div class="scroll-pane"><table class="cv-tbl">{mhead}{"".join(mrow(m) for m in ms) or '<tr><td class="cv-dim">no models listed</td></tr>'}</table></div>"""

def tests_html(face: str = "") -> str:
    chip = lambda t: ("cv-mid", "under way") if t["running"] else ("cv-bad", "stopped") if any(n.startswith("stopped:") for n in t["notes"]) else ("cv-ok", "done: read again to see the figures")
    clear = f"""<div class="row"><span class="grow"></span>{C._btn("Clear finished from this list", "res_tests_clear", "ui-btn cv-small", face=face)}</div>""" if face and any(not t["running"] for t in TESTS.values()) else ""
    return clear + "".join(f"""<div class="row"><b class="grow">{C._esc(pid)}</b><span class="chip {chip(t)[0]}">{chip(t)[1]}</span></div><div class="cv-dim" style="margin:0 0 .3rem 1em;overflow-wrap:anywhere">{C._esc(" | ".join(t["notes"][-3:]))}</div>""" for pid, t in TESTS.items())

# --- Handlers ---

def _p(gid: str) -> dict: return C.AV.lib.get("provider", gid)

async def p_models(c) -> str:
    R, admin = C.AV.resources, C._admin(c.request)
    if not R.groups(): await R.sync()
    machines = [g for g in R.groups() if g["kind"] in ("machine", "server")]
    ms = [m for m in R.models() if not any(str(cp.get("name", "")).startswith("pool~") for cp in m.get("copies") or [])]
    names = {g["id"]: g["name"] for g in R.groups()}
    does, kinds_of = {}, {g["id"]: g["kind"] for g in R.groups()}
    for o in C._offers_now():
        for a in o["assets"]: does.setdefault(a["name"], set()).update(a.get("capabilities") or [])
    def cell(m, g):
        cp = next((x for x in m["copies"] if x["grp"] == g["id"]), None)
        if g["kind"] == "server":
            if not cp: return '<td class="cv-dim">-</td>'
            rm = C._btn("remove", "res_remove", "ui-btn cv-small cv-danger", face=c.face["id"], mid=m["id"], grp=g["id"], name=cp["name"], last="1" if len(m["copies"]) == 1 else "", confirm=f"""Remove {cp["name"]} from {g["name"]}?""") if admin else ""
            return f"""<td><span class="chip cv-ok" title="{C._esc(cp["location"])}">here</span> {rm}</td>"""
        if cp:
            only = len(m["copies"]) == 1
            rm = C._btn("remove", "res_remove", "ui-btn cv-small cv-danger", face=c.face["id"], mid=m["id"], grp=g["id"], name=cp["name"], last="1" if only else "", confirm=f"""Remove {cp["name"]} from {g["name"]}?""") if admin else ""
            return f"""<td><span class="chip cv-ok" title="{C._esc(cp.get("location") or "")}">here</span> {rm}</td>"""
        if not admin or not m["copies"] or not any(kinds_of.get(x["grp"]) == "machine" for x in m["copies"]): return '<td class="cv-dim">-</td>'
        return f"""<td class="cv-dim">- {C._btn("bring here ...", "res_bring", "ui-btn cv-small", face=c.face["id"], mid=m["id"], dst=g["id"])}</td>"""
    rules = R.naming()
    named = sorted(((R.name_of(min(cp["name"] for cp in m["copies"]), m["facts"], rules), m) for m in ms), key=lambda x: (x[0][0], x[0][1], x[1]["size"]))
    def row(i, bv, m):
        nm = sorted({cp["name"] for cp in m["copies"]})
        kinds = sorted({k for n in nm for k in does.get(n, [])})
        first = i == 0 or named[i - 1][0][0] != bv[0]
        locs = {C._esc(names.get(cp["grp"], cp["grp"])): C._esc(cp.get("location") or "") for cp in m["copies"]}
        loc = "<br>".join(f"""<span class="cv-key">{w}</span> {p or "-"}""" for w, p in locs.items())
        return f"""<tr class="cv-mrow" data-kinds="{C._esc(" ".join(kinds))}" data-size="{m["size"]}" data-copies="{len(m["copies"])}" data-name="{C._esc(bv[0].lower())}"><td class="mono"><b>{C._esc(bv[0]) if first else ""}</b></td><td class="mono">{C._esc(bv[1] or "-")}</td><td class="mono cv-dim" style="overflow-wrap:anywhere">{C._esc(", ".join(nm))} {C._btn("&#x2139;", "res_info", "ui-btn cv-small", face=c.face["id"], mid=m["id"])}</td><td class="cv-dim">{C._esc(", ".join(kinds) or "-")}</td><td>{_num(round(m["size"] / 1e9, 1), "GB")}</td><td class="cv-loc cv-dim mono" style="overflow-wrap:anywhere">{loc}</td>{"".join(cell(m, g) for g in machines)}</tr>"""
    poll = f"""<div id="cv-res-tests" hx-get="{C._P}/res_tests?face={c.face["id"]}" hx-trigger="load, every 3s" hx-swap="innerHTML"></div>""" if TESTS else ""
    head = f"""<thead><tr><th>model</th><th>variant</th><th>names it has</th><th>does</th><th>size</th><th>place</th>{"".join(f"<th>{C._esc(g['name'])}</th>" for g in machines)}</tr></thead>"""
    servers = [g for g in machines if g["kind"] == "server"]
    pulls = "".join(f"""<form class="row" style="flex-wrap:wrap" onsubmit="return false" id="cv-pull-{n}"><span class="cv-key">{C._esc(g["name"])}</span><input name="model" class="module-select" placeholder="model name">{C._btn("Pull", "res_pull", "ui-btn cv-small", face=c.face["id"], grp=g["id"], include=f"#cv-pull-{n}")}</form>""" for n, g in enumerate(servers)) if admin else ""
    limits = f"""<div class="sec">Servers that are not nodes</div>{pulls}""" if servers else ""
    body = f"""<tbody id="cv-mb">{"".join(row(i, bv, m) for i, (bv, m) in enumerate(named)) or '<tr><td class="cv-dim">no models listed yet: Read the machines again</td></tr>'}</tbody>"""
    kinds = sorted({k for v in does.values() for k in v})
    ctl = f"""<div class="row" style="flex-wrap:wrap"><input id="cv-mf" class="module-select" placeholder="find (name or what it does)" style="width:12em"><select id="cv-mk" class="module-select"><option value="">does anything</option>{"".join(C._option(k, k, "") for k in kinds)}</select><label class="cv-dim"><input type="checkbox" id="cv-mlora" checked> hide LoRAs</label><select id="cv-ms" class="module-select"><option value="name">by name</option><option value="size">largest first</option><option value="copies">fewest copies first</option></select><span class="grow"></span><button type="button" class="ui-btn cv-small" id="cv-loc">places</button></div>"""
    js = """<script>(function(){var mb=document.getElementById('cv-mb');if(!mb)return;var tb=mb.closest('table'),f=document.getElementById('cv-mf'),l=document.getElementById('cv-loc'),k=document.getElementById('cv-mk'),lo=document.getElementById('cv-mlora'),so=document.getElementById('cv-ms');var keep=function(id,el,prop){try{var v=sessionStorage.getItem(id);if(v!==null)el[prop]=prop==='checked'?v==='1':v;}catch(e){}};keep('cv-models-q',f,'value');keep('cv-models-k',k,'value');keep('cv-models-lora',lo,'checked');keep('cv-models-s',so,'value');function go(){var q=f.value.trim().toLowerCase(),kind=k.value,rows=Array.prototype.slice.call(mb.rows);try{sessionStorage.setItem('cv-models-q',f.value);sessionStorage.setItem('cv-models-k',kind);sessionStorage.setItem('cv-models-lora',lo.checked?'1':'0');sessionStorage.setItem('cv-models-s',so.value);}catch(e){}rows.forEach(function(r){var ks=(r.dataset.kinds||'').split(' '),t=(r.textContent||'').toLowerCase(),lora=ks.length&&ks.every(function(x){return x.indexOf('lora')>=0;});r.style.display=(!q||t.indexOf(q)>=0)&&(!kind||ks.indexOf(kind)>=0)&&!(lo.checked&&lora)?'':'none';});var by=so.value,num=function(r,a){return parseFloat(r.dataset[a]||'0');};rows.sort(function(a,b){return by==='size'?num(b,'size')-num(a,'size'):by==='copies'?num(a,'copies')-num(b,'copies'):0;});if(by!=='name')rows.forEach(function(r){mb.appendChild(r);});}[f,k,lo,so].forEach(function(el){el.addEventListener(el===f?'input':'change',go);});go();var cols=tb.querySelectorAll('tr > :nth-child(6)'),on=false;function places(){for(var i=0;i<cols.length;i++)cols[i].style.display=on?'':'none';l.textContent=on?'places: shown':'places: hidden';}l.addEventListener('click',function(){on=!on;places();});places();})();</script>"""
    return f"""{poll}{await downloads_html(c.face["id"]) if admin else ""}<div class="row">{C._btn("Read the machines again", "res_sync", face=c.face["id"])}<span class="grow"></span></div>{ctl}<div class="scroll-pane"><table class="cv-tbl">{head}{body}</table></div>{limits}{_naming_form(c.face["id"], rules) if admin else ""}{js}"""

async def _h_copy(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin copies or moves models.", True), "cv-msg")
    R, mid, src, dst = C.AV.resources, payload["mid"], _p(payload["src"]), _p(payload["dst"])
    name = next(cp["name"] for cp in R.copies(mid) if cp["grp"] == src["id"])
    TESTS[f"model {name}"] = t = {"running": True, "notes": [f"""{"moving" if payload.get("move") else "copying"} to {dst.get("name") or dst["id"]}"""]}
    async def go():
        try:
            got = await R.copy(mid, src, name, dst, t["notes"].append)
            if payload.get("move") and got["copied"]: t["notes"].append(f"""removed where it was: {(await R.remove(mid, src, name))}""")
        except C.PROV.ProviderError as e: t["notes"].append(f"stopped: {e}")
        t["running"] = False
    _spawn(go())
    C._changed(imr, "models", "resources")
    return imr.oob("", "cv-modal").oob(C._note(f"""{"Moving" if payload.get("move") else "Copying"} {C._esc(name)}: this section follows it."""), "cv-msg")

async def _h_bring(request, payload, imr):
    R, names = C.AV.resources, {g["id"]: g["name"] for g in C.AV.resources.groups()}
    srcs, dst = [x for x in R.copies(payload["mid"]) if (next((g for g in R.groups() if g["id"] == x["grp"]), {}).get("kind") == "machine")], payload["dst"]
    opts = "".join(f"""<option value="{C._esc(x["grp"])}">{C._esc(names.get(x["grp"], x["grp"]))} - {C._esc(x.get("location") or "")}</option>""" for x in srcs)
    form = f"""<form id="cv-bring-f" class="cv-form" onsubmit="return false"><label class="row"><span class="cv-dim">from</span><select name="src" class="module-select grow">{opts}</select></label><div class="row"><span class="grow"></span>{C._btn("Copy here", "res_copy", face=payload["face"], mid=payload["mid"], dst=dst, include="#cv-bring-f")}{C._btn("Move here", "res_copy", face=payload["face"], mid=payload["mid"], dst=dst, move="1", include="#cv-bring-f", confirm="It is removed from where it was once the copy is checked.")}</div></form>"""
    return imr.oob(C.UI.modal("cv-bring", f"""{C._esc(next((x["name"] for x in srcs), payload["mid"]))} to {C._esc(names.get(dst, dst))}""", form, width="95%", max_width="36rem"), "cv-modal")

async def _assets_of(p: dict) -> list:
    try: return await C.PROV.assets(p, timeout=20.0)
    except C.PROV.ProviderError: return []

async def _h_info(request, payload, imr):
    R, names = C.AV.resources, {g["id"]: g for g in C.AV.resources.groups()}
    copies, facts, rows = R.copies(payload["mid"]), {}, []
    for cp in copies:
        g = names.get(cp["grp"], {})
        if not (g.get("provider") and C.AV.lib.has("provider", g["provider"])): rows.append(f"""<tr><td>{C._esc(g.get("name") or cp["grp"])}</td><td class="mono">{C._esc(cp["name"])}</td><td class="cv-dim">no connection to ask</td></tr>"""); continue
        try: got = await R.info(C.AV.lib.get("provider", g["provider"]), cp["name"])
        except C.PROV.ProviderError as e: got = {"error": str(e)}
        facts = facts or got.get("facts") or {}
        files = "<br>".join(f"""{C._esc(f["location"])}/{C._esc(f["path"])} ({f["size"] / 1e9:.2f} GB)""" for f in (got.get("where") or {}).get("files", [])) or C._esc(got.get("error") or (None if C.AV.lib.get("provider", g["provider"]).get("speaks") else got.get("facts_error")) or "kept by its server")
        out = C._btn("Leave the Ollama store", "res_unstore", "ui-btn cv-small", face=payload["face"], mid=payload["mid"], grp=cp["grp"], name=cp["name"], confirm=f"""Make {cp["name"]} plain files on {g.get("name") or cp["grp"]}?""") if (got.get("where") or {}).get("unstore") and C._admin(request) else ""
        if C.AV.lib.get("provider", g["provider"]).get("speaks"): got["asset"] = next((x for x in await _assets_of(C.AV.lib.get("provider", g["provider"])) if x["name"] == cp["name"]), {})
        rows.append(f"""<tr><td>{C._esc(g.get("name") or cp["grp"])}</td><td class="mono">{C._esc(cp["name"])}{out}</td><td class="mono cv-dim" style="overflow-wrap:anywhere">{files}</td></tr><tr><td class="cv-dim">can do</td><td colspan="2">{_sees(g, cp, got, len(rows), payload["face"], payload["mid"], C._admin(request))}</td></tr>""")
    head = "".join(f"""<tr><td>{C._esc(k)}</td><td class="mono">{C._esc(v)}</td></tr>""" for k, v in facts.items() if k not in ("name", "size", "source", "files") and isinstance(v, (str, int, float)) and v not in ("", None)) or '<tr><td class="cv-dim">no header read</td></tr>'
    opts = "".join(C._option(cp["grp"] + "|" + cp["name"], f"""{names.get(cp["grp"], {}).get("name") or cp["grp"]}: {cp["name"]}""", "") for cp in copies)
    form = f"""<form id="cv-ren-f" class="cv-form" onsubmit="return false"><div class="row"><select name="which" class="module-select grow"><option value="*">every copy</option>{opts}</select><input name="to" class="module-select grow" placeholder="new name" value="{C._esc(copies[0]["name"] if copies else "")}"></div><div class="row"><span class="grow"></span>{C._btn("Rename", "res_rename", face=payload["face"], mid=payload["mid"], include="#cv-ren-f", confirm="Rename it?")}</div></form>"""
    lab = next((v for cp in copies if (v := C.AV.resources.naming().get("names", {}).get(cp["name"]))), {})
    label = f"""<form id="cv-lab-f" class="cv-form" onsubmit="return false"><div class="row"><input name="base" class="module-select grow" placeholder="label, e.g. qwen3.8-9b" value="{C._esc(lab.get("base", ""))}"><input name="variant" class="module-select" style="width:8em" placeholder="variant" value="{C._esc(lab.get("variant", ""))}"></div><div class="row"><span class="cv-dim grow">{C._esc(", ".join(sorted({cp["name"] for cp in copies})))}</span>{C._btn("Label it", "res_label", face=payload["face"], mid=payload["mid"], include="#cv-lab-f")}</div></form>""" if C._admin(request) else ""
    body = f"""<div id="cv-ren-msg"></div><table class="cv-tbl"><tr><th>machine</th><th>name there</th><th>its files</th></tr>{"".join(rows)}</table><b>Header</b><table class="cv-tbl">{head}</table><b>Label</b>{label}<b>Rename the files</b>{form}"""
    return imr.oob(C.UI.modal("cv-res-info", "Model", body, width="95%", max_width="48rem"), "cv-modal")

CAN = ("chat", "generate", "decide", "vision", "embed")

def _can_form(fid: str, can: list, has: list, set_: bool, extra: str, **kw) -> str:
    ticks = "".join(f"""<label><input type="checkbox" name="caps" value="{c}"{" checked" if c in has else ""} onchange="this.form.capmode.value='set'"> {c}</label>""" for c in can)
    mode = f"""<select name="capmode" class="module-select"><option value="auto"{"" if set_ else " selected"}>as found</option><option value="set"{" selected" if set_ else ""}>only what is ticked</option></select>"""
    return f"""<form id="{fid}" class="cv-form" onsubmit="return false">{extra}<div class="row"><span class="cv-dim">can be asked to</span>{mode}{ticks}<span class="grow"></span>{C._btn("Save", "res_caps", include="#" + fid, **kw)}</div></form>"""

def _sees(g: dict, cp: dict, got: dict, i: int, face: str, mid: str, admin: bool) -> str:
    f, kw = got.get("facts") or {}, {"face": face, "mid": mid, "grp": cp["grp"], "name": cp["name"], "slot": f"cv-pf-{i}"}
    if "asset" in got:
        a, held = got["asset"], (C.AV.lib.get("provider", g["provider"]).get("capabilities") or {}).get(cp["name"])
        return f"""<div>{C._esc(", ".join(a.get("capabilities") or []) or "nothing listed")}</div>{_can_form(f"cv-can-{i}", [c for c in CAN if c != "decide"], a.get("capabilities") or [], bool(held), "", **kw) if admin else ""}"""
    v = f.get("vision")
    if not v: return f"""<div>{C._esc(", ".join(f.get("capabilities") or [])) or "-"}</div>"""
    seen = f"""sees pictures, with {C._esc(v["file"])} <span class="cv-dim">({C._esc(v["how"])})</span>""" if v.get("file") else f"""does not see pictures <span class="cv-dim">({C._esc(v["how"])})</span>"""
    here = v.get("projectors_here") or []
    pick = "".join(C._option(x["file"], f"""{"fits" if x.get("fits") else "may fit" if x.get("fits") is None else "does not fit"} - {x["file"]}""", v["set"].get("mmproj", "")) for x in sorted(here, key=lambda x: (x.get("fits") is not True, x.get("fits") is False, x["file"])))
    proj = f"""<div class="row"><span class="cv-dim">projector</span><select name="mmproj" class="module-select grow"><option value="">found by itself</option><option value="none"{" selected" if v["set"].get("mmproj") == "none" else ""}>none</option>{pick}</select></div>"""
    look = f"""<div class="row">{C._btn("Look for its projector", "res_projfind", "ui-btn cv-small", **kw)}<span class="cv-dim grow">asks huggingface.co</span></div><div id="cv-pf-{i}"></div>""" if admin and not v.get("file") else ""
    return f"""<div>{C._esc(", ".join(f.get("capabilities") or []))} - {seen}</div>{C._dim(C._esc(v.get("hint") or ""))}{look}{_can_form(f"cv-can-{i}", v.get("can") or CAN, f.get("capabilities") or [], bool(v["set"].get("capabilities")), proj, at=v["settings_at"], **kw) if admin else ""}"""

async def _h_projfind(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin fetches files onto machines.", True), payload["slot"])
    g = next((x for x in C.AV.resources.groups() if x["id"] == payload["grp"]), {})
    try: got = await C.PROV.machine(C.AV.lib.get("provider", g["provider"]), "GET", f"""/api/model/projector_search?model={C.quote(payload["name"])}""", timeout=120.0)
    except C.PROV.ProviderError as e: return imr.oob(C._note(f"Not looked: {e}", True), payload["slot"])
    def row(x):
        state = "fits" if x["fits"] else "may fit" if x["fits"] is None else "does not fit: " + x["why"]
        to = x["save_as"]
        act = C._dim("here already") if to["here"] else C._btn("Fetch", "res_projget", "ui-btn cv-small", grp=payload["grp"], slot=payload["slot"], url=x["url"], location=to["location"], folder=to["folder"], dl=to["name"]) if x["fits"] is not False else ""
        return f"""<tr><td class="mono">{C._esc(x["repo"])}<br>{C._esc(x["file"])}</td><td>{x["size"] / 1e9:.2f} GB</td><td>{(x.get("facts") or {}).get("width") or "-"}</td><td>{C._esc(state)}</td><td>{act}</td></tr>"""
    rows = "".join(row(x) for x in got["candidates"]) or '<tr><td class="cv-dim" colspan="5">No projector files found.</td></tr>'
    return imr.oob(f"""{"".join(C._note(e, True) for e in got["errors"])}<table class="cv-tbl"><tr><th>repository / file</th><th>size</th><th>width</th><th>fits</th><th></th></tr>{rows}</table>""", payload["slot"])

async def _h_projget(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin fetches files onto machines.", True), payload["slot"])
    g = next((x for x in C.AV.resources.groups() if x["id"] == payload["grp"]), {})
    try: await C.PROV.manage(C.AV.lib.get("provider", g["provider"]), "PUT", "download", payload["dl"], {k: payload[k] for k in ("url", "location", "folder")})
    except C.PROV.ProviderError as e: return imr.oob(C._note(f"""{payload["dl"]}: not started - {e}""", True), payload["slot"])
    return imr.oob(C._note(f"""Fetching {payload["dl"]} into {payload["folder"]}."""), payload["slot"])

async def _h_caps(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin sets what a model can do.", True), "cv-ren-msg")
    g = next((x for x in C.AV.resources.groups() if x["id"] == payload["grp"]), {})
    p, name, caps = C.AV.lib.get("provider", g["provider"]), payload["name"], payload.get("caps") or []
    want = ([caps] if isinstance(caps, str) else list(caps)) if payload.get("capmode") == "set" else None
    if want == []: return imr.oob(C._note("Tick at least one capability, or choose as found.", True), "cv-ren-msg")
    if p.get("speaks"): C.AV.lib.save("provider", {**{k: v for k, v in p.items() if k not in ("modified", "by")}, "capabilities": {**{k: v for k, v in (p.get("capabilities") or {}).items() if k != name}, **({name: want} if want else {})}}, by=C._user(request))
    else:
        try:
            for key, v in ((payload["at"] + ".mmproj", payload.get("mmproj") or None), (payload["at"] + ".capabilities", want)): await C.PROV.machine(p, "PATCH", "/settings", {"path": key, "value": v, "source": f"{C._user(request)} from the portal"}, timeout=30.0)
        except C.PROV.ProviderError as e: return imr.oob(C._note(f"{name}: not saved - {e}", True), "cv-ren-msg")
    return await _h_info(request, payload, imr)

async def _h_label(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin labels models.", True), "cv-ren-msg")
    R = C.AV.resources
    rules, base, variant = R.naming(), (payload.get("base") or "").strip(), (payload.get("variant") or "").strip()
    names = {cp["name"] for cp in R.copies(payload["mid"])}
    R.set_naming({**rules, "names": {**{k: v for k, v in (rules.get("names") or {}).items() if k not in names}, **({n: {"base": base, **({"variant": variant} if variant else {})} for n in names} if base else {})}})
    return imr.oob(C._note(f"""{"Labelled " + base if base else "Label taken off"} for {", ".join(sorted(names))}."""), "cv-ren-msg")

async def _h_rename(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin renames models.", True), "cv-ren-msg")
    R, names, to = C.AV.resources, {g["id"]: g for g in C.AV.resources.groups()}, (payload.get("to") or "").strip()
    targets = [(cp["grp"], cp["name"]) for cp in R.copies(payload["mid"])] if payload.get("which") in (None, "", "*") else [tuple(payload["which"].split("|", 1))]
    said = []
    for grp, name in targets:
        g = names.get(grp, {})
        if name == to: continue
        try: said.append(f"""{g.get("name") or grp}: {(await R.rename(C.AV.lib.get("provider", g["provider"]), name, to))["to"]}""")
        except (C.PROV.ProviderError, KeyError) as e: said.append(f"""{g.get("name") or grp}: not renamed - {e}""")
    return imr.oob(C._note("Renamed. " + "; ".join(said) if said else "Nothing to rename.", any("not renamed" in x for x in said)), "cv-ren-msg")

async def _h_unstore(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin moves model files.", True), "cv-ren-msg")
    g = next((x for x in C.AV.resources.groups() if x["id"] == payload["grp"]), {})
    try: await C.AV.resources.unstore(C.AV.lib.get("provider", g["provider"]), payload["name"])
    except (C.PROV.ProviderError, KeyError) as e: return imr.oob(C._note(f"""{payload["name"]}: not moved - {e}""", True), "cv-ren-msg")
    return await _h_info(request, payload, imr)

async def _h_remove(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin removes models.", True), "cv-msg")
    try: got = await C.AV.resources.remove(payload["mid"], _p(payload["grp"]), payload["name"], bool(payload.get("last")))
    except C.PROV.ProviderError as e: got = {"removed": False, "why": str(e)}
    C._recheck()
    C._changed(imr, "models", "resources", "fits", "needs", "settings")
    return imr.oob(C._note(f"""Removed: {got["freed_gb"]} GB freed.""" if got["removed"] else f"""Not removed: {got["why"]}""", not got["removed"]), "cv-msg")

async def _h_pull(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin brings models onto a server.", True), "cv-msg")
    p, name = _p(payload["grp"]), payload.get("model", "").strip()
    if not name: return imr.oob(C._note("Name the model to pull.", True), "cv-msg")
    TESTS[f"model {name}"] = t = {"running": True, "notes": [f"""{p.get("name") or p["id"]} is pulling it"""]}
    async def go():
        try: t["notes"].append(f"""done: {await C.AV.resources.pull(p, name)}""")
        except C.PROV.ProviderError as e: t["notes"].append(f"stopped: {e}")
        t["running"] = False
    _spawn(go())
    C._changed(imr, "models", "resources")
    return imr.oob(C._note(f"Pulling {C._esc(name)}: this section follows it."), "cv-msg")

async def _h_sync(request, payload, imr):
    C.PROV.forget()
    C._recheck()
    got = await C.AV.resources.sync()
    bad = [f"""{r["group"]}: {r["error"]}""" for r in got if r.get("error")]
    C._changed(imr, "models", "resources", "fits", "needs", "settings")
    return imr.oob(C._note("Read again." + (" Not reached: " + "; ".join(bad) if bad else ""), bool(bad)), "cv-msg")

def _models_on(p: dict) -> list:
    return [(cp["name"], m["id"]) for m in C.AV.resources.models() for cp in m["copies"] if cp["grp"] == p["id"] and "chat" in m["facts"].get("capabilities", []) and not cp["location"]]

async def _run(p: dict, among: list = None, models: bool = True, system: bool = True):
    ms = _models_on(p) if models else []
    paths = f" to {len(among)} other(s)" if among is not None else ""
    TESTS[p["id"]] = t = {"running": True, "notes": [f"""testing: {f"the machine, its paths{paths}, " if system else ""}{len(ms)} model(s)"""]}
    try: t["result"] = await C.AV.resources.characterize(p, ms, t["notes"].append, among, system)
    except C.PROV.ProviderError as e: t["notes"].append(f"stopped: {e}")
    t["running"] = False

async def _h_tests_clear(request, payload, imr):
    for k in [k for k, t in TESTS.items() if not t["running"]]: TESTS.pop(k)
    return C._changed(imr, "models", "resources")

async def _h_forget(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin clears test results.", True), "cv-msg")
    n = C.AV.resources.forget(payload.get("grp") or "")
    C._changed(imr, "resources")
    return imr.oob(C._note(f"""Cleared {n} test figure(s){" of " + C._esc(payload["grp"]) if payload.get("grp") else ""}."""), "cv-msg")

async def _h_test(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin starts tests.", True), "cv-msg")
    p = C.AV.lib.get("provider", payload["pid"])
    _spawn(_run(p, models=payload.get("part") != "system", system=payload.get("part") != "models"))
    C._changed(imr, "resources")
    return imr.oob(C._note(f"""Testing {C._esc(p.get("name") or p["id"])}: this section follows it."""), "cv-msg")

async def _h_test_all(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin starts tests.", True), "cv-msg")
    ids = payload.get("ids") or []
    ids = [ids] if isinstance(ids, str) else ids
    ps = [p for p in C.AV.lib.list("provider") if not p.get("speaks") and (not ids or p["id"] in ids)]
    if ids and len(ps) < 2: return imr.oob(C._note("Tick at least two machines.", True), "cv-msg")
    for p in ps: TESTS[p["id"]] = {"running": True, "notes": ["waiting its turn"]}
    async def go():
        await C.AV.resources.sync()
        for p in ps: await (_run(p, [q["id"] for q in ps], bool(payload.get("models"))) if ids else _run(p, models=payload.get("part") != "system", system=payload.get("part") != "models"))
    _spawn(go())
    C._changed(imr, "resources")
    return imr.oob(C._note(f"""Testing {len(ps)} machine(s) one after another: this section follows it."""), "cv-msg")

# --- Downloads ---

async def _dl_nodes() -> list:
    async def one(g):
        p = _p(g["provider"])
        try:
            if "download" not in (await C.PROV.manage(p, "GET")).get("kinds", {}): return (g, p, None, "")
            return (g, p, (await C.PROV.manage(p, "GET", "download"))["assets"], "")
        except C.PROV.ProviderError as e: return (g, p, None, str(e))
    return await asyncio.gather(*(one(g) for g in C.AV.resources.groups() if g["kind"] == "machine"))

def _dl_row(face_id: str, g: dict, p: dict, d: dict) -> str:
    bar = f"""<progress max="{d["size"]}" value="{d["got"]}" style="width:8em"></progress> {d["got"] / 1e9:.2f} of {d["size"] / 1e9:.2f} GB""" if d.get("live") and d.get("size") else C._esc(d["status"])
    again = C._btn("continue", "res_dl", "ui-btn cv-small", face=face_id, pid=p["id"], name=d["name"], url=d["url"], location=d["location"], folder=d["folder"]) if not d.get("live") and d["status"] not in ("here",) else ""
    forget = C._btn("forget", "res_dl_rm", "ui-btn cv-small", face=face_id, pid=p["id"], name=d["name"], forget="1") if not d.get("live") else ""
    rm = C._btn("stop and delete the file" if d.get("live") else "delete the file", "res_dl_rm", "ui-btn cv-small cv-danger", face=face_id, pid=p["id"], name=d["name"], confirm=f"""Delete the FILE {d["name"]} from {g["name"]}?""") if d["status"] != "the file is gone from its place" else ""
    return f"""<tr><td>{C._esc(g["name"])}</td><td class="mono" style="overflow-wrap:anywhere" title="{C._esc(d["url"])}">{C._esc(d["name"])}</td><td class="mono cv-dim">{C._esc(d["location"])}/{C._esc(d["folder"])}</td><td>{bar}</td><td>{again}{forget}{rm}</td></tr>"""

async def downloads_html(face_id: str) -> str:
    nodes = await _dl_nodes()
    on, off = [(g, p) for g, p, ds, _ in nodes if ds is not None], [(g, e) for g, p, ds, e in nodes if ds is None]
    live = any(d.get("live") or d["status"] == "starting" for _, _, ds, _ in nodes for d in ds or [])
    rows = "".join(_dl_row(face_id, g, p, d) for g, p, ds, _ in nodes for d in ds or [])
    poll = f"""hx-get="{C._P}/downloads?face={C.quote(face_id)}" hx-trigger="every 3s" hx-swap="outerHTML" """ if live else ""
    opts = "".join(f"""<option value="{C._esc(p["id"])}">{C._esc(g["name"])}</option>""" for g, p in on)
    form = f"""<form id="cv-dl-f" class="row" style="flex-wrap:wrap" onsubmit="return false"><select name="pid" class="module-select">{opts}</select><input name="url" class="module-select grow" placeholder="https://huggingface.co/.../file.gguf"><input name="name" class="module-select" placeholder="name there"><input name="location" class="module-select" style="width:8em" value="text_models"><input name="folder" class="module-select" style="width:8em" value="gguf_local"><input name="token" type="password" class="module-select" style="width:8em" placeholder="access token">{C._btn("Download", "res_dl", "ui-btn", face=face_id, include="#cv-dl-f")}</form>""" if on else ""
    why = "; ".join(f"""{g["name"]}: {"not reached - " + e if e else "downloads program not active"}""" for g, e in off)
    ended = "".join(C._btn(f"""forget finished on {g["name"]}""", "res_dl_rm", "ui-btn cv-small", face=face_id, pid=p["id"], done="1") for g, p, ds, _ in nodes if any(not d.get("live") and d["status"] in ("here", "the file is gone from its place") for d in ds or []))
    table = f"""<div class="row" style="flex-wrap:wrap">{ended}</div><div class="scroll-pane"><table class="cv-tbl"><tr><th>machine</th><th>file</th><th>into</th><th>state</th><th></th></tr>{rows}</table></div>""" if rows else ""
    return f"""<div id="cv-dl" {poll}><div class="sec">Bring a model onto a machine</div>{form}{C._dim(C._esc(why))}{table}</div>"""

def _dl_name(url: str) -> str: return unquote(PurePosixPath(urlsplit(url).path).name)

async def _h_dl(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin downloads onto machines.", True), "cv-msg")
    url, name = str(payload.get("url") or "").strip(), str(payload.get("name") or "").strip() or _dl_name(str(payload.get("url") or "").strip())
    if not (url and payload.get("pid")): return imr.oob(C._note("Give the address of the file and the machine.", True), "cv-msg")
    try: await C.PROV.manage(_p(payload["pid"]), "PUT", "download", name, {"url": url, **{k: str(payload.get(k) or "").strip() for k in ("location", "folder", "token") if str(payload.get(k) or "").strip()}})
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), "cv-msg")
    return _both(imr, C._note(f"Downloading {name}: its progress shows below."), await downloads_html(payload["face"]))

async def _h_dl_rm(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin deletes downloads.", True), "cv-msg")
    p, said = _p(payload["pid"]), []
    try:
        names = [d["name"] for d in (await C.PROV.manage(p, "GET", "download"))["assets"] if not d.get("live") and (d["status"] in ("here", "the file is gone from its place") or payload.get("all_ended"))] if payload.get("done") else [payload["name"]]
        for n in names:
            await C.PROV.manage(p, "DELETE", "download", n, query="?confirm=1" + ("&forget=1" if payload.get("forget") or payload.get("done") else ""))
            said.append(n)
    except C.PROV.ProviderError as e: return _both(imr, C._note(str(e), True), await downloads_html(payload["face"]))
    how = "Forgot (files kept)" if payload.get("forget") or payload.get("done") else "Deleted the file of"
    return _both(imr, C._note(f"""{how}: {", ".join(said) or "nothing to forget"}."""), await downloads_html(payload["face"]))

def _both(imr, note: str, dl: str):
    imr.oob(note, "cv-msg")
    return imr.oob(dl, "cv-dl", swap="outerHTML")

def _naming_form(face_id: str, rules: dict) -> str:
    shown = json.dumps({k: v for k, v in rules.items() if k != "_doc"}, indent=1)
    return f"""<details class="sec"><summary class="cv-dim">Advanced: how models are named</summary><form id="cv-naming-f" onsubmit="return false"><textarea name="rules" class="module-select mono" rows="10" style="width:100%">{C._esc(shown)}</textarea>{C._btn("Save the naming rules", "res_naming", face=face_id, include="#cv-naming-f")}</form></details>"""

async def _h_naming(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes the naming rules.", True), "cv-msg")
    try: rules = json.loads(payload.get("rules") or "{}")
    except json.JSONDecodeError as e: return imr.oob(C._note(f"Not saved: not JSON ({e}).", True), "cv-msg")
    if not isinstance(rules, dict): return imr.oob(C._note("Not saved: expected JSON object.", True), "cv-msg")
    if bad := [k for k in rules if k not in C.AV.resources.naming()]: return imr.oob(C._note(f"""Not saved: unknown keys {", ".join(bad)}.""", True), "cv-msg")
    C.AV.resources.set_naming(rules)
    C._changed(imr, "models")
    return imr.oob(C._note("Naming rules saved."), "cv-msg")

