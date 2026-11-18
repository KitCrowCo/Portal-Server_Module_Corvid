"""flow_view.py - a pipeline drawn from its data alone: no editor, no stored positions.
Order comes only from what each step needs and what each gives (the engine's own rule); waves are worked out here for the picture and never stored.
A step that is itself a pipeline is drawn as one node and can be opened beneath. The same picture colours a run's steps by where they stand.
Drawn as SVG in relative units (viewBox), so it scales to the panel on a phone or a desktop; two arrangements: down (waves as rows) and across (waves as columns)."""
import json

C = None   # corvid.py's live view, given to init
SEL: dict = {}   # user -> pipeline id shown on the picture panel
LAYOUT: dict = {}   # user -> "down" | "across"
W, H, GX, GY, ROW = 190, 50, 26, 46, 2   # node size and gaps in picture units; ROW: nodes side by side in one row of the down arrangement before it wraps (two keep the text readable at phone width)
FILL = {"done": "#00ffa222", "running": "#ffcc0033", "next": "#ffcc0018", "unreached": "#88888818", "failed": "#ff6b6b33", "held": "#ff6b6b33"}
EDGE = {"done": "#00ffa2", "running": "#ffcc00"}

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_flow_pick": [_h_pick], "corvid_flow_layout": [_h_layout]})

# --- The plan as a graph ---

def waves(plan: dict) -> dict:
    """{step id: wave}: 0 for a step that needs nothing another step gives, else one more than the latest step that gives what it needs. A step caught in a loop of needs is put at the wave its loop was entered from."""
    steps = {s["id"]: s for s in plan.get("steps", [])}
    giver = {g: s["id"] for s in steps.values() for g in s.get("gives", [])}
    out, seen = {}, set()
    def wave(sid):
        if sid in out: return out[sid]
        if sid in seen: return 0
        seen.add(sid)
        out[sid] = 1 + max((wave(giver[n]) for n in steps[sid].get("needs", []) if n in giver and giver[n] != sid), default=-1)
        return out[sid]
    for sid in steps: wave(sid)
    return out

def links(plan: dict) -> dict:
    """{(from, to): [keys]}: what passes between steps; "" as from is the pipeline's own inputs (its params and data)."""
    giver, start, out = {g: s["id"] for s in plan.get("steps", []) for g in s.get("gives", [])}, set(plan.get("params") or {}) | set(plan.get("data") or {}), {}
    for s in plan.get("steps", []):
        for n in s.get("needs", []):
            if n in giver and giver[n] != s["id"]: out.setdefault((giver[n], s["id"]), []).append(n)
            elif n in start: out.setdefault(("", s["id"]), []).append(n)
    return out

def _what(s: dict) -> str:
    """A step's second line: what kind of work it is (its role and capability, the pipeline it runs, or its type)."""
    cfg = s.get("config") or {}
    if s["type"] == "capability": return f"""{cfg.get("role", "")} - {cfg.get("capability", "")}"""
    if s["type"] == "pipeline": return f"""pipeline{" for each " + str(cfg["each"]) if cfg.get("each") else ""}"""
    if s["type"] == "turns": return f"""turns: {", ".join(str(x.get("role")) for x in [*(cfg.get("speakers") or []), *([cfg["judge"]] if cfg.get("judge") else [])])}"""   # who takes turns, the judge last
    return s["type"]

def sub_plan(s: dict) -> dict:
    """The plan a pipeline step runs: written inside it, or named from the library."""
    p = (s.get("config") or {}).get("plan")
    return p if isinstance(p, dict) else C.AV.lib.get("pipeline", p) if isinstance(p, str) and C.AV.lib.has("pipeline", p) else {}

# --- Drawing ---

def svg(plan: dict, states: dict = None, layout: str = "down") -> str:
    """The picture: an inputs node, then each wave of steps; lines carry the keys passed (named on hover). states: {step id: "done" | "running" | ...} to colour a run."""
    states, wv = states or {}, waves(plan)
    order = sorted(plan.get("steps", []), key=lambda s: (wv[s["id"]], plan["steps"].index(s)))
    rows = [[s for s in order if wv[s["id"]] == w] for w in sorted(set(wv.values()))]
    pos, y = {"": (0, 0)}, H + GY
    if layout == "across":
        for col, row in enumerate(rows):
            for i, s in enumerate(row): pos[s["id"]] = ((col + 1) * (W + GX), i * (H + GY // 2))
        pos[""] = (0, 0)
    else:
        for row in rows:
            for i in range(0, len(row), ROW):
                for j, s in enumerate(row[i:i + ROW]): pos[s["id"]] = (j * (W + GX), y)
                y += H + GY // 2
            y += GY // 2
    vw, vh = max(x for x, _ in pos.values()) + W + 4, max(y for _, y in pos.values()) + H + 4
    def edge(a, b, keys):
        (x1, y1), (x2, y2) = pos[a], pos[b]
        p = f"M{x1 + W} {y1 + H / 2} C{x1 + W + GX} {y1 + H / 2} {x2 - GX} {y2 + H / 2} {x2} {y2 + H / 2}" if layout == "across" else f"M{x1 + W / 2} {y1 + H} C{x1 + W / 2} {y1 + H + GY / 2} {x2 + W / 2} {y2 - GY / 2} {x2 + W / 2} {y2}"
        faint = ' stroke-dasharray="2 4" opacity=".35"' if a == "" else ""   # what a run is given reaches many steps: drawn faint so the steps' own links stay readable
        return f"""<path d="{p}" fill="none" stroke="{EDGE.get(states.get(a), "var(--border)")}" stroke-width="1.5"{faint} marker-end="url(#cv-fl-arrow)"><title>{C._esc(", ".join(keys))}</title></path>"""
    def node(s):
        x, y = pos[s["id"]]
        sub = "pipeline" == s["type"]
        tip = f"""{s["id"]} ({s["type"]})\nneeds: {", ".join(s.get("needs", [])) or "-"}\ngives: {", ".join(s.get("gives", [])) or "-"}""" + (f"""\nstate: {states[s["id"]]}""" if s["id"] in states else "")
        return f"""<g><title>{C._esc(tip)}</title><rect x="{x}" y="{y}" width="{W}" height="{H}" rx="7" fill="{FILL.get(states.get(s["id"]), "var(--bg_panel)")}" stroke="{"var(--accent)" if sub else "var(--border)"}" stroke-dasharray="{"5 3" if sub else "none"}"/><text x="{x + 10}" y="{y + 20}" font-size="14" fill="var(--text)">{"&#x25B8; " if sub else ""}{C._esc(s["id"][:24])}</text><text x="{x + 10}" y="{y + 38}" font-size="11" fill="var(--text_muted)">{C._esc(_what(s)[:30])}</text></g>"""
    ins = f"""<g><title>{C._esc("inputs: " + ", ".join(list(plan.get("params") or {}) + list(plan.get("data") or {})))}</title><rect x="0" y="0" width="{W}" height="{H}" rx="7" fill="none" stroke="var(--text_muted)"/><text x="10" y="20" font-size="14" fill="var(--text)">inputs</text><text x="10" y="38" font-size="11" fill="var(--text_muted)">{len(plan.get("params") or {})} given to a run</text></g>"""
    return f"""<svg viewBox="-2 -2 {vw} {vh}" style="width:100%;max-width:{vw / 16:.1f}rem;height:auto;font-family:var(--font-main)" role="img" aria-label="{C._esc(plan.get("name") or plan.get("id", "pipeline"))}"><defs><marker id="cv-fl-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--text_muted)"/></marker></defs>{"".join(edge(a, b, k) for (a, b), k in links(plan).items())}{ins}{"".join(node(s) for s in order)}</svg>"""

def picture(plan: dict, states: dict = None, layout: str = "down", runs_of=None, depth: int = 0) -> str:
    """The picture with each step that is a pipeline openable beneath it, as deep as they go. runs_of: fn(step id) -> states of that step's own run, when a run is shown."""
    subs = [s for s in plan.get("steps", []) if s["type"] == "pipeline" and sub_plan(s)]
    inner = "".join(f"""<details class="cv-fl-sub" style="margin:.3rem 0 .3rem {min(depth + 1, 3) * .6}rem"><summary class="cv-dim">inside <b>{C._esc(s["id"])}</b>: {C._esc(sub_plan(s).get("name") or "")}</summary>{picture(sub_plan(s), runs_of(s["id"]) if runs_of else None, layout, None, depth + 1)}</details>""" for s in subs) if depth < 6 else ""
    return f"""<div class="scroll-pane" style="overflow-x:auto">{svg(plan, states, layout)}</div>{inner}"""

def legend(states: bool) -> str: return C._dim("A box is a step, a line what it passes on (hover for the keys), dashed: a step that runs a pipeline of its own. Order comes only from what each step needs." + (" Green: done, yellow: working or next, red: failed or held, grey: not reached." if states else ""))

# --- Panel and intents ---

async def p_flow(c) -> str:
    """Any pipeline of the library as a picture, picked here; a face may fix the pipeline ("pipeline" in its spec)."""
    me, pls = C._user(c.request), sorted(C.AV.lib.list("pipeline"), key=lambda p: (p.get("group", ""), p.get("name") or p["id"]))
    pid = c.spec.get("pipeline") or SEL.get(me) or (pls[0]["id"] if pls else "")
    if not pid or not C.AV.lib.has("pipeline", pid): return C._dim("No pipeline in the library yet.")
    lay = LAYOUT.get(me, "down")
    pick = "" if c.spec.get("pipeline") else f"""<select class="module-select grow" name="pid" hx-post="/im/in" hx-vals='{json.dumps({"type": "corvid_flow_pick", "face": c.face["id"]})}' hx-trigger="change" hx-swap="none">{"".join(f'<option value="{C._esc(p["id"])}"{" selected" if p["id"] == pid else ""}>{C._esc((p.get("group") + ": " if p.get("group") else "") + (p.get("name") or p["id"]))}</option>' for p in pls)}</select>"""
    lays = "".join(C._btn(n, "flow_layout", "ui-btn cv-small" + (" cv-on" if lay == k else ""), face=c.face["id"], layout=k) for k, n in (("down", "Down"), ("across", "Across")))
    pl = C.AV.lib.get("pipeline", pid)
    return f"""<div class="row" style="flex-wrap:wrap">{pick}{lays}</div>{C._dim(pl.get("objective", ""))}{legend(False)}{picture(pl, None, lay)}"""

def run_picture(request, r) -> str:
    """A run's pipeline as a picture coloured by where each step stands; a step's own sub-run colours what is inside it."""
    sub = lambda sid: next((C._step_states(c) for c in sorted(C.AV.director.runs.values(), key=lambda c: c.meta["created"]) if c.meta.get("parent") == r.id and (c.id == f"{r.id}~{sid}" or c.id.startswith(f"{r.id}~{sid}~"))), None)   # a step's sub-run is <run>~<step>, or <run>~<step>~<n> for each item: the first is shown
    return f"""<details open><summary class="cv-dim">Picture</summary>{legend(True)}{picture(r.plan, C._step_states(r), LAYOUT.get(C._user(request), "down"), sub)}</details>"""

async def _h_pick(request, payload, imr):
    SEL[C._user(request)] = payload.get("pid", "")
    return await C._refresh(request, imr, payload["face"])

async def _h_layout(request, payload, imr):
    LAYOUT[C._user(request)] = "across" if payload.get("layout") == "across" else "down"
    return await C._refresh(request, imr, payload["face"])
