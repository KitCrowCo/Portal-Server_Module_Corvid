"""figures.py - Corvid's panels over what runs measured, beside corvid.py: a chart of one figure against another (chart) and what was used, by machine and asset (usage). The rows come from Aviary's measurement store (AV.measure, filled from the run folders); the charts are the portal's (BI.Charts).
Nothing here knows what a figure means: the names offered are those the runs have. A person who is not an admin sees only the runs they started.
C is a live view of corvid.py's globals, set when Corvid starts."""
import time

C = None
WHEN = "t"   # the x choice that is not a figure: when the work ended
SINCE = {"day": 86400, "week": 7 * 86400, "month": 30 * 86400, "all": 0}

def _owner(request) -> str: return "" if C._admin(request) else C._user(request)   # whose runs a person sees: an admin everyone's, anyone else their own
def _opts(pairs: list, cur: str) -> str: return "".join(f"""<option value="{C._esc(v)}"{" selected" if str(v) == str(cur) else ""}>{C._esc(label)}</option>""" for v, label in pairs)

# --- Panel: chart ---

async def p_chart(c) -> str:
    """One figure against another, from every run of a plan (and the runs its steps made). The panel's data gives the first choice ("plan", "x", "y", "by", "split", "logx", "logy"); what is chosen on the page is kept by the face's tab (ch_*)."""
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

# --- Panel: usage ---

async def p_usage(c) -> str:
    """What was used since a time, per machine, asset and capability: how often, how long, how much failed, and the provider's own figures summed. The panel's data: "since" (day, week, month, all) as the first choice; the tab keeps what is chosen (us_since)."""
    since = c.tab.get("us_since") or c.spec.get("since", "week")
    rows = C.AV.measure.usage(time.time() - SINCE[since] if SINCE[since] else 0, owner=_owner(c.request))
    pick = "".join(f"""<span class="chip cv-link{" cv-on" if k == since else ""}" {C._act("open_tab", id=c.host, us_since=k)}>{k}</span>""" for k in SINCE)
    if not rows: return f"""<div class="row">{pick}</div>{C._dim("Nothing used in this time.")}"""
    def figs(r): return ", ".join(f"""{n} {f["sum"]:.4g}""" for n, f in sorted(r["figures"].items()) if n.endswith("_n")) or "-"
    table = "".join(f"""<tr><td>{C._esc(r["provider"])}</td><td class="mono">{C._esc(r["asset"]) or "-"}</td><td>{C._esc(r["capability"])}</td><td>{r["n"]}</td><td>{r["seconds"] or 0:.1f}</td><td>{r["failed"] or ""}</td><td class="cv-dim">{C._esc(figs(r))}</td></tr>""" for r in rows)
    bars = C.BI.Charts.bars([(f"""{r["asset"] or r["capability"]} @ {r["provider"]}""", round(r["seconds"] or 0, 1), f"""{r["n"]} times, {r["seconds"] or 0:.1f} s""") for r in rows[:12]], unit=" s")
    return f"""<div class="row">{pick}</div>{bars}<table class="cv-tbl"><tr><th>machine</th><th>asset</th><th>capability</th><th>times</th><th>seconds</th><th>failed</th><th>counts (sum)</th></tr>{table}</table>"""

async def _h_measure_rebuild(request, payload, imr):
    """The measurement store read again from every run folder there is (admin). Rows of runs removed since are kept."""
    if not C._admin(request): return imr.oob(C._note("Only a portal admin reads the store again.", True), "cv-msg")
    n = C.AV.measure.rebuild()
    return await C._refresh(request, imr, payload["face"], C._note(f"Read {n} runs again from their folders."))

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_measure_rebuild": [_h_measure_rebuild]})
