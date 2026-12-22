"""flow_view.py - Designer sDAG Pipeline Builder, Swappable Built-in/Custom Manager, Placement Visualizer & Function Tester.

Capabilities:
- Pipeline lifecycle: Create new pipeline, Clone any pipeline as a custom variant, Edit pipeline metadata/roles/params, Remove custom pipeline.
- Swappable Built-ins: Built-in (shipped) pipelines stay intact. Customizing a built-in saves to `mine/`, and `Use Built-in` stashes your custom copy safely under `<data>/designer_stashed/<pid>.json` so you can toggle Built-in <-> Custom at any time with zero loss.
- Node/Step editing: Add, Remove, and Edit nodes with clear Type (including `sub` nested sDAG and `pipeline`), Keys In (`needs` with live provenance + red missing/external flags), Keys Out (`gives`), and first-class Sub-Pipeline picker + Stub creator (`in`/`out`/`roles` wiring).
- Dry-Run Placement & Structural Check (`Visualize & Test`): runs `plan.check`, detects unreached steps, missing/open-ended inputs, and calls live `ROLES.place()` for every role to color-code nodes on the SVG and show exact placement/shortfalls.
- Function Test (`Run Pipeline`): starts a live test run directly from Designer."""
import json, re, time
from pathlib import Path

C = None
SEL: dict = {}      # (user, face) -> pipeline id
STEP: dict = {}     # (user, face) -> (pipeline id, path | "@inputs" | "@meta" | "@run")
DRAFT: dict = {}    # (user, face) -> {"path", "fields", "error"}
LAYOUT: dict = {}   # user -> "down" | "across"
VIS: dict = {}      # (user, face, pid) -> dry-run diagnostic & placement report

W, H, GX, GY, ROW = 196, 54, 26, 46, 2
FILL = {
    "done": "#00ffa222", "ok": "#00ffa222",
    "running": "#ffcc0033", "next": "#ffcc0018", "warn": "#ffcc002b",
    "unreached": "#88888822", "failed": "#ff6b6b33", "held": "#ff6b6b33", "bad": "#ff6b6b33",
}
EDGE = {"done": "#00ffa2", "ok": "#00ffa2", "running": "#ffcc00", "warn": "#ffcc00", "bad": "#ff6b6b"}

def init(c):
    global C
    C = c
    C.IM.scripts.update({
        "corvid_flow_pick": [_h_pick],
        "corvid_flow_layout": [_h_layout],
        "corvid_flow_step": [_h_step],
        "corvid_flow_save": [_h_save],
        "corvid_flow_add": [_h_add],
        "corvid_flow_drop": [_h_drop],
        "corvid_flow_revert": [_h_revert],
        "corvid_flow_swap": [_h_swap],
        "corvid_flow_new": [_h_new],
        "corvid_flow_clone": [_h_clone],
        "corvid_flow_delete": [_h_delete],
        "corvid_flow_meta_save": [_h_meta_save],
        "corvid_flow_stub": [_h_stub],
        "corvid_flow_visualize": [_h_visualize],
        "corvid_flow_run": [_h_run_test],
    })

def _stash_dir() -> Path:
    d = C.DATA / "designer_stashed"
    d.mkdir(parents=True, exist_ok=True)
    return d

def _stash_path(pid: str) -> Path: return _stash_dir() / f"{pid}.json"
def _has_shipped(pid: str) -> bool: return any((r / "pipeline" / f"{pid}.json").exists() for r in C.AV.lib.shipped)
def _has_stashed(pid: str) -> bool: return _stash_path(pid).exists()

# --- Graph & Sub-Pipeline Inspection ---

def sub_plan(s: dict) -> dict:
    """The plan a `sub` or `pipeline` step runs: inline dict or named library pipeline."""
    if s.get("type") == "sub":
        p = s.get("plan") or s.get("pipeline") or (s.get("config") or {}).get("plan") or (s.get("config") or {}).get("pipeline")
    else:
        p = (s.get("config") or {}).get("plan") or (s.get("config") or {}).get("pipeline")
    return p if isinstance(p, dict) else C.AV.lib.get("pipeline", p) if isinstance(p, str) and C.AV.lib.has("pipeline", p) else {}

def _step_needs(s: dict) -> list:
    if s.get("type") == "sub":
        ins = s.get("in") or (s.get("config") or {}).get("in") or {}
        return list(dict.fromkeys([*(s.get("needs") or []), *(str(v) for v in ins.values() if v)]))
    return list(s.get("needs") or [])

def _step_gives(s: dict) -> list:
    if s.get("type") == "sub":
        outs = s.get("out") or (s.get("config") or {}).get("out") or {}
        return list(dict.fromkeys([*(s.get("gives") or []), *(str(k) for k in outs.keys() if k)]))
    return list(s.get("gives") or [])

def waves(plan: dict) -> dict:
    steps = {s["id"]: s for s in plan.get("steps", [])}
    giver = {g: s["id"] for s in steps.values() for g in _step_gives(s)}
    out, seen = {}, set()
    def wave(sid):
        if sid in out: return out[sid]
        if sid in seen: return 0
        seen.add(sid)
        out[sid] = 1 + max((wave(giver[n]) for n in _step_needs(steps[sid]) if n in giver and giver[n] != sid), default=-1)
        return out[sid]
    for sid in steps: wave(sid)
    return out

def links(plan: dict) -> dict:
    giver = {g: s["id"] for s in plan.get("steps", []) for g in _step_gives(s)}
    start = set(plan.get("params") or {}) | set(plan.get("data") or {})
    out = {}
    for s in plan.get("steps", []):
        for n in _step_needs(s):
            if n in giver and giver[n] != s["id"]: out.setdefault((giver[n], s["id"]), []).append(n)
            elif n in start: out.setdefault(("", s["id"]), []).append(n)
    return out

def _what(s: dict) -> str:
    cfg = s.get("config") or {}
    t = s.get("type", "")
    if t == "capability": return f"""{cfg.get("role", "")} - {cfg.get("capability", "")}"""
    if t == "sub":
        ref = s.get("pipeline") or cfg.get("pipeline") or (s.get("plan") or {}).get("name") or "inline"
        return f"sub: {ref}"
    if t == "pipeline": return f"""pipeline{" for each " + str(cfg["each"]) if cfg.get("each") else ""}"""
    if t == "agent": return f"""agent ({cfg.get("role", "main")}, {cfg.get("mode", "task")})"""
    if t == "turns": return f"""turns: {", ".join(str(x.get("role")) for x in [*(cfg.get("speakers") or []), *([cfg["judge"]] if cfg.get("judge") else [])])}"""
    return t

def _diagnose_structure(plan: dict) -> dict:
    """Static DAG analysis: missing/external needs, unreached steps, unused outputs, and check() errors."""
    giver = {g: s["id"] for s in plan.get("steps", []) for g in _step_gives(s)}
    params = plan.get("params") or {}
    start = set(params) | set(plan.get("data") or {})
    missing_by_step, open_params, check_err = {}, [], ""
    for k, v in params.items():
        if isinstance(v, dict) and "default" not in v and not v.get("internal"):
            open_params.append(k)
    for s in plan.get("steps", []):
        miss = [n for n in _step_needs(s) if n not in giver and n not in start]
        if miss: missing_by_step[s["id"]] = miss
    try:
        expanded = C.AVP.expand(plan, resolve=lambda pid: C.AV.lib.get("pipeline", pid) if C.AV.lib.has("pipeline", pid) else {}) if hasattr(C.AVP, "expand") else plan
        C.AVP.check(expanded, C.AV.types)
        unreached = sorted(C.AVP.unreached(expanded, C.AVP.given(expanded)))
    except Exception as e:
        check_err, unreached = str(e), []
    return {"missing_by_step": missing_by_step, "open_params": open_params, "unreached": unreached, "check_err": check_err}

# --- Drawing ---

def svg(plan: dict, states: dict = None, layout: str = "down", act=None, chosen: str = "") -> str:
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
    vw, vh = max(x for x, _ in pos.values()) + W + 6, max(y for _, y in pos.values()) + H + 6
    def edge(a, b, keys):
        (x1, y1), (x2, y2) = pos[a], pos[b]
        p = f"M{x1 + W} {y1 + H / 2} C{x1 + W + GX} {y1 + H / 2} {x2 - GX} {y2 + H / 2} {x2} {y2 + H / 2}" if layout == "across" else f"M{x1 + W / 2} {y1 + H} C{x1 + W / 2} {y1 + H + GY / 2} {x2 + W / 2} {y2 - GY / 2} {x2 + W / 2} {y2}"
        faint = ' stroke-dasharray="2 4" opacity=".35"' if a == "" else ""
        return f"""<path d="{p}" fill="none" stroke="{EDGE.get(states.get(a), "var(--border)")}" stroke-width="1.5"{faint} marker-end="url(#cv-fl-arrow)"><title>{C._esc(", ".join(keys))}</title></path>"""
    def node(s):
        x, y = pos[s["id"]]
        sub = s.get("type") in ("pipeline", "sub")
        tip = f"""{s["id"]} ({s["type"]})\nneeds: {", ".join(_step_needs(s)) or "-"}\ngives: {", ".join(_step_gives(s)) or "-"}""" + (f"""\nstatus: {states[s["id"]]}""" if s["id"] in states else "")
        on = s["id"] == chosen
        st_k = states.get(s["id"])
        stroke = "var(--accent)" if on else (EDGE.get(st_k) or ("var(--accent)" if sub else "var(--border)"))
        return f"""<g {act(s["id"]) if act else ""} style="{"cursor:pointer" if act else ""}"><title>{C._esc(tip)}</title><rect x="{x}" y="{y}" width="{W}" height="{H}" rx="7" fill="var(--bg_panel)"/><rect x="{x}" y="{y}" width="{W}" height="{H}" rx="7" fill="{FILL.get(st_k, "var(--bg_panel)")}" stroke="{stroke}" stroke-width="{3 if on else 1.5 if st_k else 1}" stroke-dasharray="{"5 3" if sub and not on else "none"}"/><text x="{x + 10}" y="{y + 20}" font-size="13" fill="var(--text)">{"&#x25B8; " if sub else ""}{C._esc(s["id"][:24])}</text><text x="{x + 10}" y="{y + 39}" font-size="11" fill="var(--text_muted)">{C._esc(_what(s)[:30])}</text></g>"""
    ins = f"""<g {act("@inputs") if act else ""} style="{"cursor:pointer" if act else ""}"><title>{C._esc("inputs: " + ", ".join(list(plan.get("params") or {}) + list(plan.get("data") or {})))}</title><rect x="0" y="0" width="{W}" height="{H}" rx="7" fill="var(--bg_panel)" stroke="{"var(--accent)" if chosen == "@inputs" else "var(--text_muted)"}" stroke-width="{3 if chosen == "@inputs" else 1}"/><text x="10" y="20" font-size="13" fill="var(--text)">inputs &amp; roles</text><text x="10" y="39" font-size="11" fill="var(--text_muted)">{len(plan.get("params") or {})} params &middot; {len(plan.get("roles") or {})} roles</text></g>"""
    return f"""<svg viewBox="-2 -2 {vw} {vh}" style="width:100%;max-width:{vw / 16:.1f}rem;height:auto;font-family:var(--font-main)" role="img" aria-label="{C._esc(plan.get("name") or plan.get("id", "pipeline"))}"><defs><marker id="cv-fl-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--text_muted)"/></marker></defs>{"".join(edge(a, b, k) for (a, b), k in links(plan).items())}{ins}{"".join(node(s) for s in order)}</svg>"""

def picture(plan: dict, states: dict = None, layout: str = "down", runs_of=None, depth: int = 0, act=None, chosen: str = "") -> str:
    subs = [s for s in plan.get("steps", []) if s.get("type") in ("pipeline", "sub") and sub_plan(s)]
    def inside(s):
        mine = chosen.split("/", 1)[1] if chosen.startswith(s["id"] + "/") else ""
        sp = sub_plan(s)
        return f"""<details class="cv-fl-sub" style="margin:.3rem 0 .3rem {min(depth + 1, 3) * .6}rem"{" open" if mine else ""}><summary class="cv-dim">sub-pipeline inside <b>{C._esc(s["id"])}</b>: {C._esc(sp.get("name") or s.get("pipeline") or "")}</summary>{picture(sp, runs_of(s["id"]) if runs_of else None, layout, None, depth + 1, (lambda sid, pre=s["id"]: act(f"{pre}/{sid}")) if act else None, mine)}</details>"""
    inner = "".join(inside(s) for s in subs) if depth < 6 else ""
    return f"""<div class="scroll-pane" style="overflow-x:auto">{svg(plan, states, layout, act, chosen)}</div>{inner}"""

def legend(states: bool) -> str:
    return C._dim("Box = node (dashed = swappable sub-pipeline), arrows = keys passed (hover for names). " + ("Green = ready/placed, Yellow = open/external or wait, Red = missing key or no placement." if states else "Click any node to edit its type, keys in/out, or sub-pipeline."))

# --- Panels ---

def _pipelines(c) -> list:
    pls = C.AV.lib.list("pipeline")
    if c.face.get("under"):
        specs = [sp for v in C._views(c.face) for r in ("left", "main", "right") for sp in v.get(r, [])]
        ids = {i for sp in specs for i in [sp.get("pipeline"), *(sp.get("pipelines") or [])] if i}
        groups = {g for sp in specs for g in sp.get("groups") or []}
        pls = [p for p in pls if p["id"] in ids or p.get("group") in groups]
    return sorted(pls, key=lambda p: (p.get("group", ""), p.get("name") or p["id"]))

def _current(c, pls: list) -> str:
    me = (C._user(c.request), c.face["id"])
    return c.spec.get("pipeline") or next((p["id"] for p in pls if p["id"] == SEL.get(me)), pls[0]["id"] if pls else "")

def step_at(plan: dict, path: str):
    head, _, rest = path.partition("/")
    s = next((x for x in plan.get("steps", []) if x["id"] == head), None)
    return step_at(sub_plan(s), rest) if s and rest else s

def _act_step(face_id: str, pid: str):
    return lambda path: f"""hx-post="/im/in" hx-vals='{json.dumps({"type": "corvid_flow_step", "face": face_id, "pid": pid, "path": path})}' hx-trigger="click" hx-swap="none" """

def _list(c, pls: list, pid: str) -> str:
    lay = LAYOUT.get(C._user(c.request), "down")
    fid = c.face["id"]
    new_form = f"""<details class="list-row" style="margin-bottom:.35rem"><summary class="row"><b>+ New Pipeline</b></summary>
        <form id="cv-fl-new" onsubmit="return false" style="display:flex;flex-direction:column;gap:.25rem;margin-top:.25rem">
            <input name="new_id" class="module-select mono" placeholder="id (e.g. my_branch)" style="width:100%">
            <input name="new_name" class="module-select" placeholder="Display name" style="width:100%">
            <input name="new_group" class="module-select" placeholder="Group (e.g. conversation, tools)" value="tools" style="width:100%">
            {C._btn("Create Pipeline", "flow_new", "ui-btn cv-small", face=fid, include="#cv-fl-new")}
        </form></details>"""
    rows = ""
    for p in pls:
        orig = C.AV.lib.origin("pipeline", p["id"])
        ship = _has_shipped(p["id"])
        stashed = _has_stashed(p["id"])
        badge = '<span class="chip cv-mid" title="Custom override active (built-in preserved)">custom</span>' if (orig == "mine" and ship) else ('<span class="chip cv-ok" title="Built-in active (custom copy stashed & swappable)">built-in*</span>' if stashed else ('<span class="chip">mine</span>' if orig == "mine" else '<span class="chip cv-dim">built-in</span>'))
        rows += f"""<div class="list-row row{" cv-on" if p["id"] == pid else ""}" style="cursor:pointer;gap:.25rem" {C._act("flow_pick", face=fid, pid=p["id"])}><span class="grow">{"&#x25B8; " if p["id"] == pid else ""}{C._esc(p.get("name") or p["id"])}</span>{badge}</div>"""
    lays = "".join(C._btn(n, "flow_layout", "ui-btn cv-small" + (" cv-on" if lay == k else ""), face=fid, layout=k) for k, n in (("down", "Down"), ("across", "Across")))
    return f"""{new_form}<div class="row" style="flex-wrap:wrap;gap:.25rem;margin-bottom:.3rem"><span class="cv-dim">Arrange</span>{lays}</div>{rows or C._dim("No pipeline yet.")}{legend(False)}"""

def _vis_report_html(vis: dict) -> str:
    if not vis: return ""
    errs = "".join(f"""<div class="cv-err">{C._esc(e)}</div>""" for e in vis.get("errors") or [])
    warns = "".join(f"""<div class="cv-note">{C._esc(w)}</div>""" for w in vis.get("warnings") or [])
    prows = ""
    for rname, info in (vis.get("placement") or {}).items():
        cls = "cv-ok" if info["status"] == "ok" else ("cv-mid" if info["status"] == "warn" else "cv-bad")
        prows += f"""<tr><td class="mono">{C._esc(rname)}</td><td><span class="chip {cls}">{C._esc(info["fits"])}</span></td><td class="mono">{C._esc(info["where"])}</td><td class="cv-dim">{C._esc(info["detail"])}</td></tr>"""
    ptbl = f"""<table class="cv-tbl" style="width:100%"><tr><th>Role</th><th>Status</th><th>Placed On</th><th>Details</th></tr>{prows}</table>""" if prows else C._dim("No external model roles required (deterministic/script pipeline).")
    return f"""<div class="list-row" style="margin:.35rem 0"><b>Placement &amp; Structural Dry-Run</b>{errs}{warns}{ptbl}</div>"""

def _picture(c, pid: str) -> str:
    pl, me, fid = C.AV.lib.get("pipeline", pid), (C._user(c.request), c.face["id"]), c.face["id"]
    chosen = STEP[me][1] if STEP.get(me, ("", ""))[0] == pid else ""
    orig = C.AV.lib.origin("pipeline", pid)
    ship = _has_shipped(pid)
    stashed = _has_stashed(pid)

    # Built-in <-> Custom swap controls (never destroys custom copy!)
    swap_btns = ""
    if ship and orig == "mine":
        swap_btns = C._btn("Swap to Built-in Original", "flow_swap", "ui-btn cv-small", face=fid, pid=pid, to="shipped", title="Activates built-in original while stashing your custom copy safely")
    elif ship and stashed:
        swap_btns = C._btn("Swap to My Custom Copy", "flow_swap", "ui-btn cv-small cv-on", face=fid, pid=pid, to="custom", title="Activates your stashed custom copy over the built-in")
    del_btn = C._btn("Delete", "flow_delete", "ui-btn cv-small cv-danger", face=fid, pid=pid, confirm=f"Delete custom pipeline {pid}?") if (orig == "mine" and not ship) else ""

    toolbar = f"""<div class="row" style="flex-wrap:wrap;gap:.3rem;margin:.3rem 0">
        {C._btn("Visualize &amp; Test Placement", "flow_visualize", "ui-btn cv-small", face=fid, pid=pid, title="Dry-run DAG wiring + live cluster role placement without starting work")}
        {C._btn("Run / Function Test", "flow_step", "ui-btn cv-small", face=fid, pid=pid, path="@run", title="Open parameter runner to function-test this pipeline live")}
        {C._btn("Edit Pipeline Meta", "flow_step", "ui-btn cv-small", face=fid, pid=pid, path="@meta", title="Edit name, group, objective, roles, and params")}
        {C._btn("+ Add Node", "flow_add", "ui-btn cv-small", face=fid, pid=pid, path="", kind="expr")}
        {C._btn("+ Add Sub-Pipeline", "flow_add", "ui-btn cv-small", face=fid, pid=pid, path="", kind="sub")}
        {C._btn("Clone as Custom", "flow_clone", "ui-btn cv-small", face=fid, pid=pid, title="Creates a separate custom pipeline copy you can modify independently")}
        {swap_btns}{del_btn}
    </div>"""

    vis = VIS.get((me[0], fid, pid))
    node_states = (vis or {}).get("node_states") or {}
    # Always highlight missing-need steps structurally even before dry-run!
    if not node_states:
        diag = _diagnose_structure(pl)
        for sid in diag["missing_by_step"]: node_states[sid] = "bad"
        for sid in diag["unreached"]: node_states.setdefault(sid, "unreached")

    orig_lbl = "custom override of built-in" if (orig == "mine" and ship) else ("built-in (custom stashed)" if stashed else ("custom" if orig == "mine" else "built-in"))
    return f"""<div class="row" style="gap:.35rem;flex-wrap:wrap"><b>{C._esc(pl.get("name") or pid)}</b><span class="mono cv-dim">{C._esc(pid)}</span><span class="chip">{orig_lbl}</span></div>{C._dim(pl.get("objective", ""))}{toolbar}{_vis_report_html(vis)}{picture(pl, node_states, LAYOUT.get(me[0], "down"), act=_act_step(fid, pid), chosen=chosen)}{legend(bool(node_states))}"""

def _chips(keys) -> str: return " ".join(f"""<span class="chip mono">{C._esc(k)}</span>""" for k in keys) or C._dim("-")

def _owner_of(plan: dict, path: str):
    if "/" not in path: return plan
    s = step_at(plan, path.rsplit("/", 1)[0])
    if not s: return None
    if s.get("type") == "sub" and isinstance(s.get("plan"), dict): return s["plan"]
    return (s.get("config") or {}).get("plan") if isinstance((s.get("config") or {}).get("plan"), dict) else None

def _keys(text) -> list: return [k.strip() for k in str(text or "").replace("\n", ",").split(",") if k.strip()]

def _form(c, pid: str, path: str, s: dict, draft: dict) -> str:
    """Node editor: clear Type (incl. `sub`), Keys In (`needs`), Keys Out (`gives`), swappable sub-pipeline selector/stub builder, and settings JSON."""
    fid = c.face["id"]
    is_sub = (s.get("type") == "sub")
    sub_ref = str(s.get("pipeline") or (s.get("config") or {}).get("pipeline") or "")
    sub_in = s.get("in") or (s.get("config") or {}).get("in") or {}
    sub_out = s.get("out") or (s.get("config") or {}).get("out") or {}
    sub_roles = s.get("roles") or (s.get("config") or {}).get("roles") or {}
    f = draft.get("fields") or {
        "s_id": s["id"], "s_type": s["type"],
        "s_needs": ", ".join(_step_needs(s)), "s_gives": ", ".join(_step_gives(s)),
        "s_keep": "1" if s.get("keep") else "", "s_once": "1" if s.get("once") else "",
        "s_sub_pipe": sub_ref,
        "s_sub_in": json.dumps(sub_in, ensure_ascii=False) if sub_in else "{}",
        "s_sub_out": json.dumps(sub_out, ensure_ascii=False) if sub_out else "{}",
        "s_sub_roles": json.dumps(sub_roles, ensure_ascii=False) if sub_roles else "{}",
        "s_config": json.dumps(s.get("config") or {}, indent=1, ensure_ascii=False),
    }
    all_types = sorted({*C.AV.types, "sub"})
    types_opt = "".join(f"""<option{" selected" if k == f["s_type"] else ""}>{C._esc(k)}</option>""" for k in all_types)
    box = lambda n, label: f"""<label class="row"><input type="checkbox" name="{n}" value="1"{" checked" if f.get(n) else ""}> {label}</label>"""
    err = C._note(draft["error"], True) if draft.get("error") else ""

    sub_section = ""
    if f["s_type"] == "sub" or is_sub:
        p_opts = '<option value="">(inline stub / custom)</option>' + "".join(
            f"""<option value="{C._esc(p["id"])}"{" selected" if p["id"] == f.get("s_sub_pipe") else ""}>{C._esc(p.get("name") or p["id"])} ({C._esc(p["id"])})</option>"""
            for p in sorted(C.AV.lib.list("pipeline"), key=lambda x: (x.get("name") or x["id"]).lower()) if p["id"] != pid
        )
        sub_section = f"""<div class="list-row" style="margin:.3rem 0">
            <b>Sub-Pipeline Binding (Swappable)</b>
            <label>Target Pipeline<select class="module-select" name="s_sub_pipe" style="width:100%">{p_opts}</select></label>
            <label>Key Map In (inner: outer JSON)<input class="module-input mono" name="s_sub_in" value="{C._esc(f.get('s_sub_in', '{}'))}" style="width:100%"></label>
            <label>Key Map Out (outer: inner JSON)<input class="module-input mono" name="s_sub_out" value="{C._esc(f.get('s_sub_out', '{}'))}" style="width:100%"></label>
            <label>Role Map (inner: outer JSON)<input class="module-input mono" name="s_sub_roles" value="{C._esc(f.get('s_sub_roles', '{}'))}" style="width:100%"></label>
            {C._btn("Attach Prebuilt Stub Sub-Pipeline", "flow_stub", "ui-btn cv-small", face=fid, pid=pid, path=path, title="Creates a clean stub inline sub-pipeline matching these needs/gives")}
        </div>"""

    return f"""{err}<form id="cv-fl-edit" onsubmit="return false">
        <label>Node ID<input class="module-input mono" name="s_id" value="{C._esc(f["s_id"])}" style="width:100%"></label>
        <label>Node Type<select class="module-select" name="s_type" style="width:100%">{types_opt}</select></label>
        <label>Keys In (needs, comma-separated)<input class="module-input mono" name="s_needs" value="{C._esc(f["s_needs"])}" style="width:100%"></label>
        <label>Keys Out (gives, comma-separated)<input class="module-input mono" name="s_gives" value="{C._esc(f["s_gives"])}" style="width:100%"></label>
        <div class="row" style="flex-wrap:wrap;gap:.35rem">{box("s_keep", "kept (resumable checkpoint)")}{box("s_once", "once (confirm before rerun)")}</div>
        {sub_section}
        <label>Node Config (JSON)<textarea class="module-input mono" name="s_config" rows="10" style="width:100%">{C._esc(f["s_config"])}</textarea></label>
    </form>
    <div class="row" style="flex-wrap:wrap;gap:.25rem;margin-top:.3rem">
        {C._btn("Save Node", "flow_save", "ui-btn cv-small", include="#cv-fl-edit", face=fid, pid=pid, path=path)}
        {C._btn("+ Node After", "flow_add", "ui-btn cv-small", face=fid, pid=pid, path=path, kind="expr")}
        {C._btn("+ Sub After", "flow_add", "ui-btn cv-small", face=fid, pid=pid, path=path, kind="sub")}
        {C._btn("Remove Node", "flow_drop", "ui-btn cv-small cv-danger", confirm=f"Remove node {path}?", face=fid, pid=pid, path=path)}
    </div>"""

def _meta_form(c, pid: str, pl: dict) -> str:
    fid = c.face["id"]
    return f"""<b>Edit Pipeline Metadata, Roles &amp; Inputs</b>
        <form id="cv-fl-meta" onsubmit="return false" style="display:flex;flex-direction:column;gap:.25rem;margin-top:.3rem">
            <label>Name<input class="module-input" name="m_name" value="{C._esc(pl.get('name') or pid)}" style="width:100%"></label>
            <label>Group<input class="module-input" name="m_group" value="{C._esc(pl.get('group') or '')}" style="width:100%"></label>
            <label>Objective<textarea class="module-input" name="m_obj" rows="2" style="width:100%">{C._esc(pl.get('objective') or '')}</textarea></label>
            <label>Roles (JSON)<textarea class="module-input mono" name="m_roles" rows="5" style="width:100%">{C._esc(json.dumps(pl.get('roles') or {}, indent=1, ensure_ascii=False))}</textarea></label>
            <label>Params / Inputs (JSON)<textarea class="module-input mono" name="m_params" rows="8" style="width:100%">{C._esc(json.dumps(pl.get('params') or {}, indent=1, ensure_ascii=False))}</textarea></label>
        </form>
        <div class="row" style="margin-top:.3rem">{C._btn("Save Pipeline Meta", "flow_meta_save", "ui-btn cv-small", face=fid, pid=pid, include="#cv-fl-meta")}</div>"""

def _run_test_form(c, pid: str, pl: dict) -> str:
    fid = c.face["id"]
    rows = ""
    for k, spec in (pl.get("params") or {}).items():
        if isinstance(spec, dict) and spec.get("internal"): continue
        dval = spec.get("default", "") if isinstance(spec, dict) else ""
        sval = json.dumps(dval, ensure_ascii=False) if isinstance(dval, (dict, list)) else str(dval if dval is not None else "")
        lbl = (spec.get("label") or k) if isinstance(spec, dict) else k
        rows += f"""<label>{C._esc(lbl)} <span class="mono cv-dim">({C._esc(k)})</span><input class="module-input mono" name="rp_{C._esc(k)}" value="{C._esc(sval)}" style="width:100%"></label>"""
    return f"""<b>Function Test: Start `{C._esc(pid)}`</b>
        {C._dim("Starts a real run of this pipeline and opens its live step-by-step trace.")}
        <form id="cv-fl-run" onsubmit="return false" style="display:flex;flex-direction:column;gap:.25rem;margin-top:.3rem">{rows or C._dim("(no user-facing inputs required)")}</form>
        <div class="row" style="margin-top:.35rem">{C._btn("Start Function Test Run", "flow_run", "ui-btn", face=fid, pid=pid, include="#cv-fl-run")}</div>"""

def _step(c, pid: str) -> str:
    me, pl, fid = (C._user(c.request), c.face["id"]), C.AV.lib.get("pipeline", pid), c.face["id"]
    got, path = STEP.get(me, ("", ""))
    mine, ship = C.AV.lib.origin("pipeline", pid) == "mine", _has_shipped(pid)
    head = f"""<div class="row" style="gap:.25rem"><span class="cv-dim grow">{"custom copy" if mine else "built-in: saving creates a swappable custom copy"}</span>{C._btn("Revert to built-in", "flow_revert", "ui-btn cv-small", confirm="Revert to built-in? Your custom copy is preserved in history.", face=fid, pid=pid) if mine and ship else ""}</div>"""
    if got != pid or not path:
        return head + C._dim("Click any node in the picture to edit its type, keys in/out, or sub-pipeline, or choose Meta / Function Test above.")
    if path == "@meta": return head + _meta_form(c, pid, pl)
    if path == "@run": return head + _run_test_form(c, pid, pl)
    if path.endswith("@inputs"):
        inner = sub_plan(step_at(pl, path.rsplit("/", 1)[0])) if "/" in path else pl
        rows = "".join(f"""<div class="list-row"><b class="mono">{C._esc(k)}</b> <span class="cv-dim">{C._esc(v.get("label") or "") if isinstance(v, dict) else ""}</span><div class="cv-dim mono pre-wrap">{C._esc(json.dumps(v.get("default"), ensure_ascii=False)[:240]) if isinstance(v, dict) and "default" in v else "(required external input)"}</div></div>""" for k, v in (inner.get("params") or {}).items())
        return f"""{head}<b>Inputs &amp; Roles</b>{rows or C._dim("none")}<div class="row" style="margin-top:.3rem">{C._btn("Edit Params &amp; Roles", "flow_step", "ui-btn cv-small", face=fid, pid=pid, path="@meta")}</div>"""
    s, owner = step_at(pl, path), _owner_of(pl, path)
    if not s: return head + C._dim("That node is no longer in the pipeline.")
    src_plan = owner or sub_plan(step_at(pl, path.rsplit("/", 1)[0]))
    giver = {g: x["id"] for x in src_plan.get("steps", []) for g in _step_gives(x)}
    params = (owner or {}).get("params") or {}
    from_ = "".join(
        f"""<div class="row" style="gap:.25rem"><span class="chip mono {'cv-bad' if (n not in giver and n not in params) else ''}">{C._esc(n)}</span><span class="cv-dim">{C._esc("from " + giver[n] if n in giver else "run input" if n in params else "MISSING / EXTERNAL")}</span></div>"""
        for n in _step_needs(s)
    )
    roles = sorted(C.AVP.roles_of(owner or {"roles": {}}, s)) if s.get("type") != "sub" else sorted((s.get("roles") or {}).values())
    edit = _form(c, pid, path, s, DRAFT.get(me, {}) if DRAFT.get(me, {}).get("path") == path else {}) if owner is not None else C._dim("This node belongs to a referenced library sub-pipeline: pick that pipeline in the list to edit it directly, or swap which pipeline this sub-node points to.")
    return f"""{head}<div class="row" style="gap:.3rem"><b class="mono">{C._esc(path)}</b><span class="chip">{C._esc(s["type"])}</span></div>{C._dim(_what(s))}<div><b>Keys In (needs)</b>{from_ or C._dim("-")}</div><div><b>Keys Out (gives)</b> {_chips(_step_gives(s))}</div>{f"<div><b>Roles</b> {_chips(roles)}</div>" if roles else ""}{edit}"""

def _checked(plan: dict) -> str:
    expanded = C.AVP.expand(plan, resolve=lambda pid: C.AV.lib.get("pipeline", pid) if C.AV.lib.has("pipeline", pid) else {}) if hasattr(C.AVP, "expand") else plan
    C.AVP.check(expanded, C.AV.types)
    used = {k for s in expanded["steps"] for k in C.AVP.needs(s)}
    idle = sorted({k for s in expanded["steps"] for k in s.get("gives", []) if k not in used})
    never = C.AVP.unreached(expanded, C.AVP.given(expanded))
    return "; ".join(x for x in (f"""terminal outputs: {", ".join(idle)}""" if idle else "", f"""unreached: {", ".join(never)}""" if never else "") if x)

def _store(request, pid: str, pl: dict, inner_check: dict = None) -> str:
    if inner_check is not None and inner_check is not pl: _checked(inner_check)
    note = _checked(pl)
    C.AV.lib.save("pipeline", {k: v for k, v in pl.items() if k not in ("modified", "by")}, by=C._user(request))
    return note

async def p_flow(c) -> str:
    pls = _pipelines(c)
    pid = _current(c, pls)
    if not pid or not C.AV.lib.has("pipeline", pid): return C._dim("No pipeline in the library yet." if not pls else f"No pipeline {pid}.")
    part = c.spec.get("part", "")
    if part == "list": return _list(c, pls, pid)
    if part == "picture": return _picture(c, pid)
    if part == "step": return _step(c, pid)
    return f"""{_list(c, pls, pid) if not c.spec.get("pipeline") else ""}{_picture(c, pid)}<details><summary class="cv-dim">Node Editor</summary>{_step(c, pid)}</details>"""

def run_picture(request, r) -> str:
    sub = lambda sid: next((C._step_states(c) for c in sorted(C.AV.director.runs.values(), key=lambda c: c.meta["created"]) if c.meta.get("parent") == r.id and (c.id == f"{r.id}~{sid}" or c.id.startswith(f"{r.id}~{sid}~"))), None)
    return f"""<details open><summary class="cv-dim">Picture</summary>{legend(True)}{picture(r.plan, C._step_states(r), LAYOUT.get(C._user(request), "down"), sub)}</details>"""

# --- Handlers ---

def _copy(pid: str) -> dict: return json.loads(json.dumps(C.AV.lib.get("pipeline", pid)))

async def _h_pick(request, payload, imr):
    SEL[(C._user(request), payload["face"])] = payload.get("pid", "")
    return await C._refresh(request, imr, payload["face"])

async def _h_new(request, payload, imr):
    user, fid = C._user(request), payload["face"]
    raw_id = re.sub(r"[^a-z0-9_]+", "_", str(payload.get("new_id") or "").strip().lower()).strip("_") or f"custom_{int(time.time()) % 10000}"
    if C.AV.lib.has("pipeline", raw_id): return imr.oob(C._note(f"Pipeline `{raw_id}` already exists.", True), "cv-msg")
    pl = {"id": raw_id, "name": str(payload.get("new_name") or raw_id).strip(), "group": str(payload.get("new_group") or "tools").strip(), "objective": "", "roles": {}, "params": {"input": {"label": "Input", "default": ""}}, "steps": [{"id": "step1", "type": "expr", "needs": ["input"], "gives": ["output"], "config": {"expr": "input", "give": "output"}}]}
    C.AV.lib.save("pipeline", pl, by=user)
    SEL[(user, fid)], STEP[(user, fid)] = raw_id, (raw_id, "step1")
    return await C._refresh(request, imr, fid, C._note(f"Created pipeline `{raw_id}`."))

async def _h_clone(request, payload, imr):
    user, fid, pid = C._user(request), payload["face"], payload["pid"]
    pl = _copy(pid)
    nid = next(f"{pid}_custom{'' if n == 1 else n}" for n in range(1, 100) if not C.AV.lib.has("pipeline", f"{pid}_custom{'' if n == 1 else n}"))
    pl["id"] = nid
    pl["name"] = f"{pl.get('name') or pid} (Custom)"
    C.AV.lib.save("pipeline", {k: v for k, v in pl.items() if k not in ("modified", "by")}, by=user)
    SEL[(user, fid)], STEP[(user, fid)] = nid, (nid, "@meta")
    return await C._refresh(request, imr, fid, C._note(f"Cloned `{pid}` -> `{nid}` (separate custom copy)."))

async def _h_swap(request, payload, imr):
    """Non-destructive Built-in <-> Custom swap: stashes custom copy before activating built-in, and restores it cleanly on swap back."""
    user, fid, pid, to = C._user(request), payload["face"], payload["pid"], str(payload.get("to") or "")
    sp = _stash_path(pid)
    if to == "shipped":
        if C.AV.lib.origin("pipeline", pid) == "mine":
            cur = _copy(pid)
            sp.write_text(json.dumps({k: v for k, v in cur.items() if k not in ("modified", "by")}, indent=1, ensure_ascii=False), encoding="utf-8")
            C.AV.lib.remove("pipeline", pid)
        return await C._refresh(request, imr, fid, C._note(f"Swapped `{pid}` to Built-in Original (your custom copy is safely stashed)."))
    if to == "custom" and sp.exists():
        data = json.loads(sp.read_text(encoding="utf-8"))
        C.AV.lib.save("pipeline", data, by=user)
        sp.unlink(missing_ok=True)
        return await C._refresh(request, imr, fid, C._note(f"Swapped `{pid}` back to your Custom Copy."))
    return imr.oob(C._note("Nothing to swap.", True), "cv-msg")

async def _h_delete(request, payload, imr):
    user, fid, pid = C._user(request), payload["face"], payload["pid"]
    if _has_shipped(pid): return imr.oob(C._note("Built-in pipelines cannot be deleted (use Swap to Built-in instead).", True), "cv-msg")
    C.AV.lib.remove("pipeline", pid)
    _stash_path(pid).unlink(missing_ok=True)
    SEL.pop((user, fid), None); STEP.pop((user, fid), None)
    return await C._refresh(request, imr, fid, C._note(f"Deleted custom pipeline `{pid}`."))

async def _h_meta_save(request, payload, imr):
    user, fid, pid = C._user(request), payload["face"], payload["pid"]
    pl = _copy(pid)
    try:
        roles = json.loads(payload.get("m_roles") or "{}")
        params = json.loads(payload.get("m_params") or "{}")
        if not isinstance(roles, dict) or not isinstance(params, dict): raise ValueError("roles and params must be JSON objects")
        pl.update(name=str(payload.get("m_name") or pid).strip(), group=str(payload.get("m_group") or "").strip(), objective=str(payload.get("m_obj") or "").strip(), roles=roles, params=params)
        C.AV.lib.save("pipeline", {k: v for k, v in pl.items() if k not in ("modified", "by")}, by=user)
    except Exception as e:
        return imr.oob(C._note(f"Could not save metadata: {e}", True), "cv-msg")
    return await C._refresh(request, imr, fid, C._note(f"Saved pipeline metadata for `{pid}`."))

async def _h_save(request, payload, imr):
    me, pid, path = (C._user(request), payload["face"]), payload["pid"], payload["path"]
    fields = {k: payload.get(k, "") for k in ("s_id", "s_type", "s_needs", "s_gives", "s_keep", "s_once", "s_sub_pipe", "s_sub_in", "s_sub_out", "s_sub_roles", "s_config")}
    pl = _copy(pid)
    owner = _owner_of(pl, path)
    try:
        cfg = json.loads(fields["s_config"] or "{}")
        if not isinstance(cfg, dict): raise ValueError("config must be a JSON object ({...})")
        i = next(n for n, s in enumerate(owner["steps"]) if s["id"] == path.rsplit("/", 1)[-1])
        new = {k: v for k, v in owner["steps"][i].items() if k not in ("keep", "once", "pipeline", "in", "out", "roles")}
        stype = fields["s_type"]
        new.update(id=fields["s_id"].strip() or new["id"], type=stype, needs=_keys(fields["s_needs"]), gives=_keys(fields["s_gives"]), config=cfg, **({"keep": True} if fields["s_keep"] else {}), **({"once": True} if fields["s_once"] else {}))
        if stype == "sub":
            s_in = json.loads(fields["s_sub_in"] or "{}")
            s_out = json.loads(fields["s_sub_out"] or "{}")
            s_roles = json.loads(fields["s_sub_roles"] or "{}")
            if fields["s_sub_pipe"]: new["pipeline"] = fields["s_sub_pipe"]; new.pop("plan", None)
            if s_in: new["in"] = s_in
            if s_out: new["out"] = s_out
            if s_roles: new["roles"] = s_roles
        owner["steps"][i] = new
        note = _store(request, pid, pl, owner)
    except (ValueError, StopIteration) as e:
        DRAFT[me] = {"path": path, "fields": fields, "error": str(e) or "node no longer present"}
        return await C._refresh(request, imr, payload["face"])
    DRAFT.pop(me, None)
    STEP[me] = (pid, path.rsplit("/", 1)[0] + "/" + new["id"] if "/" in path else new["id"])
    return await C._refresh(request, imr, payload["face"], C._note(f"""Saved node `{new["id"]}` on `{pid}`.{" " + note if note else ""}"""))

async def _h_add(request, payload, imr):
    me, pid, path, kind = (C._user(request), payload["face"]), payload["pid"], payload.get("path", ""), str(payload.get("kind") or "expr")
    pl = _copy(pid)
    owner = _owner_of(pl, path) if path else pl
    if owner is None: return imr.oob(C._note("Select the referenced library pipeline directly to add nodes inside it.", True), "cv-msg")
    ids = {s["id"] for s in owner["steps"]}
    prefix = "sub" if kind == "sub" else "step"
    sid = next(f"{prefix}{n}" for n in range(1, 1000) if f"{prefix}{n}" not in ids)
    at = next((n + 1 for n, s in enumerate(owner["steps"]) if s["id"] == path.rsplit("/", 1)[-1]), len(owner["steps"]))
    if kind == "sub":
        node = {"id": sid, "type": "sub", "needs": [], "gives": [], "in": {}, "out": {}, "roles": {}, "plan": {"id": f"{sid}_stub", "name": f"Stub: {sid}", "roles": {}, "params": {}, "steps": [{"id": "pass", "type": "expr", "needs": [], "gives": ["out"], "config": {"expr": "None", "give": "out"}}]}, "config": {}}
    else:
        node = {"id": sid, "type": "expr", "needs": [], "gives": [], "config": {"expr": "None", "give": "value"}}
    owner["steps"].insert(at, node)
    C.AV.lib.save("pipeline", {k: v for k, v in pl.items() if k not in ("modified", "by")}, by=me[0])
    STEP[me] = (pid, (path.rsplit("/", 1)[0] + "/" if "/" in path else "") + sid)
    DRAFT.pop(me, None)
    return await C._refresh(request, imr, payload["face"], C._note(f"Added `{sid}` ({kind}): configure keys in/out and Save."))

async def _h_stub(request, payload, imr):
    """Attaches a clean prebuilt editable stub inline sub-pipeline matching the node's declared needs/gives."""
    me, pid, path = (C._user(request), payload["face"]), payload["pid"], payload["path"]
    pl = _copy(pid)
    owner = _owner_of(pl, path)
    s = step_at(pl, path)
    if not (owner and s): return imr.oob(C._note("Node not found.", True), "cv-msg")
    needs, gives = _step_needs(s) or ["x"], _step_gives(s) or ["result"]
    s["type"] = "sub"
    s.pop("pipeline", None)
    s["in"] = {k: k for k in needs}
    s["out"] = {k: k for k in gives}
    s["plan"] = {
        "id": f"{s['id']}_stub", "name": f"Stub: {s['id']}", "roles": {},
        "params": {k: {"default": ""} for k in needs},
        "steps": [{"id": "stub_op", "type": "expr", "needs": needs, "gives": gives, "config": {"expr": needs[0], "give": gives[0]}}],
    }
    C.AV.lib.save("pipeline", {k: v for k, v in pl.items() if k not in ("modified", "by")}, by=me[0])
    DRAFT.pop(me, None)
    return await C._refresh(request, imr, payload["face"], C._note(f"Attached editable stub sub-pipeline inside `{s['id']}`."))

async def _h_drop(request, payload, imr):
    me, pid, path = (C._user(request), payload["face"]), payload["pid"], payload["path"]
    pl = _copy(pid)
    owner = _owner_of(pl, path)
    owner["steps"] = [s for s in owner["steps"] if s["id"] != path.rsplit("/", 1)[-1]]
    try: note = _store(request, pid, pl, owner)
    except ValueError as e: return imr.oob(C._note(f"Not removed: without it {e}", True), "cv-msg")
    STEP[me] = (pid, "")
    return await C._refresh(request, imr, payload["face"], C._note(f"""Removed `{path}`.{" " + note if note else ""}"""))

async def _h_revert(request, payload, imr):
    C.AV.lib.remove("pipeline", payload["pid"])
    STEP[(C._user(request), payload["face"])] = (payload["pid"], "")
    return await C._refresh(request, imr, payload["face"], C._note("Built-in pipeline restored."))

async def _h_visualize(request, payload, imr):
    """Dry-runs structural wiring (missing keys, unreached steps, open external inputs) AND live cluster role placement via ROLES.place()."""
    user, fid, pid = C._user(request), payload["face"], payload["pid"]
    pl = C.AV.lib.get("pipeline", pid)
    diag = _diagnose_structure(pl)
    errors, warnings, placement, node_states = [], [], {}, {}
    if diag["check_err"]: errors.append(f"DAG check failed: {diag['check_err']}")
    for sid, miss in diag["missing_by_step"].items():
        errors.append(f"Node `{sid}` needs missing/unsupplied key(s): {', '.join(miss)}")
        node_states[sid] = "bad"
    if diag["unreached"]:
        warnings.append(f"Unreached node(s): {', '.join(diag['unreached'])}")
        for sid in diag["unreached"]: node_states.setdefault(sid, "unreached")
    if diag["open_params"]:
        warnings.append(f"Open-ended external input(s) required at runtime: {', '.join(diag['open_params'])}")

    face = C.AV.lib.get("face", fid) if C.AV.lib.has("face", fid) else {}
    profs = face.get("profiles", ["default"])
    for rname, need in (pl.get("roles") or {}).items():
        try:
            b = await C.ROLES.place(C.AV.lib, rname, need, C._cands(rname, profs), None, {}, user)
            pn = C.AV.lib.get("provider", b["provider"]).get("name") or b["provider"]
            fits_s = b.get("fits") or "yes"
            st_k = "ok" if fits_s == "yes" else ("warn" if fits_s == "wait" else "bad")
            placement[rname] = {"status": st_k, "fits": fits_s, "where": f"{b.get('asset') or '?'} on {pn}", "detail": b.get("will") or ""}
        except Exception as e:
            optional = bool((need or {}).get("optional"))
            placement[rname] = {"status": "warn" if optional else "bad", "fits": "optional/unset" if optional else "unplaced", "where": "-", "detail": str(e)[:180]}
            if not optional: errors.append(f"Role `{rname}` cannot place: {e}")

    for s in pl.get("steps", []):
        if s["id"] in node_states: continue
        s_roles = C.AVP.roles_of(pl, s) if s.get("type") != "sub" else set((s.get("roles") or {}).values())
        if any((placement.get(rn) or {}).get("status") == "bad" for rn in s_roles): node_states[s["id"]] = "bad"
        elif any((placement.get(rn) or {}).get("status") == "warn" for rn in s_roles): node_states[s["id"]] = "warn"
        else: node_states[s["id"]] = "ok"

    VIS[(user, fid, pid)] = {"errors": errors, "warnings": warnings, "placement": placement, "node_states": node_states}
    return await C._refresh(request, imr, fid, C._note("Placement & DAG check complete: " + (f"{len(errors)} obstacle(s)" if errors else "ready to run.")))

async def _h_run_test(request, payload, imr):
    """Starts a live Function Test run of the selected pipeline directly from Designer."""
    user, fid, pid = C._user(request), payload["face"], payload["pid"]
    pl = C.AV.lib.get("pipeline", pid)
    given = {}
    for k, spec in (pl.get("params") or {}).items():
        if f"rp_{k}" in payload:
            raw = payload[f"rp_{k}"]
            if isinstance(spec, dict) and spec.get("type") in ("list", "object", "boolean", "integer", "number"):
                try: given[k] = json.loads(raw)
                except Exception: given[k] = raw
            else:
                given[k] = raw
    try:
        rid = await C.AV.start(pl, given, owner=user, profiles=["default"], may=C._may(request))
    except Exception as e:
        return imr.oob(C._note(f"Function test could not start: {e}", True), "cv-msg")
    imr.oob(C._run_view(C.AV.director.runs[rid], request), "cv-run-view")
    return imr.oob(C._note(f"Started function test run `{rid}` for `{pid}`."), "cv-msg")

async def _h_step(request, payload, imr):
    STEP[(C._user(request), payload["face"])] = (payload.get("pid", ""), payload.get("path", ""))
    DRAFT.pop((C._user(request), payload["face"]), None)
    return await C._refresh(request, imr, payload["face"])

async def _h_layout(request, payload, imr):
    LAYOUT[C._user(request)] = "across" if payload.get("layout") == "across" else "down"
    return await C._refresh(request, imr, payload["face"])
