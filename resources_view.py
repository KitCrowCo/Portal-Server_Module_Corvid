"""resources_view.py - Asio's view of the resources (Aviary's resources.py): every machine's parts and the path to it, every distinct model with where its copies are, and each figure as stated beside measured. Tests run from here (the characterizer) and fill the measured side.
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""
import asyncio

C = None
TESTS = {}   # provider id -> {"running": bool, "notes": [...], "result": {...}}: what a test started from this page is doing

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_res_sync": [_h_sync], "corvid_res_test": [_h_test]})

# --- Figures as text ---

def _num(v, unit: str = "") -> str: return "-" if v is None else f"""{v:,.1f}{" " + unit if unit else ""}""" if isinstance(v, float) else f"""{v:,}{" " + unit if unit else ""}"""

def _fig(f: dict, unit: str = "") -> str:
    """One figure: what it was measured to be (how many tests, how sure), beside what it says it is."""
    if not f: return '<span class="cv-dim">-</span>'
    st, me = f.get("stated"), f.get("measured")
    meas = f"""<b>{_num(me, unit)}</b> <span class="cv-dim" title="{f["n"]} test(s); confidence {f["conf"]}">({f["n"]})</span>""" if me is not None else ""
    said = f"""<span class="cv-dim" title="{C._esc(f.get("source") or "")}">says {_num(st, unit)}</span>""" if st is not None else ""
    return f"""{meas} {said}""".strip()

# --- Panel ---

async def p_resources(c) -> str:
    R, admin = C.AV.resources, C._admin(c.request)
    if not R.groups(): await R.sync()
    figs, provs = R.figures(prefix=True), {p["id"]: p for p in C.AV.lib.list("provider")}
    machines = [g for g in R.groups() if g["kind"] == "machine"]
    def mline(g):
        gid, parts = g["id"], R.parts(g["id"])
        cpu, ram = figs.get(f"{gid}/cpu", {}), figs.get(f"{gid}/ram", {})
        store = " | ".join(f"""{C._esc(p["name"])} {_num(p["attrs"].get("free_gb"))}/{_num(p["attrs"].get("total_gb"))} GB""" for p in parts if p["kind"] == "storage" and p["name"] in ("models", "image_models", "audio_models", "knowledge", "vault"))
        link = figs.get(f"portal~{gid}", {})
        t = TESTS.get(gid, {})
        test = f"""<span class="cv-dim">{C._esc(t["notes"][-1] if t.get("notes") else "testing ...")}</span>""" if t.get("running") else C._btn("Test", "res_test", "ui-btn cv-small", face=c.face["id"], pid=gid, title="Measures the machine (processor, memory, disk), the path to it, and each chat model on it. Models load one after another; work running there waits its turn.") if admin and gid in provs else ""
        return f"""<tr><td><b>{C._esc(g["name"])}</b></td><td>{_fig(cpu.get("threads"))}</td><td>{_fig(cpu.get("cpu_mb_s_all"), "MB/s")}</td><td>{_fig(ram.get("total_gb"), "GB")}</td><td>{_fig(ram.get("mem_gb_s"), "GB/s")}</td><td>{_fig(figs.get(f"{gid}/storage/models", {}).get("disk_read_gb_s"), "GB/s")}</td><td>{_fig(link.get("to_mb_s"), "MB/s")} / {_fig(link.get("from_mb_s"), "MB/s")}</td><td class="cv-dim">{store}</td><td>{test}</td></tr>"""
    head = """<tr><th>machine</th><th>threads</th><th>processor</th><th>memory</th><th>memory rate</th><th>disk read (models)</th><th>path from / to this portal</th><th>storage free / total</th><th></th></tr>"""
    ms = R.models()
    def speed(m, g):
        f = figs.get(f"""{m["id"]}@{g["id"]}""", {}).get("decode_tps")
        if f and f.get("measured") is not None: return _fig(f, "t/s")
        e = R.estimate(m["id"], g["id"])
        return f"""<span class="cv-dim" title="estimate from {C._esc(e.get("from", ""))}">~{_num(e["decode_tps"])}</span>""" if e else '<span class="cv-dim">-</span>'
    def mrow(m):
        fx, here = m["facts"], {cp["grp"] for cp in m["copies"]}
        names = ", ".join(sorted({cp["name"] for cp in m["copies"]}))
        kv = figs.get(m["id"], {}).get("kv_bytes_per_token_f16", {})
        cells = "".join(f"""<td{' class="cv-dim"' if g["id"] not in here else ""} title="{"a copy is here" if g["id"] in here else "no copy here: it would be carried first"}">{speed(m, g)}</td>""" for g in machines)
        return f"""<tr><td class="mono">{C._esc(names)}</td><td>{C._esc(str(fx.get("general.architecture") or "-"))}</td><td>{_num(fx.get("params_b"), "B")}{f' <span class="cv-dim">{fx["experts_used"]}/{fx["experts"]} experts</span>' if fx.get("experts") else ""}</td><td>{_num(fx.get("bpw"))}</td><td>{_num(round(m["size"] / 1e9, 1), "GB")}</td><td>{_fig(kv, "B") if kv else "-"}</td><td>{_num(fx.get("context_length"))}</td>{cells}</tr>"""
    mhead = f"""<tr><th>model (names it has)</th><th>architecture</th><th>parameters</th><th>bits/weight</th><th>size</th><th title="computed from the header for an f16 cache; to be verified by test">KV per token</th><th>trained context</th>{"".join(f'<th>{C._esc(g["name"])} t/s</th>' for g in machines)}</tr>"""
    poll = f"""<div id="cv-res-tests" hx-get="{C._P}/res_tests" hx-trigger="load, every 3s" hx-swap="innerHTML"></div>""" if TESTS else ""
    top = f"""<div class="row">{C._btn("Read the machines again", "res_sync", face=c.face["id"], title="Asks every machine for its parts, places and models. Measurements are kept.")}<span class="grow"></span></div>"""
    return f"""{poll}{top}{C._dim("Bold: measured (number of tests). Grey 'says': what it reports or what follows from its labels. ~: an estimate from what was measured elsewhere. A test replaces nothing: each one is added to the figures.")}
               <div class="scroll-pane"><table class="cv-tbl">{head}{"".join(mline(g) for g in machines) or '<tr><td colspan="9" class="cv-dim">no machine yet</td></tr>'}</table></div>
               <b>Models</b> <span class="cv-dim">one row per distinct file, under every name it has; a column per machine: decode speed there</span>
               <div class="scroll-pane"><table class="cv-tbl">{mhead}{"".join(mrow(m) for m in ms) or '<tr><td class="cv-dim">no models listed</td></tr>'}</table></div>"""

def tests_html() -> str:
    """What the tests started from this page are doing, or what they ended with."""
    rows = "".join(f"""<div class="row"><b>{C._esc(pid)}</b><span class="grow cv-dim">{C._esc(" | ".join(t["notes"][-3:]))}</span><span class="chip {"cv-mid" if t["running"] else "cv-ok"}">{"testing" if t["running"] else "done: read again to see the figures"}</span></div>""" for pid, t in TESTS.items())
    return rows

# --- Handlers ---

async def _h_sync(request, payload, imr):
    got = await C.AV.resources.sync()
    bad = [f"""{r["group"]}: {r["error"]}""" for r in got if r.get("error")]
    return await C._refresh(request, imr, payload["face"], C._note("Read again." + (" Not reached: " + "; ".join(bad) if bad else ""), bool(bad)))

async def _h_test(request, payload, imr):
    """A machine's tests started in the background; the page follows them."""
    if not C._admin(request): return imr.oob(C._note("Only a portal admin starts tests: they load models on the machine.", True), "cv-msg")
    p, R = C.AV.lib.get("provider", payload["pid"]), C.AV.resources
    models = [(cp["name"], m["id"]) for m in R.models() for cp in m["copies"] if cp["grp"] == p["id"] and "chat" in m["facts"].get("capabilities", []) and not cp["location"]]
    TESTS[p["id"]] = t = {"running": True, "notes": [f"testing: the machine, the path, {len(models)} model(s)"]}
    async def go():
        try: t["result"] = await R.characterize(p, models, t["notes"].append)
        except C.PROV.ProviderError as e: t["notes"].append(f"stopped: {e}")
        t["running"] = False
    asyncio.create_task(go())
    return await C._refresh(request, imr, payload["face"], C._note(f"""Testing {C._esc(p.get("name") or p["id"])}: this page follows it."""))
