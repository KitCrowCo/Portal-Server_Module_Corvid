"""corvid.py - Corvid: the faces of Aviary. A face is a manifest (library kind "face"): a name and the panels it puts in the page's three regions - "main" (the workspace), "left" and "right" (the side toolbars). This file draws any face from the panels below and holds no face of its own: a new face, or a changed one, is data.
Async task completions (background sub-agents and tools launched from a stream) are stacked and debounced (3 s), waiting for any active stream turn to finish unless a higher-priority task interrupts, then delivered as one update that triggers the AI's response."""
import re, json, html, time, uuid, asyncio, traceback, importlib.util
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, quote
from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import HTMLResponse

MODULE_META = {"label": "Corvid", "icon": "&#x1F426;", "description": "Faces of Aviary: converse, hand off work, see and steer what runs", "persistence": "user"}
router = APIRouter(redirect_slashes=False)
ENV, UI, BI, WS, IM, TM, CM, AV, PROV, ROLES, SEEN, STEPS, DATA, _P = {}, None, None, None, None, None, None, None, None, None, None, None, None, "/module/corvid"
LIVE, _STATE = ("running", "stopping"), {"done": "cv-ok", "running": "cv-mid", "stopping": "cv-mid", "interrupted": "cv-mid", "next": "cv-mid", "held": "cv-bad", "failed": "cv-bad", "unplaced": "cv-bad"}
REGIONS = {"main": "cv-workspace", "left": "cv-left", "right": "cv-right", "bottom": "cv-bottom"}
CM_OPTS, CMS = {}, {}
_BG_TASKS = set()
NOTIFY_DEBOUNCE_S = 3.0
_NOTIFY_Q: dict = {}      # (user, cid) -> [completion dicts]
_NOTIFY_TIMERS: dict = {} # (user, cid) -> asyncio.Task

def _spawn(coro):
    t = asyncio.create_task(coro)
    _BG_TASKS.add(t)
    t.add_done_callback(_spawned)
    return t
def _spawned(t):
    """A background task is let go; one that failed says so in the server's log at once, not whenever its memory is cleaned up."""
    _BG_TASKS.discard(t)
    if not t.cancelled() and t.exception(): traceback.print_exception(t.exception())

class _Live:
    def __getattr__(self, k): return globals()[k]

def _beside(name: str):
    spec = importlib.util.spec_from_file_location(f"modules.corvid_{name}", Path(__file__).parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

BESIDE = {name: _beside(name) for name in ("media", "assets", "machines", "figures", "shelf", "resources_view", "needs_view", "prompts_view", "loading_view", "status_view", "flow_view", "report_view", "watch_view", "members_view", "trace_view", "catalog_view", "spread_view", "scopes_view", "reach_view", "blocks_view", "collab_view", "pool_view", "sent_view", "voice_lab", "learn_view", "compare_view", "night_view", "notes_view", "voice_train_view", "settings_view", "verify_view", "avatar_view")}
MEDIA, ASSETS, MACHINES, FIGURES, SHELF, COLLAB, AVATAR = BESIDE["media"], BESIDE["assets"], BESIDE["machines"], BESIDE["figures"], BESIDE["shelf"], BESIDE["collab_view"], BESIDE["avatar_view"]

# --- Parts ---

def _esc(s) -> str: return html.escape("" if s is None else str(s), quote=True)
def _attr(name: str, v: str) -> str: return f""" {name}="{_esc(v)}" """.rstrip() if v else ""
def _act(t: str, confirm: str = None, include: str = None, **kw) -> str: return f"""hx-post="/im/in" hx-swap="none" hx-vals="{_esc(json.dumps({"type": "corvid_" + t, "branch": IM.branch_id, "lvl": 1, **kw}))}"{_attr("hx-include", include)}{_attr("hx-confirm", confirm)}"""
def _btn(label: str, t: str, cls: str = "ui-btn", title: str = "", **kw) -> str: return f"""<button type="button" class="{cls}"{_attr("title", title)} {_act(t, **kw)}>{label}</button>"""
def _dim(text: str) -> str: return f"""<div class="cv-dim">{text}</div>""" if text else ""
def _tags(*tags, get: str) -> str: return f"""data-tags="{_esc(" ".join(tags))}" hx-get="{get}" hx-trigger="cv-refresh" hx-swap="outerHTML" """
def _changed(imr, *tags): return imr.oob(f"""<script>window.cvChanged && cvChanged({json.dumps(list(tags))})</script>""", "cv-sig")
async def _push_changed(user: str, *tags):
    if user and tags and ENV.get("push_to_client"): await ENV["push_to_client"](user, {"t": "trigger", "event": "cv-changed", "detail": {"tags": list(tags)}})
def _note_oob(text: str, bad: bool = True) -> str: return f"""<div id="cv-msg" hx-swap-oob="innerHTML">{_note(text, bad)}</div>"""
def _note(text: str, bad: bool = False) -> str: return f"""<div class="{"cv-err" if bad else "cv-note"}">{_esc(text)}</div>"""
def _shown(v) -> str: return "" if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
def _long(v, n: int = 160, label: str = "", did: str = "") -> str:
    if len(t := _shown(v)) <= n and not label: return _esc(t)
    idattr = f""" id='{_elid(did)}'""" if did else ""
    return f"""<details class="cv-long"{idattr}><summary>{_esc(label) if label else _esc(t[:n]) + " ..."}</summary><div class="pre-wrap">{_esc(t)}</div></details>"""
def _elid(s: str) -> str: return re.sub(r"[^\w-]", "_", s)
def _slug(s: str, case: bool = False) -> str: return re.sub(r"[^\w.-]", "", re.sub(r"[\s-]+", "-", s.strip() if case else s.strip().lower()))
def _when(t) -> str: return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""
def _user(request) -> str: return request.state.user.username
def _admin(request) -> bool: return getattr(request.state.user, "role", "") == "admin"
def _sec(title: str, body: str) -> str: return f"""<div class="cv-sec"><b>{_esc(title)}</b>{body}</div>"""
def _tab_row(bar_id: str, host_id: str, items: list) -> str:
    return UI.tab_bar("".join(UI.tab(_esc(label), active=on, focus_attrs=_act("open_tab", id=host_id, **kw)) for label, on, kw in items), id=bar_id, nesting_level=2)

def _faces() -> list:
    fs = AV.lib.list("face")
    have, to = {f["id"] for f in fs}, {h: f["id"] for f in fs for h in f.get("hosts", [])}
    return sorted((_named({**f, "under": to.get(f["under"], f["under"])} if f.get("under") and f["under"] not in have else f) for f in fs), key=lambda f: f.get("order", 50))
_DISPLAY_KEYS = frozenset({"name", "title", "about", "label"})

def _rename_display(obj, pat, new: str):
    if isinstance(obj, list): return [_rename_display(x, pat, new) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in _DISPLAY_KEYS and isinstance(v, str):
                out[k] = pat.sub(lambda _: new, v)
            else:
                out[k] = _rename_display(v, pat, new)
        return out
    return obj

def _named(f: dict) -> dict:
    """Single-pass regex rename so identity names that hold the replaced name (e.g. 'Your AI - AST') never double-replace into 'Your AI - AST - AST'.
    When `rename_face` is False (default for `tessa.json`), the top-level Face tab stays 'AI User' while the `self` sub-view tab and titles below take the specific identity's name."""
    if not (iid := f.get("named_by")): return f
    ident = AV.lib.get("identity", iid) if AV.lib.has("identity", iid) else {}
    target = str(ident.get("name") or "").strip() or "Your AI"
    base = str(f.get("name") or "").strip()
    keep_top = (f.get("rename_face") is False) or (base == "AI User")
    cands = [x for x in dict.fromkeys(([] if keep_top else [base]) + ["Your AI"]) if x and x != target]
    if not cands: return f
    pat = re.compile("|".join(re.escape(x) for x in sorted(cands, key=len, reverse=True)))
    out = _rename_display(f, pat, target)
    if keep_top:
        out["name"] = base or "AI User"
    return out
def _host(face_id: str) -> str: return next((f.get("under") for f in _faces() if f["id"] == face_id), None) or face_id
DESIGN = {"id": "design", "name": "Design", "left": [{"panel": "flow", "part": "list", "title": "Pipelines"}], "main": [{"panel": "flow", "part": "picture"}], "right": [{"panel": "flow", "part": "step", "title": "Step"}]}

def _views(face: dict) -> list: return [*face.get("views", []), *([DESIGN] if face.get("under") and not any(v["id"] == "design" for v in face.get("views", [])) else [])]
def _embeds(host: dict) -> list: return [f for f in _faces() if f["id"] in host.get("embeds", []) or f.get("under") == host["id"]]
def _layout(face: dict, tab: dict) -> dict:
    vs = _views(face)
    return next((v for v in vs if v["id"] == tab.get("view")), vs[0]) if vs else face
def _spec(face: dict, key: str) -> dict: return _layout(face, {"view": key.split(":")[0]})[key.split(":")[1].split(".")[0]][int(key.split(".")[1])]
def _auto_speech_pipe(kind: str) -> str:
    """Resolves the Lyrebird hear/speak pipeline ID dynamically (from lyrebird face first, else by capability)."""
    if AV.lib.has("face", "lyrebird"):
        ly = AV.lib.get("face", "lyrebird")
        for lay in (ly.get("views") or [ly]):
            for r in ("main", "left", "right"):
                for sp in lay.get(r, []):
                    if sp.get(kind) and AV.lib.has("pipeline", sp[kind]): return sp[kind]
    cap = "speech_to_text" if kind == "hear" else "text_to_speech"
    for pl in AV.lib.list("pipeline"):
        if any(cap in (role.get("needs") or []) for role in (pl.get("roles") or {}).values()):
            return pl["id"]
    return ""

def _conv_spec(face: dict, tab: dict = None, t: dict = None) -> dict:
    """Finds the active conversation or stream panel spec for `face` (view-aware when `tab` or `t` is given so Athena cleanly serves both Collab stream and Chat/Ask conversations)."""
    want_panel = ("stream",) if (t and COLLAB.is_stream(t.get("id", ""))) else (("conversation",) if (t and t.get("id")) else ("conversation", "stream"))
    lays = []
    if tab is not None:
        lays.append(_layout(face, tab))
    elif t and t.get("view"):
        lays.append(_layout(face, {"view": t["view"]}))
    lays.extend(face.get("views") or [face])
    sp = next((sp for lay in lays for region in ("main", "right", "left") for sp in lay.get(region, []) if sp.get("panel") in want_panel), None)
    if sp is None:
        sp = next(sp for lay in (face.get("views") or [face]) for region in ("main", "right", "left") for sp in lay.get(region, []) if sp.get("panel") in ("conversation", "stream"))
    if sp.get("hear") == "auto" or sp.get("speak") == "auto":
        sp = dict(sp)
        if sp.get("hear") == "auto": sp["hear"] = _auto_speech_pipe("hear")
        if sp.get("speak") == "auto": sp["speak"] = _auto_speech_pipe("speak")
    return sp
def _modes(conv: dict, face_id: str) -> list: return [m for m in AV.lib.list("mode") if AV.lib.has("pipeline", m.get("pipeline", "")) and (conv.get("modes") == "*" or face_id in (m.get("faces") or []))]
def _identity(conv: dict) -> dict: return AV.lib.get("identity", conv["identity"]) if conv.get("identity") and AV.lib.has("identity", conv["identity"]) else {}
def _mode(conv: dict, t: dict) -> dict: return AV.lib.get("mode", i["mode"]) if (i := _identity(conv)).get("mode") and AV.lib.has("mode", i["mode"]) else next((m for m in _modes(conv, t["face"]) if m["id"] == t.get("mode")), {})
def _base(conv: dict, t: dict) -> dict: return {**conv.get("inputs", {}), **(_mode(conv, t).get("inputs") or {})}
def _conv_pipes(conv: dict, t: dict) -> list: return [AV.lib.get("pipeline", i) for i in dict.fromkeys([_pipe(conv, t), conv.get("hear"), conv.get("speak"), *([MEDIA.speech(conv, t)["attend"]] if conv.get("hear") and MEDIA.speech(conv, t)["listen"] == "aware" else [])]) if i and AV.lib.has("pipeline", i)]
def _pins(conv: dict, t: dict) -> dict: return {**(_mode(conv, t).get("pins") or {}), **COLLAB.pins(t), **t["pins"]}
def _beyond(spec: dict, t: dict, what: str) -> bool:
    if not (spec.get("hear") or spec.get("speak")): return True
    s = MEDIA.speech(spec, t)
    return bool(s.get("act")) and (what != "see" or bool(s.get("see")))
def _pipe(spec: dict, t: dict) -> str: return m["pipeline"] if (m := _mode(spec, t)) else t.get("pipeline") if t.get("pipeline") in spec.get("pipelines", []) else spec["pipeline"]
def _cm(face_id: str):
    o = (AV.lib.get("face", face_id).get("chat") or {}) if AV.lib.has("face", face_id) else {}
    if not o: return CM
    if (key := json.dumps(o, sort_keys=True)) not in CMS: CMS[key] = BI.ChatManager(**{**CM_OPTS, **o})
    return CMS[key]
def _guest(host: dict, tab: dict) -> tuple:
    fid, _, vid = (tab.get("embed") or "").partition(":")
    return (AV.lib.get("face", fid), vid) if fid in [f["id"] for f in _embeds(host)] else (None, "")
def _profiles(src) -> list: return [x for x in (src.get("profiles", []) if isinstance(src, dict) else (src or [])) if AV.lib.has("bindings", x)]
def _cands(role: str, profiles: list) -> list: return ROLES.candidates(AV.lib, role, _profiles(profiles))

def _group(fields: list):
    g = BI.SettingsGroup("form", "", fields, "")
    g.render = lambda values, fm=None, name_prefix="", draw=g.render: f"""<div class="settings-compact">{draw(values, fm=fm, name_prefix=name_prefix)}</div>"""
    return g

# --- What providers offer ---

OFFER_S = 30.0
async def _offers() -> list: return _offers_now()

def _offers_now() -> list:
    ours = {re.sub(r"[^A-Za-z0-9_-]", "_", q["id"])[:40] for q in AV.lib.list("provider")}
    def row(p):
        r = AV.seen.get(f"""{p["id"]}:assets""", lambda: PROV.assets(p, timeout=8.0), OFFER_S)
        return {"p": p, "assets": [a for a in r["value"] or [] if a.get("source") not in ours], "error": r["error"], "down": r["away"], "pending": not r["t"] and not r["error"], "age": SEEN.age(r), "asking": r["asking"], "health": SEEN.health(r)}
    return [row(p) for p in AV.lib.list("provider")]

def _recheck(pid: str = ""):
    AV.seen.forget(f"{pid}:" if pid else "")
    PROV.forget(pid)
def _mine(request, offers: list) -> list: return [{**o, "assets": [a for a in o["assets"] if AV.access.allowed(AV.lib, _user(request), o["p"]["id"], a["name"])]} for o in offers]
def _usable(request, pid: str, asset: str) -> bool: return AV.access.allowed(AV.lib, _user(request), pid, asset)
_POOL = "~pool"

def _choices(offers: list, need: dict, empty: str, pools: bool = True) -> list:
    """Select options for one role: excludes pool~* node proxies (pools are offered once cleanly as ~pool|<id>)."""
    fits = lambda a: all(c in a.get("capabilities", []) for c in need.get("needs") or [])
    routed = {re.sub(r"[^A-Za-z0-9_-]", "_", q["id"])[:40] for q in AV.lib.list("provider")}
    have = [(o["p"], a["name"], a.get("standby", ""), a.get("fits", "yes")) for o in offers for a in o["assets"] if fits(a) and a.get("format") != "pool" and not str(a["name"]).startswith("pool~") and not (a.get("adapter") == "remote" and a["name"].split("/", 1)[0] in routed)]
    def _pool_holds(p, pid, name):
        if AV.access.holds(p, pid, name): return True
        return any(m.split("|", 1)[0] in ("*", pid) and m.split("|", 1)[-1] == name for m in (p.get("members") or []))
    pool_opts = []
    if pools:
        if have: pool_opts.append((_POOL + "|*", "anything that fits now (any machine, any model that can)"))
        for p in sorted(AV.lib.list("pool"), key=lambda x: (x.get("name") or x["id"]).lower()):
            matched = sum(1 for q, n, *_ in have if _pool_holds(p, q["id"], n))
            suffix = f" ({matched} ready)" if matched else " (no matching member answering now)"
            pool_opts.append((_POOL + "|" + p["id"], f"""pool: {p.get("name") or p["id"]}{suffix}"""))
    sets = pool_opts
    empty += "" if have else f"""  -  no machine offers {" + ".join(need.get("needs") or ["it"])} now (its program off or not installed, or no model files where it looks)"""
    lab = lambda n: (lambda v: f"""{v["base"]}{" " + v["variant"] if v.get("variant") else ""}""" if v.get("base") else n)((AV.resources.naming().get("names") or {}).get(n) or {})
    return [("", empty)] + [(p["id"] + "|" + n, lab(n) + "  -  " + (p.get("name") or p["id"]) + (f"  (its program {off} is off: turned on when used)" if off else "") + ({"owner": "  (offered by the owner's choice)", "unknown": "  (fit not known)", "no": "  (does not fit by its header)"}.get(ok, ""))) for p, n, off, ok in have] + sets

def _role_fields(roles: dict, offers: list, empty: str) -> list:
    said = lambda need: " | ".join(x for x in (need.get("about", ""), "needs: " + ", ".join(need.get("needs") or [])) if x)
    return [f for r, need in roles.items() for f in (BI.SettingField(r, r, "select", options=_choices(offers, need, empty), hint=said(need)), *([BI.SettingField(r + ".also", f"{r}: together with", "checklist", options=_choices(offers, need, "", pools=False)[1:], hint="Ticked ones are used together with the choice above.")] if need.get("many") else []))]

def _cand(v: str) -> dict:
    if v.startswith(_POOL + "|"): return {"pool": v.split("|", 1)[1]}
    if v.startswith("pool~"): return {"pool": v[5:]}
    parts = v.split("|", 1)
    if len(parts) == 2 and parts[1].startswith("pool~"): return {"pool": parts[1][5:]}
    return dict(zip(("provider", "asset"), parts))

def _cand_v(b: dict) -> str: return _POOL + "|" + b["pool"] if b.get("pool") and not b.get("pinned") and "asset" not in b else (b.get("provider", "") + "|" + b["asset"]) if b.get("asset") else ""
def _role_values(bound: dict) -> dict: return {k: v for r, b in bound.items() for k, v in ((r, _cand_v(b)), (r + ".also", [_cand_v(a) for a in b.get("also", [])]))}

def _picked(form: dict, roles: dict, prefix: str = "") -> dict:
    also = lambda r: [_cand(v) for v in BI.SettingField(r + ".also", "", "checklist").checklist_value(form, prefix) if v and v != form[prefix + r]]
    return {r: {**_cand(form[prefix + r]), **({"also": more} if need.get("many") and (more := also(r)) else {})} for r, need in roles.items() if form.get(prefix + r)}

def older(e: Exception, what: str) -> str:
    if " 401" in str(e) or "with 401" in str(e): return f"""{e} - the machine does not know the key stored here for it. Change the provider (Settings, Work), paste the machine's key into "API key" again and Save."""
    return f"""{e} - this machine's Magpie has no way to {what} yet: bring Magpie on it up to date and restart the node.""" if '"detail":"Not Found"' in str(e) else str(e)

def _unreached(offers: list) -> str:
    down, asked = [o["p"].get("name") or o["p"]["id"] for o in offers if o.get("down")], [o["p"].get("name") or o["p"]["id"] for o in offers if o.get("pending")]
    return (_dim(f"""Still being asked: {_esc(", ".join(asked))}""") if asked else "") + (_dim(f"""Not answering now: {_esc(", ".join(down))}""") if down else "") + "".join(_note(o["error"], True) for o in offers if o["error"] and not o.get("down"))

def _all_roles() -> dict:
    out = {
        "judge": {
            "needs": ["decide"],
            "facts": {},
            "abouts": ["Quick judgements beside a conversation: whether speech was meant for the AI, how its avatar reacts"],
            "builtin": True,
        }
    }
    for pl in AV.lib.list("pipeline"):
        is_shipped = AV.lib.origin("pipeline", pl["id"]) == "shipped"
        for r, need in (pl.get("roles") or {}).items():
            o = out.setdefault(r, {"needs": [], "facts": {}, "abouts": [], "builtin": False})
            if is_shipped:
                o["builtin"] = True
            o["needs"] += [c for c in need.get("needs") or [] if c not in o["needs"]]
            o["facts"].update(need.get("facts") or {})
            if need.get("about") and need["about"] not in o["abouts"]:
                o["abouts"].append(need["about"])
    return {r: {**o, "about": " / ".join(o["abouts"])} for r, o in out.items()}
def _profile(pid: str) -> dict: return AV.lib.get("bindings", pid) if AV.lib.has("bindings", pid) else {"id": pid, "roles": {}}
def _no_pipelines() -> str: return _note(f"""The library holds no pipelines. The shipped ones belong in {AV.lib.shipped[0] / "pipeline"}.""", True)

def _option(v, label, on) -> str: return f"""<option value="{_esc(v)}" {"selected" if v == on else ""}>{_esc(label)}</option>"""
def _options(pairs, on) -> str: return "".join(_option(v, l, on) for v, l in pairs)
_LIMITS = {"python": ("Who may run Python code of their own choosing", "Code given when the work starts, or read from a file that can change. Runs as the portal itself."),
           "python_fixed": ("Who may run pipelines with Python code written into them", "Code written into the pipeline itself and shown before it starts.")}

# --- Panel: runs ---

_FIELD = {"boolean": "checkbox", "integer": "number", "number": "number", "list": "json", "object": "json", "code": "textarea", "long": "textarea", "items": "items"}
def _levels(show: dict, keys) -> dict: return {k: show.get(k, show.get("*", "shown")) for k in keys}

def _exposed(fields: list, levels: dict, values: dict, prefix: str, form_id: str, fm=None) -> str:
    values = {k: v for k, v in values.items() if v is not None}
    level = lambda f: levels.get(f.name, levels.get(f.name.split(".")[0], "shown"))
    held = [f for f in fields if level(f) != "fixed"]
    for f in held: f.advanced = level(f) == "advanced"
    return f"""{_group(held).render(values, fm=fm, name_prefix=prefix) if held else ""}<input type="hidden" name="{prefix}_held" value="{_esc(",".join(f.name for f in held))}">"""

def _held(payload: dict, prefix: str) -> set: return set(filter(None, payload.get(prefix + "_held", "").split(",")))
def _may(request) -> list: return [what for what in _LIMITS if AV.allows(what, _user(request), _admin(request))]
def _may_for(user: str) -> list:
    is_adm = bool((ENV.get("services") or {}).get("scope", {}).get("admin", lambda u: False)(user))
    return [what for what in _LIMITS if AV.allows(what, user, is_adm)]
def _free_code(plan: dict) -> list: return [st for st in _code_steps(plan) if not (st.get("config") or {}).get("script")]
def _code_steps(plan: dict) -> list:
    out = []
    for st in plan.get("steps", []): out += ([st] if st.get("type") == "python" else []) + _code_steps(st) + _code_steps((st.get("config") or {}).get("plan") or {})
    return out
def _kind_options(kind: str) -> list: return [(o["id"], o.get("name") or o["id"], o["id"], o.get("group") or "other") for o in sorted(AV.lib.list(kind), key=lambda o: (o.get("group") or "~", o.get("name") or o["id"]))]

def _param_fields(pl: dict, assets: dict = None) -> list:
    picks = lambda p: [(o["id"], o.get("name") or o["id"]) for o in AV.lib.list(p["pick"])]
    def one(k, p):
        if p.get("pick_from") or p.get("choices"): return [BI.SettingField(k, p.get("label") or k, "select", default=p.get("default"), options=[tuple(o) for o in p["pick_from"]] if p.get("pick_from") else [(str(o), str(o) or "(its own)") for o in p["choices"]], hint=p.get("hint", ""), section=p.get("section", ""))]
        if p.get("type") == "mask": return []
        if p.get("pick_assets") and p.get("strengths") and (offered := sorted({x["name"] for o in _offers_now() for x in o["assets"] if p["pick_assets"] in (x.get("capabilities") or [])})): return [BI.SettingField(f"{k}.{n}", n, "number", default=(p.get("default") or {}).get(n), step=0.05, hint=p.get("hint", "") if i == 0 else "", section=p.get("label") or k) for i, n in enumerate(offered)]
        if p.get("pick_assets") and p.get("one"): return [BI.SettingField(k, p.get("label") or k, "select", default=p.get("default") or "", options=[("", "(none)")] + sorted({(x["name"], f"""{x["name"]} - on {o["p"].get("name") or o["p"]["id"]}""") for o in _offers_now() for x in o["assets"] if p["pick_assets"] in (x.get("capabilities") or [])}), hint=p.get("hint", ""))]
        if p.get("pick_assets"): return [BI.SettingField(k, p.get("label") or k, "checklist", default=p.get("default") or [], options=sorted({(x["name"], x["name"], "on " + ", ".join(sorted(o["p"].get("name") or o["p"]["id"] for o in _offers_now() for y in o["assets"] if y["name"] == x["name"]))) for o in _offers_now() for x in o["assets"] if p["pick_assets"] in (x.get("capabilities") or [])}), hint=p.get("hint", "") or f"""What the machines that answer offer as {p["pick_assets"]}.""")]
        if p.get("pick") and p.get("many"): return [BI.SettingField(k, p.get("label") or k, "checklist", default=p.get("default") or [], options=_kind_options(p["pick"]), hint=p.get("hint", ""))]
        if p.get("type") == "list" and (p.get("items") == "text" or (isinstance(p.get("default"), list) and p["default"] and all(isinstance(x, str) and "\n" not in x for x in p["default"]))): return [BI.SettingField(k, p.get("label") or k, "lines", default=p.get("default") or [], hint=p.get("hint", ""))]
        return [BI.SettingField(k, p.get("label") or k, "select" if p.get("pick") else _FIELD.get(p.get("type"), "text"), default=p.get("default"), options=([("", "(none)")] if p.get("default") == "" else [("", "(choose one)")] if p.get("default") is None else []) + picks(p) if p.get("pick") else None, hint=p.get("hint", ""), step=1 if p.get("type") == "integer" else None, section=p.get("section", ""))]
    return [f for k, p in (pl.get("params") or {}).items() for f in (_option_fields(k, (assets or {}).get(p.get("of")) or {}) if p.get("type") == "options" else one(k, p))]

_OWN = "(its own default)"
def _option_fields(key: str, asset: dict) -> list:
    def one(n, o):
        kind, opts = ("select", [("", _OWN), *((str(c), str(c)) for c in o["choices"])]) if o.get("choices") else ("select", [("", _OWN), ("true", "yes"), ("false", "no")]) if o.get("type") == "boolean" else (_FIELD.get(o.get("type"), "text"), None)
        return BI.SettingField(f"{key}.{n}", o.get("label") or n, kind, options=opts, hint=" ".join(x for x in (o.get("hint", ""), f"""Its own default: {_shown(o["default"])}.""" if o.get("default") is not None else "", f"""An option of {asset["name"]}.""") if x), step=1 if o.get("type") == "integer" else None)
    return [one(n, o) for n, o in (asset.get("options") or {}).items()]

def _role_assets(pl: dict, offers: list, profiles: list, pins: dict = None) -> dict:
    out = {}
    for r in pl.get("roles") or {}:
        c = (pins or {}).get(r) or next(iter(_cands(r, profiles)), None)
        if c and (a := next((a for o in offers for a in o["assets"] if a["name"] == c.get("asset") and c.get("provider") in (None, "", o["p"]["id"])), None)): out[r] = a
    return out

def _spread(values: dict, params: dict) -> dict:
    return {**values, **{f"{k}.{n}": json.dumps(v) if isinstance(v, bool) else v for k, p in params.items() if p.get("type") == "options" for n, v in (values.get(k) or {}).items()}}

def _gathered(vals: dict, params: dict, assets: dict) -> dict:
    part = lambda k: "." in k and (params.get(k.split(".")[0], {}).get("type") == "options" or params.get(k.split(".")[0], {}).get("strengths"))
    out = {k: v for k, v in vals.items() if not part(k)}
    for k, p in params.items():
        if p.get("strengths") and any(n.startswith(k + ".") for n in vals): out[k] = {n[len(k) + 1:]: v for n, v in vals.items() if n.startswith(k + ".") and v not in ("", None, 0, "0")}
        kinds = {n: o.get("type") for n, o in ((assets.get(p.get("of")) or {}).get("options") or {}).items()} if p.get("type") == "options" else {}
        if any(f"{k}.{n}" in vals for n in kinds): out[k] = {n: (vals[f"{k}.{n}"] == "true") if kinds[n] == "boolean" else vals[f"{k}.{n}"] for n in kinds if vals.get(f"{k}.{n}") not in ("", None)}
    return out

def _run(request, rid: str):
    r = AV.director.runs[rid]
    if not (_admin(request) or r.meta.get("owner") == _user(request)): raise PermissionError(f"run {rid} belongs to someone else")
    return r

def _about(r) -> str:
    keys = r.plan.get("about") or [k for k, p in (r.plan.get("params") or {}).items() if p.get("type") not in ("code", "boolean", "integer", "number") and not p.get("pick")][:2]
    short = lambda v: (", ".join(map(str, v[:3])) + (f" and {len(v) - 3} more" if len(v) > 3 else "")) if isinstance(v, list) else _shown(v)
    return " | ".join(short(r.data[k])[:90] for k in keys if r.data.get(k) not in (None, "", []))

def _run_row(face_id: str, r) -> str:
    v, st = r.view(), r.meta["state"]
    acts = _btn("Open", "run_view", id=r.id) + (_btn("Stop", "run_stop", face=face_id, id=r.id) + _btn("Stop now", "run_stop", "ui-btn cv-danger", face=face_id, id=r.id, now="1") if st in LIVE else (_btn("Go on", "run_go", face=face_id, id=r.id) if st != "done" else "") + _btn("Again", "run_again", face=face_id, id=r.id) + _btn("Change ...", "run_edit", face=face_id, id=r.id) + _btn("&#x2715;", "run_remove", "ui-btn cv-small", face=face_id, id=r.id, confirm="Remove this run and its records?"))
    info = " | ".join(x for x in (f"""{len(r.plan["steps"])} steps""" if st == "done" else f"""{len(v["done"])} of {len(r.plan["steps"])} steps""", ", ".join(v["busy"]), _when(r.meta["created"]), _esc(r.meta.get("owner", ""))) if x)
    err = f"""<div class="cv-bad" style="white-space:pre-wrap;overflow-wrap:anywhere">{_esc(r.meta["error"])}</div>""" if r.meta.get("error") else ""
    return f"""<div class="list-row"><div class="row" style="flex-wrap:wrap"><b class="grow">{_esc(r.plan.get("name") or r.id)}</b><span class="chip {_STATE.get(st, "")}">{_esc(st)}</span>{acts}</div><div class="pre-wrap" style="overflow-wrap:anywhere">{_esc(_about(r)[:300])}</div>{_dim(info)}{err}</div>"""

def _run_list(request, face: dict, key: str) -> str:
    spec = _spec(face, key)
    runs = sorted((r for r in AV.director.runs.values() if not r.meta.get("parent") and (_admin(request) or r.meta.get("owner") == _user(request)) and (not spec.get("groups") or r.plan.get("group") in spec["groups"])), key=lambda r: r.meta["created"], reverse=True)[:30]
    poll = f"""hx-get="{_P}/runs?face={_esc(face["id"])}&amp;key={key}" hx-trigger="every 2s" hx-swap="outerHTML" """ if any(r.meta["state"] in LIVE for r in runs) else ""
    ended = [r.id for r in runs if r.meta["state"] not in LIVE]
    clear = f"""<div class="row"><span class="grow"></span>{_btn(f"Remove the {len(ended)} that ended", "run_remove", "ui-btn cv-small", face=face["id"], ids=",".join(ended), confirm="Remove every run here that is not under way, with its records?")}</div>""" if len(ended) > 1 else ""
    return f"""<div id="cv-runs" {poll}>{clear}{"".join(_run_row(face["id"], r) for r in runs) or _dim("nothing has run here yet")}</div>"""

async def p_runs(c) -> str:
    plans = "".join(f"""<div class="list-row"><div class="row"><b class="grow">{_esc(pl.get("name") or pl["id"])}</b>{_btn("Set up", "run_form", face=c.face["id"], id=pl["id"], key=c.key)}</div><div class="cv-dim">{_esc(pl.get("objective", ""))[:170]}</div></div>""" for pl in AV.lib.list("pipeline") if (not c.spec.get("groups") or pl.get("group") in c.spec["groups"]) and (not c.spec.get("pipelines") or pl["id"] in c.spec["pipelines"]))
    part = c.spec.get("part", "")
    setup = f"""{_dim("A pipeline says what is to be done; Aviary decides how, with what is free. A run goes on when this page is closed.")}{plans or _no_pipelines()}<div id="cv-run-form"></div>""" if part != "list" else ""
    return setup + (_run_list(c.request, c.face, c.key) if part != "setup" else "")

def _run_spec(payload: dict) -> dict: return _spec(AV.lib.get("face", payload["face"]), payload["key"]) if payload.get("key") else {}
def _setups(pid: str) -> list: return [s for s in AV.lib.list("setup") if s.get("pipeline") == pid]

def _setup_row(face_id: str, pl: dict, key: str, cur: str = "") -> str:
    kw, have = {"face": face_id, "id": pl["id"], "key": key, "include": "#cv-run-f"}, _setups(pl["id"])
    opts = _options([("", "(saved set-ups)" if have else "(no saved set-ups yet)")] + [(s["id"], " - ".join(x for x in (s.get("name") or s["id"], s.get("owner", "")) if x)) for s in have], cur)
    return f"""<div class="row" style="flex-wrap:wrap"><select name="setup" class="module-select">{opts}</select>{_btn("Load", "run_setup", do="load", **kw)}{_btn("Remove", "run_setup", "ui-btn cv-danger", do="remove", confirm="Remove the chosen set-up?", **kw)}<span class="grow"></span><input name="setup_name" class="module-select" style="width:11rem" placeholder="name (optional)">{_btn("Save this set-up", "run_setup", do="save", **kw)}</div>"""

async def _run_form_html(request, face_id: str, pid: str, key: str, picked: dict = None, pins: dict = None, setup: str = "") -> str:
    pl, offers, spec = AV.lib.get("pipeline", pid), _mine(request, await _offers()), _run_spec({"face": face_id, "key": key})
    show = {**spec.get("show", {}), **spec.get("show_for", {}).get(pl["id"], {})}
    params, assets = pl.get("params") or {}, _role_assets(pl, offers, AV.lib.get("face", face_id).get("profiles", []), pins)
    draft, dpins = DRAFTS.get((_user(request), face_id, pid), ({}, {}))
    values, pins = {**{k: spec.get("inputs", {}).get(k, p.get("default")) for k, p in params.items()}, **draft, **(picked or {})}, pins if pins is not None else dpins or None
    items = next((k for k, p in params.items() if p.get("type") == "items"), None)
    fm = AV.space(values[params[items]["space_from"]])[0] if items else None
    role_level = show.get("roles", show.get("*", "shown"))
    levels = {r: show.get(f"role.{r}", role_level) for r in pl.get("roles") or {}}
    roles = "" if all(v == "fixed" for v in levels.values()) else _exposed(_role_fields(pl.get("roles") or {}, offers, "(placed when it starts)"), levels, _role_values(pins or {}), "r_", "cv-run-f")
    code, sure = _code_steps(pl), ""
    if code and not {"python" if _free_code(pl) else "python_fixed"} <= set(_may(request)): sure = _note("This pipeline runs Python code, and you are not among those who may on this portal.", True)
    elif code and not _free_code(pl): sure = _dim("Runs the Python code written into this pipeline: " + ", ".join(st["id"] for st in code) + ".") + "".join(f"""<details><summary class="cv-dim">step {_esc(st["id"])}: the code</summary><div class="quote-block mono cv-log">{_esc(st["config"]["script"])}</div></details>""" for st in code)
    elif code:
        shown = "".join(f"""<details><summary class="cv-dim">step {_esc(st["id"])}: the code</summary><div class="quote-block mono cv-log">{_esc((st.get("config") or {}).get("script") or "given when it runs")}</div></details>""" for st in code)
        sure = f"""<div class="cv-err">This pipeline runs Python code as the portal itself.{shown}<label><input type="checkbox" name="sure" value="1"> I have looked at what it runs and want it to run</label></div>"""
    upload = f"""<form class="cv-form" hx-post="{_P}/upload" hx-encoding="multipart/form-data" hx-target="#cv-run-form" hx-swap="innerHTML"><b>Bring files into {_esc(AV.lib.get("space", values[params[items]["space_from"]]).get("name") or values[params[items]["space_from"]])}</b><input type="hidden" name="face" value="{_esc(face_id)}"><input type="hidden" name="pid" value="{_esc(pid)}"><input type="hidden" name="key" value="{_esc(key)}"><input type="hidden" name="space" value="{_esc(values[params[items]["space_from"]])}"><input type="hidden" name="field" value="{_esc(items)}">{fm.folder_picker_html()}<div class="row"><input name="new_folder" class="module-select grow" placeholder="a new folder inside it (optional)"></div><div class="row"><input type="file" name="files" multiple class="module-select grow"><button type="submit" class="ui-btn">Upload</button></div></form>""" if items else ""
    return f"""<form class="cv-form" id="cv-run-f" onsubmit="return false" {_act("run_draft", face=face_id, id=pid, key=key)} hx-trigger="change delay:400ms" hx-disinherit="*"><div class="row"><b class="grow">{_esc(pl.get("name") or pl["id"])}</b><label class="cv-dim"><input type="checkbox" name="first" value="1"> go first</label>{_btn("Start", "run_start", face=face_id, id=pl["id"], key=key, include="#cv-run-f")}{_btn("Close", "run_form", face=face_id, close="1")}</div>{_dim(_esc(pl.get("objective", "")))}{_setup_row(face_id, pl, key, setup)}{_exposed(_thumbed(_param_fields(pl, assets), values[params[items]["space_from"]] if items else ""), _levels(show, params), _spread(values, params), "p_", "cv-run-f", fm)}{_masks(params, values, show)}{_unreached(offers) if pl.get("roles") else ""}{roles}{sure}</form>{upload}"""

def _thumbed(fields: list, space: str) -> list:
    for f in fields:
        if f.type == "items" and space: f.thumb_url = lambda rel, s=space: f"{_P}/thumb/{quote(s)}/{quote(rel)}"
    return fields

def _masks(params: dict, values: dict, show: dict) -> str:
    out = ""
    for k, p in params.items():
        if p.get("type") != "mask" or show.get(k) == "fixed": continue
        cid, space = f"cv-mask-{k}", values.get(params[p["over"]].get("space_from", ""), "media")
        out += f"""<div class="cv-form"><b>{_esc(p.get("label") or k)}</b>{_dim(_esc(p.get("hint", "Paint over what should change.")))}<div class="row"><label class="cv-dim">brush <input type="range" min="4" max="160" value="40" id="{cid}-size"></label><button type="button" class="ui-btn cv-small" onclick="cvMask.clear('{cid}')">Clear</button><button type="button" class="ui-btn cv-small" onclick="cvMask.erase('{cid}', this)">Erase</button></div><div style="position:relative;display:inline-block;max-width:100%"><img id="{cid}-img" style="max-width:100%;display:block" alt=""><canvas id="{cid}" style="position:absolute;left:0;top:0;width:100%;height:100%;opacity:.55;cursor:crosshair;touch-action:none"></canvas></div><input type="hidden" name="p_{k}" id="{cid}-v"><span class="cv-dim" id="{cid}-none">Pick the picture above first.</span><script>cvMask.init("{cid}", "p_{p["over"]}", "{_P}/media/{quote(space)}/")</script></div>"""
    return (_MASK_JS + out) if out else ""

_MASK_JS = """<script>window.cvMask = window.cvMask || {
  init(id, over, base) {
    const cv = document.getElementById(id), img = document.getElementById(id + "-img"), val = document.getElementById(id + "-v"), none = document.getElementById(id + "-none"), form = cv.closest("form");
    const pick = () => { const c = form.querySelector('[name="' + over + '"]:checked') || form.querySelector('[name="' + over + '"]'), v = c ? c.value : ""; if (!v.startsWith("[")) return v; try { return JSON.parse(v).find(x => /\\.(png|jpe?g|webp|gif|bmp)$/i.test(x)) || ""; } catch (e) { return ""; } };
    const load = () => { const p = pick(); if (!p) return; none.style.display = "none"; img.onload = () => { cv.width = img.naturalWidth; cv.height = img.naturalHeight; const x = cv.getContext("2d"); x.fillStyle = "#000"; x.fillRect(0, 0, cv.width, cv.height); val.value = ""; }; img.src = base + p.split("/").map(encodeURIComponent).join("/"); };
    let last = pick();
    form.addEventListener("change", e => { if (e.target.name === over) { last = pick(); load(); } });
    const watch = setInterval(() => { if (!document.body.contains(cv)) return clearInterval(watch); const p = pick(); if (p !== last) { last = p; load(); } }, 700);
    let down = false;
    const at = e => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
    const dot = e => { if (!down || !cv.width) return; const x = cv.getContext("2d"), [px, py] = at(e), s = document.getElementById(id + "-size").value * cv.width / cv.getBoundingClientRect().width; x.fillStyle = cv.dataset.erase ? "#000" : "#fff"; x.beginPath(); x.arc(px, py, s / 2, 0, 7); x.fill(); };
    cv.addEventListener("pointerdown", e => { down = true; cv.setPointerCapture(e.pointerId); dot(e); });
    cv.addEventListener("pointermove", dot);
    cv.addEventListener("pointerup", () => { down = false; val.value = cv.toDataURL("image/png"); });
    load();
  },
  clear(id) { const cv = document.getElementById(id), x = cv.getContext("2d"); x.fillStyle = "#000"; x.fillRect(0, 0, cv.width, cv.height); document.getElementById(id + "-v").value = ""; },
  erase(id, b) { const cv = document.getElementById(id); cv.dataset.erase = cv.dataset.erase ? "" : "1"; b.textContent = cv.dataset.erase ? "Paint" : "Erase"; }
};</script>"""

async def _h_run_form(request, payload, imr):
    if payload.get("close"): return imr.oob("", "cv-run-form")
    return imr.oob(await _run_form_html(request, payload["face"], payload["id"], payload.get("key", "")), "cv-run-form")

CHOSEN: dict = {}

async def _run_given(request, payload: dict, pl: dict, face: dict) -> tuple:
    spec, held, params, pins = _run_spec(payload), _held(payload, "p_"), pl.get("params") or {}, _picked(payload, pl.get("roles") or {}, "r_")
    assets = _role_assets(pl, _mine(request, await _offers()), face.get("profiles", []), pins)
    form = {**_gathered({k: v for k, v in _group(_param_fields(pl, assets)).parse(payload, "p_").items() if k in held}, params, assets), **{k: payload.get(f"p_{k}", "") for k, p in params.items() if p.get("type") == "mask"}}
    given, chosen_pins = _spec_given(request, spec, pl)
    out = {**given, **{k: v for k, v in form.items() if v not in ("", None, {}, [])}}
    for k, why in (spec.get("requires") or {}).items():
        if out.get(k) in ("", None, [], {}): raise ValueError(why)
    return out, {**chosen_pins, **pins}

def _spec_given(request, spec: dict, pl: dict) -> tuple:
    params, roles_ = pl.get("params") or {}, pl.get("roles") or {}
    return {**{k: v for k, v in spec.get("inputs", {}).items() if k in params}, **{k: CHOSEN[src](request) for k, src in spec.get("inputs_from", {}).items() if k in params}}, {r: v for r, src in spec.get("pins_from", {}).items() if r in roles_ and (v := CHOSEN[src](request))}

async def _h_run_setup(request, payload, imr):
    face, pl, do, user, chosen = AV.lib.get("face", payload["face"]), AV.lib.get("pipeline", payload["id"]), payload["do"], _user(request), payload.get("setup", "")
    again = lambda picked=None, pins=None, cur="": _run_form_html(request, face["id"], pl["id"], payload.get("key", ""), picked, pins, cur)
    sid = chosen if do != "save" else _slug(payload.get("setup_name", "")) or chosen or _slug(f"""{pl["id"]}-{time.strftime("%Y-%m-%d-%H%M")}""")
    old = AV.lib.get("setup", sid) if sid and AV.lib.has("setup", sid) else None
    if do != "save" and not old: return imr.oob(_note("Choose a saved set-up first.", True), "cv-msg")
    if do == "load": return imr.oob(await again(old.get("inputs"), old.get("pins"), sid), "cv-run-form")
    if old and old.get("owner") != user and not _admin(request): return imr.oob(_note(f"""{old.get("name") or sid} was saved by {old.get("owner") or "someone else"}.""", True), "cv-msg")
    if do == "remove":
        AV.lib.remove("setup", sid)
        return imr.oob(await again(), "cv-run-form").oob(_note(f"""Removed the set-up {old.get("name") or sid}."""), "cv-msg")
    try: given, pins = await _run_given(request, payload, pl, face)
    except BI.SettingsError as e: return imr.oob(_note(f"Not saved: {e}", True), "cv-msg")
    AV.lib.save("setup", {"id": sid, "name": payload.get("setup_name", "").strip() or (old or {}).get("name") or sid, "pipeline": pl["id"], "inputs": given, "pins": pins, "owner": (old or {}).get("owner") or user}, by=user)
    return imr.oob(await again(given, pins, sid), "cv-run-form").oob(_note(f"Saved the set-up {sid}."), "cv-msg")

async def _h_run_start(request, payload, imr):
    face, pl = AV.lib.get("face", payload["face"]), AV.lib.get("pipeline", payload["id"])
    if _code_steps(pl) and ("python" if _free_code(pl) else "python_fixed") not in _may(request): return _refused(imr, "Not started: it runs Python code, and you are not among those who may.")
    if _free_code(pl) and not payload.get("sure"): return _refused(imr, "Not started: confirm you have looked at the code.")
    try:
        given, pins = await _run_given(request, payload, pl, face)
        rid = await AV.start(pl, given, owner=_user(request), profiles=_profiles(face), pins=pins, priority=1 if payload.get("first") else 0, may=_may(request))
    except ValueError as e: return _refused(imr, f"Not started: {e}")
    DRAFTS.pop((_user(request), face["id"], pl["id"]), None)
    _changed(imr, "runs", "tessa:tasks", "tessa:status")
    return imr.oob(_note(f"Started as {rid}."), "cv-msg")

DRAFTS: dict = {}

async def _h_run_draft(request, payload, imr):
    pl = AV.lib.get("pipeline", payload["id"])
    held, params, pins = _held(payload, "p_"), pl.get("params") or {}, _picked(payload, pl.get("roles") or {}, "r_")
    assets = _role_assets(pl, _mine(request, await _offers()), AV.lib.get("face", payload["face"]).get("profiles", []), pins)
    try: DRAFTS[(_user(request), payload["face"], pl["id"])] = (_gathered({k: v for k, v in _group(_param_fields(pl, assets)).parse(payload, "p_").items() if k in held and params.get(k, {}).get("type") != "mask"}, params, assets), pins)
    except BI.SettingsError: pass
    return imr

def _refused(imr, text: str): return imr.oob(_note(text, True), "cv-msg").oob(_note(text, True), "cv-edit-msg")

async def _h_run_edit(request, payload, imr):
    old = _run(request, payload["id"])
    pid = old.plan["id"] if old.plan.get("id") and AV.lib.has("pipeline", old.plan["id"]) else ""
    if not pid: return imr.oob(_note("Its pipeline is no longer in the library.", True), "cv-msg")
    given = {k: old.data[k] for k in (AV.lib.get("pipeline", pid).get("params") or {}) if k in old.data}
    form = await _run_form_html(request, payload["face"], pid, payload.get("key", ""), given, old.meta.get("pins", {}))
    on = "" if old.meta["state"] in LIVE else f"""<div class="row"><span class="cv-dim grow">Or keep this run and go on from where it is.</span>{_btn("Go on with these", "run_amend", face=payload["face"], id=pid, rid=old.id, key=payload.get("key", ""), include="#cv-run-f")}</div>"""
    return imr.oob(UI.modal("cv-edit", "Change, then run again or go on", f"""<div id="cv-edit-msg"></div>{on}<div id="cv-run-form">{form}</div>""", width="95%", max_width="60rem"), "cv-modal")

async def _h_run_amend(request, payload, imr):
    old, face, pl = _run(request, payload["rid"]), AV.lib.get("face", payload["face"]), AV.lib.get("pipeline", payload["id"])
    try:
        given, _ = await _run_given(request, payload, pl, face)
        redo = AV.director.amend(old.id, {k: v for k, v in given.items() if k in (pl.get("params") or {})}, pl)
    except (ValueError, BI.SettingsError) as e: return _refused(imr, f"Not changed: {e}")
    await AV.go(old.id)
    _changed(imr, "runs", "tessa:tasks", "tessa:status")
    return imr.oob("", "cv-modal").oob(_note(f"""{old.id} goes on; done again: {", ".join(redo) or "nothing"}."""), "cv-msg")

async def _h_run_again(request, payload, imr):
    old = _run(request, payload["id"])
    pl = AV.lib.get("pipeline", old.plan["id"]) if old.plan.get("id") and AV.lib.has("pipeline", old.plan["id"]) else old.plan
    if _free_code(pl) and "python" not in _may(request): return imr.oob(_note("Not started: Python code not allowed.", True), "cv-msg")
    try: rid = await AV.start(pl, {k: old.data[k] for k in (pl.get("params") or {}) if k in old.data}, owner=_user(request), profiles=_profiles(old.meta.get("profiles", [])), pins=old.meta.get("pins", {}), may=_may(request), case=old.meta.get("case"))
    except ValueError as e: return imr.oob(_note(f"Not started: {e}", True), "cv-msg")
    _changed(imr, "runs", "tessa:tasks", "tessa:status")
    return imr.oob(_note(f"Started again as {rid}."), "cv-msg")

async def _h_run_go(request, payload, imr):
    await AV.go(_run(request, payload["id"]).id)
    return _changed(imr, "runs", "tessa:tasks", "tessa:status")

async def _h_run_stop(request, payload, imr):
    AV.director.stop(_run(request, payload["id"]).id, now=bool(payload.get("now")))
    _changed(imr, "runs", "tessa:tasks", "tessa:status")
    return imr.oob(_note("Stopping now." if payload.get("now") else "Stopping."), "cv-msg")

async def _h_run_remove(request, payload, imr):
    for rid in (payload.get("ids") or payload["id"]).split(","):
        try: AV.director.remove(_run(request, rid).id)
        except (ValueError, KeyError) as e: return imr.oob(_note(str(e), True), "cv-msg")
    return _changed(imr, "runs", "tessa:tasks", "tessa:status")

def _step_states(r) -> dict:
    v, have = r.view(), r.have()
    nxt = set(v["course"][0]) if v["course"] else set()
    return {s["id"]: "done" if "@" + s["id"] in have or (r.meta["state"] == "done" and s["id"] not in v["unreached"]) else "running" if s["id"] in v["busy"] else "unreached" if s["id"] in v["unreached"] else "next" if s["id"] in nxt else "waiting" for s in r.plan["steps"]}

def _run_view(r, request=None) -> str:
    states = _step_states(r)
    kept = {unquote(f.stem) for f in (r.dir / "kept").glob("*.json")}
    where = lambda s: states[s["id"]]
    bound = "".join(f"""<div class="cv-dim"><b>{_esc(role)}</b>: <span class="mono">{_esc(b.get("asset"))}</span> on {_esc(b.get("provider"))}. {_esc(b.get("will", ""))}</div>""" for role, b in (r.meta.get("bound") or {}).items() if b)
    steps = "".join(f"""<tr><td class="mono">{_esc(s["id"])}</td><td>{_esc(s["type"])}</td><td class="{_STATE.get(where(s), "")}">{where(s)}</td><td>{"kept" if "@" + s["id"] in kept else ""}</td></tr>""" for s in r.plan["steps"])
    start = set(r.plan.get("params") or {}) | set(r.plan.get("data") or {})
    keys = "".join(f"""<tr><td class="mono">{_esc(k)}</td><td>{_long(val, 400)}</td></tr>""" for k, val in r.data.items() if not k.startswith("@") and k not in start)
    again = _btn("It may run again", "run_decide", id=r.id, step=r.meta.get("held_at", "")) if r.meta["state"] == "held" else ""
    subs = "".join(f"""<div class="row cv-dim"><span class="mono grow">{_esc(c.id.split("~", 1)[1])}</span><span class="chip {_STATE.get(c.meta["state"], "")}">{_esc(c.meta["state"])}</span>{_btn("Open", "run_view", "ui-btn cv-small", id=c.id)}</div>""" for c in sorted(AV.director.runs.values(), key=lambda c: c.meta["created"]) if c.meta.get("parent") == r.id)
    up = _btn("Up", "run_view", id=r.meta["parent"]) if r.meta.get("parent") else ""
    journal = [ln for ln in (r.dir / "journal.jsonl").read_text().splitlines() if json.loads(ln)["what"] not in ("round", "check")]
    trace = BESIDE["trace_view"].run_trace(r)
    trace_sec = f"""<b>Agentic steps &amp; trace</b>{BESIDE["trace_view"].progress(r)}{trace}""" if (trace or BESIDE["trace_view"].writing(r)) else ""
    pipe_sec = f"""<details id="cv-rv-pipe-{_elid(r.id)}"{"" if trace_sec else " open"}><summary class="cv-dim">Pipeline breakdown &amp; results ({len(r.plan["steps"])} pipeline step(s))</summary><b>Roles</b>{bound or _dim("none placed yet")}{BESIDE["flow_view"].run_picture(request, r) if request else ""}<b>Pipeline steps</b><table class="cv-tbl"><tr><th>step</th><th>type</th><th>state</th><th></th></tr>{steps}</table>{"<b>Runs its steps made</b>" if subs else ""}{subs}<b>Results</b><table class="cv-tbl">{keys}</table><b>Journal</b><div class="quote-block mono cv-log">{_esc(chr(10).join(journal[-12:]))}</div></details>"""
    live = f"""hx-get="{_P}/run_view?id={quote(r.id)}" hx-trigger="every 3s" hx-swap="outerHTML" """ if r.meta["state"] in LIVE else ""   # draws itself again while it runs
    stop = _btn("Stop now", "run_stop", "ui-btn cv-danger", id=r.id, now="1") if live else _btn("Go on", "run_go", id=r.id, title="Goes on from where it stopped") if r.meta["state"] in ("interrupted", "stopped", "failed") else ""
    return f"""<div class="cv-sec" id="cv-rv-{_elid(r.id)}" {live}><div class="row"><b class="grow">{_esc(r.meta.get("label") or r.plan.get("name") or r.id)}</b><span class="chip {_STATE.get(r.meta["state"], "")}">{_esc(r.meta["state"])}</span></div><div class="row">{stop}{again}{up}{_btn("Refresh", "run_view", id=r.id)}{_btn("Close", "run_view", id=r.id, close="1")}</div>{_dim(_esc(r.id) + " | " + _esc(r.meta.get("owner", "")))}{_note(r.meta["error"], True) if r.meta.get("error") else ""}{trace_sec}{pipe_sec}</div>"""

OPEN_RUN: dict = {}   # user -> the run open in their bottom bar, so that the bar can draw itself again without closing it

async def _h_run_view(request, payload, imr):
    h = "" if payload.get("close") else _run_view(_run(request, payload["id"]), request)
    if payload.get("close"): OPEN_RUN.pop(_user(request), None)
    elif payload.get("bottom") or _user(request) in OPEN_RUN: OPEN_RUN[_user(request)] = payload["id"]
    imr.oob(h, "cv-run-view")
    if h and payload.get("bottom"):
        imr.oob("""<script>window.UI_toggleToolbar && UI_toggleToolbar('cv-bottombar', true);</script>""", "cv-sig")
    return imr

async def _h_run_decide(request, payload, imr):
    r = _run(request, payload["id"])
    AV.director.decide(r.id, payload["step"], again=True)
    await AV.go(r.id)
    return imr.oob(_run_view(r, request), "cv-run-view")

# --- Panel: review ---

def _muninn_review_html(face_id: str, owner: str) -> str:
    """Renders pending Muninn new-project bundles and grouped per-project file proposals (with Accept all / Decline all + per-file actions)."""
    try: from tools.muninn import projects as PR
    except ImportError: return ""
    pend = PR.all_pending(owner)
    out = ""
    for r in pend.get("new_projects") or []:
        fdict = r.get("files") or {}
        sc = r.get("scope") or ("common" if str(r.get("slug", "")).startswith("common/") else "user")
        sc_lbl = "Common (_common/projects)" if sc == "common" else f'Personal (_users/{r.get("owner") or "owner"}/projects)'
        f_prev = "".join(f"""<details><summary class="mono cv-dim">{_esc(rel)} ({len(txt)} chars)</summary><pre class="quote-block mono pre-wrap">{_esc(txt[:4000])}</pre></details>""" for rel, txt in sorted(fdict.items()))
        out += f"""<div class="list-row"><div class="row"><span class="chip cv-mid">New project ({len(fdict)} file(s))</span><span class="chip">{_esc(sc_lbl)}</span><b class="grow">{_esc(r.get("name") or r["slug"])}</b><span class="mono cv-dim">{_esc(r["slug"])}</span></div>{_dim(f'by {r.get("by", "")} - {r.get("why") or r.get("about") or ""}')}{f_prev}<div class="row" style="gap:.3rem;margin-top:.25rem">{_btn("Accept project & files", "review_project", "ui-btn cv-small", face=face_id, kind="new", pid=r["id"], accept="1")}{_btn("Decline", "review_project", "ui-btn cv-small cv-danger", face=face_id, kind="new", pid=r["id"], accept="0")}</div></div>"""
    # Group pending Muninn file proposals by project so whole sub-agent batches can be approved in one click or file-by-file
    by_proj = {}
    for r in pend.get("file_proposals") or []:
        by_proj.setdefault(r["slug"], []).append(r)
    for slug, items in by_proj.items():
        pname = items[0].get("project_name") or slug
        grp_btns = f"""{_btn(f"Accept all ({len(items)})", "review_project", "ui-btn cv-small", face=face_id, kind="group", slug=slug, accept="1")}{_btn("Decline all", "review_project", "ui-btn cv-small cv-danger", face=face_id, kind="group", slug=slug, accept="0")}""" if len(items) > 1 else ""
        rows = ""
        for r in items:
            rows += f"""<div class="list-row" style="margin-left:.3rem"><div class="row"><b class="mono grow">{_esc(r["file"])}</b><span class="chip">{_esc(r.get("by") or "collaborator")}</span></div>{_dim(r.get("why") or "")}<div class="row" style="gap:.3rem;margin-top:.2rem">{"".join(_btn(l, "review_look", "ui-btn cv-small", slug=slug, pid=r["id"], how=h, title=t) for l, h, t in (("Changes", "tracked", "The text as it will be, with what changed marked in it"), ("Final", "final", "The file as it will be")))}<span class="grow"></span>{_btn("Accept", "review_project", "ui-btn cv-small", face=face_id, kind="file", slug=slug, pid=r["id"], accept="1")}{_btn("Decline", "review_project", "ui-btn cv-small cv-danger", face=face_id, kind="file", slug=slug, pid=r["id"], accept="0")}</div><div id="cv-look-{r["id"]}"></div></div>"""
        out += f"""<details class="list-row" open><summary class="row"><span class="chip cv-mid">Project: {_esc(pname)}</span><span class="mono cv-dim grow">{_esc(slug)} ({len(items)} file(s))</span>{grp_btns}</summary>{rows}</details>"""
    return out

def _space_owners_for_review(sp: dict, user: str, is_admin: bool) -> list:
    """Resolves owner list for a library space: [""] for shared spaces; [user] (or all pending owners for admin) for {owner}-templated spaces like `mine`."""
    if "{owner}" not in str(sp.get("root") or ""): return [""]
    owners = [user] if user else []
    if is_admin:
        base = AV.data / "proposals" / sp["id"]
        if base.is_dir():
            for d in sorted(x for x in base.iterdir() if x.is_dir() and not x.name.startswith(".")):
                if d.name not in owners: owners.append(d.name)
    return owners

async def p_review(c) -> str:
    user, is_adm, compact = _user(c.request), _admin(c.request), bool(c.spec.get("compact"))
    out = ""
    if not c.spec.get("spaces"):
        out += _muninn_review_html(c.face["id"], "" if is_adm else user)
    for sp in AV.lib.list("space"):
        if c.spec.get("spaces") and sp["id"] not in c.spec["spaces"]: continue
        for ow in _space_owners_for_review(sp, user, is_adm):
            root_str = str(sp["root"]).replace("{owner}", ow) if ow else str(sp["root"])
            if not Path(root_str).is_dir():
                if not compact: out += _dim(f"""{_esc(sp.get("name") or sp["id"])}: its folder {_esc(root_str)} does not exist on this portal""")
                continue
            try: shadow = AV.space(sp["id"], ow)[1]
            except Exception: continue
            pend = shadow.pending()
            if compact and not pend: continue
            lbl = f"""{sp.get("name") or sp["id"]}{f" ({ow})" if ow else ""}"""
            grp_btns = f"""{_btn(f"Accept all ({len(pend)})", "review_batch", "ui-btn cv-small", face=c.face["id"], space=sp["id"], owner=ow, action="accept")}{_btn("Decline all", "review_batch", "ui-btn cv-small cv-danger", face=c.face["id"], space=sp["id"], owner=ow, action="reject")}""" if len(pend) > 1 else ""
            extra = {"space": sp["id"], "owner": ow, "face": c.face["id"], "branch": IM.branch_id, "lvl": 1}
            out += f"""<details class="list-row" open><summary class="row"><span class="chip cv-mid">{_esc(lbl)}</span><span class="mono cv-dim grow">{_esc(root_str)} ({len(pend)} pending)</span>{grp_btns}</summary>{BI.shadow_review_html(shadow, "corvid_review", extra)}</details>"""
    return out or _dim("No pending proposals." if compact else "no spaces in the library")

def _may_review_space(request, space_id: str, ow: str) -> bool:
    if _admin(request): return True
    return bool(ow and ow == _user(request))

def _force_reject_shadow(shadow, target_path: str) -> bool:
    """Rejects a Space proposal and falls back to scanning shadow.dir by normalized path so mismatched slash/hash entries can NEVER reappear after reload."""
    ok = bool(shadow.reject(target_path))
    norm = lambda s: str(s or "").replace("\\", "/").lstrip("./")
    want = norm(target_path)
    if getattr(shadow, "dir", None) and Path(shadow.dir).is_dir():
        for jf in list(Path(shadow.dir).glob("*.json")):
            try:
                e = json.loads(jf.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            if norm(e.get("path")) == want:
                jf.unlink(missing_ok=True)
                jf.with_suffix(".bin").unlink(missing_ok=True)
                ok = True
    return ok

def _compact_muninn_jsonl(path: Path, pid: str, status: str):
    """Safely rewrites a Muninn proposals .jsonl (fixing any missing trailing newline / duplicate pending id) so declined proposals stay gone across reloads."""
    if not path.is_file(): return
    rows = {}
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = ln.strip()
        if not ln: continue
        try:
            r = json.loads(ln)
            if r.get("id"): rows[r["id"]] = r
        except Exception:
            continue
    if pid in rows and rows[pid].get("status") == "pending":
        rows[pid] = {**rows[pid], "status": status}
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(v, ensure_ascii=False) + "\n" for v in rows.values()), encoding="utf-8")
        tmp.replace(path)

async def _h_review(request, payload, imr):
    ow = str(payload.get("owner") or "")
    if not _may_review_space(request, payload["space"], ow): return imr.oob(_note("Only the space owner or a portal admin accepts or rejects changes here.", True), "cv-msg")
    shadow = AV.space(payload["space"], ow)[1]
    if payload["action"] == "diff": return imr.oob(BI.shadow_view(shadow, payload["path"], payload.get("how") or "tracked"), payload["diff_target"])
    if payload["action"] == "accept":
        done = shadow.accept(payload["path"], force=bool(payload.get("force")))
    else:
        done = _force_reject_shadow(shadow, payload["path"])
    _changed(imr, "review", "approvals")
    return imr.oob(_note(f"""{payload["path"]}: {payload["action"]}ed.""" if done else f"""{payload["path"]}: could not {payload["action"]} (stale or already removed).""", not done), "cv-msg")

async def _h_review_batch(request, payload, imr):
    ow, act = str(payload.get("owner") or ""), payload.get("action")
    if not _may_review_space(request, payload["space"], ow): return imr.oob(_note("Only the space owner or a portal admin accepts or rejects changes here.", True), "cv-msg")
    shadow = AV.space(payload["space"], ow)[1]
    ok_n = skip_n = 0
    for e in list(shadow.pending()):
        done = shadow.accept(e["path"], force=False) if act == "accept" else _force_reject_shadow(shadow, e["path"])
        if done: ok_n += 1
        else: skip_n += 1
    _changed(imr, "review", "approvals")
    tail = f" ({skip_n} skipped - file changed since proposed, review individually)" if skip_n else ""
    return imr.oob(_note(f"""{payload["space"]}: {ok_n} file(s) {act}ed{tail}."""), "cv-msg")

async def _h_review_look(request, payload, imr):
    """One pending project file, as the final text with its changes marked in it, or as it will be."""
    from tools.muninn import projects as PR
    user, slug = _user(request), payload["slug"]
    r = next(x for x in PR.proposals(slug, "pending", who=user) if x["id"] == payload["pid"])
    old = PR.read(slug, r["file"], user) if r["file"] in PR.files(slug, user) else ""
    return imr.oob(BI.TRACKED_CSS + (BI.tracked_html(old, r["text"]) if payload.get("how") != "final" else f"""<div class="tc-text">{_esc(r["text"])}</div>"""), f"""cv-look-{r["id"]}""")

async def _h_review_project(request, payload, imr):
    from tools.muninn import projects as PR
    user, accept = _user(request), str(payload.get("accept", "1")) in ("1", "true", "True")
    st_lbl = "accepted" if accept else "declined"
    try:
        kind = payload.get("kind")
        if kind == "new":
            res = PR.answer_new(payload["pid"], accept, user)
            if hasattr(PR, "_pending_path"):
                _compact_muninn_jsonl(PR._pending_path(), payload["pid"], st_lbl)
            msg = f"""Project {res["slug"]}: {res["done"]}."""
            if accept:
                COLLAB.ensure_overlay(user, res["slug"], payload.get("face") or "")
        elif kind == "group":
            slug = payload["slug"]
            items = PR.proposals(slug, "pending", who=user)
            for r in items:
                PR.answer(slug, r["id"], accept, user)
                if hasattr(PR, "_dir"):
                    _compact_muninn_jsonl(PR._dir(slug) / ".muninn" / "proposals.jsonl", r["id"], st_lbl)
            msg = f"""Project {slug}: {len(items)} proposal(s) {st_lbl}."""
        else:
            slug, pid = payload["slug"], payload["pid"]
            res = PR.answer(slug, pid, accept, user)
            if hasattr(PR, "_dir"):
                _compact_muninn_jsonl(PR._dir(slug) / ".muninn" / "proposals.jsonl", pid, st_lbl)
            msg = f"""Project {slug} proposal: {res["done"]}."""
        _changed(imr, "review", "approvals", "projects")
        return imr.oob(_note(msg), "cv-msg")
    except Exception as e:
        return imr.oob(_note(str(e), True), "cv-msg")

# --- Panels: conversation, conversations, roles, params ---

def _talk_dir(user: str) -> Path: return DATA / "conversations" / user
def _tpath(user: str, cid: str) -> Path: return COLLAB.path(cid) if COLLAB.is_stream(cid) else _talk_dir(user) / f"{cid}.json"
def _talk(user: str, cid: str) -> dict: return json.loads(_tpath(user, cid).read_text())
def _talk_save(user: str, t: dict): BI.write_json_atomic(_tpath(user, t["id"]), t)
def _files(user: str) -> list: return [*_talk_dir(user).glob("*.json"), *COLLAB.files(user)]
def _talks(user: str, face_id: str) -> list: return sorted((t for t in (json.loads(f.read_text()) for f in _talk_dir(user).glob("*.json")) if t["face"] == face_id), key=lambda t: t["changed"], reverse=True)
def _talk_new(user: str, face_id: str) -> dict:
    t = {"id": uuid.uuid4().hex[:10], "face": face_id, "title": "New conversation", "messages": [], "pins": {}, "pending": "", "changed": time.time()}
    _talk_dir(user).mkdir(parents=True, exist_ok=True)
    _talk_save(user, t)
    return t

def _cid_key(face_id: str) -> str: return f"cid_{face_id}"
def _current(request, face: dict, tab: dict) -> dict:
    user = _user(request)
    lay = _layout(face, tab or {})
    has_stream_here = any(sp.get("panel") == "stream" for r in ("right", "main", "left") for sp in lay.get(r, []))
    has_conv_here = any(sp.get("panel") == "conversation" for r in ("main", "right", "left") for sp in lay.get(r, []))
    if has_stream_here or (not has_conv_here and COLLAB._spec(face)):
        if (s := COLLAB.stream_of(face, user=user, ident_id=(tab or {}).get("identity", ""))):
            return s
    vid = lay.get("id", "") if _views(face) else ""
    tkey = f"""{face["id"]}:{vid}""" if (vid and face["id"] == "athena") else face["id"]
    all_ = _talks(user, tkey)
    t = next((x for x in all_ if x["id"] in ((tab or {}).get(_cid_key(face["id"])), (tab or {}).get("cid"))), None)
    if t: return t
    if all_: return all_[0]
    nt = _talk_new(user, tkey)
    if vid:
        nt["view"] = vid
        _talk_save(user, nt)
    return nt
def _opens(face_id: str, cid: str) -> dict: return {"id": _host(face_id), _cid_key(face_id): cid}
def _working(t: dict) -> bool: return bool(t["pending"]) and t["pending"] in AV.director.runs and AV.director.runs[t["pending"]].meta["state"] in LIVE
def _stop_vals(cid: str) -> dict: return {"type": "corvid_stop", "cid": cid, "lvl": 1, "branch": IM.branch_id}

async def p_conversation(c) -> str:
    t = _current(c.request, c.face, c.tab)
    head = f"""<b>{_esc(t["title"])}</b> {BESIDE["status_view"].prepare(c.face["id"], t["id"])}"""
    csp = _conv_spec(c.face, c.tab, t)
    return f"""<div class="cv-chat">{_cm(c.face["id"]).shell(t["id"], _acted(t), user=c.request.state.user, header_html=head, is_working=_working(t), stop_intent=_stop_vals(t["id"]), think=_think_now(csp, t), voice_opts=MEDIA.voice_opts(csp, t), extra_footer=MEDIA.attach_html(t["id"]) if csp.get("attach", True) else "")}</div>"""

def _talk_row(face_id: str, t: dict, cur: str) -> str:
    return f"""<div class="list-row row cv-talk{" cv-on" if t["id"] == cur else ""}" id="cv-talk-row-{t["id"]}" data-find="{_esc((t["title"] + " " + t.get("folder", "")).lower())}"><span class="grow cv-link" {_act("open_tab", **_opens(face_id, t["id"]))}><span id="cv-talk-title-{t["id"]}">{_esc(t["title"])}</span>{_dim(_when(t["changed"]))}</span>{_btn("&#x22EF;", "talk_meta", "ui-btn cv-small", title="Rename, folder, branch, delete", face=face_id, cid=t["id"])}</div>"""

_FIND_JS = """<script>window.cvTalkFind = window.cvTalkFind || function(inp){var q=(inp.value||'').toLowerCase(), box=inp.closest('.cv-talks'); box.querySelectorAll('.cv-talk').forEach(function(r){r.style.display=r.dataset.find.indexOf(q)>=0?'':'none';}); box.querySelectorAll('details.cv-folder').forEach(function(d){if(q)d.open=true;});};</script>"""

async def p_conversations(c) -> str:
    cur, talks = _current(c.request, c.face, c.tab)["id"], _talks(_user(c.request), c.face["id"])
    loose = "".join(_talk_row(c.face["id"], t, cur) for t in talks if not t.get("folder"))
    folders = sorted({t["folder"] for t in talks if t.get("folder")}, key=str.lower)
    fold = lambda name: f"""<details class="cv-folder list-row" id="{_elid("cv-fold-" + c.face["id"] + "-" + name)}" {"open" if any(t["id"] == cur and t.get("folder") == name for t in talks) else ""}><summary class="row"><b class="grow">&#x1F4C1; {_esc(name)}</b><span class="cv-dim">{sum(t.get("folder") == name for t in talks)}</span></summary>{"".join(_talk_row(c.face["id"], t, cur) for t in talks if t.get("folder") == name)}</details>"""
    return f"""<div class="cv-talks"><div class="row">{_btn("New conversation", "talk_new", face=c.face["id"])}<input class="module-select grow" placeholder="find by title or folder" oninput="cvTalkFind(this)"></div>{"".join(fold(n) for n in folders)}{loose}</div>{_FIND_JS}"""

def _folders(user: str, face_id: str) -> list: return sorted({t["folder"] for t in _talks(user, face_id) if t.get("folder")}, key=str.lower)

async def _h_talk_meta(request, payload, imr):
    t, user = _talk(_user(request), payload["cid"]), _user(request)
    opts = _option("", "(no folder)", t.get("folder", "")) + "".join(_option(f, f, t.get("folder", "")) for f in _folders(user, t["face"]))
    fid = f"""cv-tm-{t["id"]}"""
    form = f"""<form id="{fid}" class="cv-form" style="width:100%" onsubmit="return false"><input name="title" class="module-select" style="width:100%" value="{_esc(t["title"])}"><div class="row"><select name="folder" class="module-select grow">{opts}</select><input name="new_folder" class="module-select grow" placeholder="or a new folder"></div><div class="row">{_btn("Save", "talk_meta_save", face=payload["face"], cid=t["id"], include="#" + fid)}{_btn("Another attempt", "talk_branch", face=payload["face"], cid=t["id"])}<span class="grow"></span>{_btn("Delete", "talk_del", "ui-btn cv-small cv-danger", face=payload["face"], cid=t["id"], confirm="Delete this conversation?")}{_btn("Cancel", "talk_meta_save", "ui-btn cv-small", face=payload["face"], cid=t["id"], cancel="1")}</div></form>"""
    return imr.oob(form, f"""cv-talk-row-{t["id"]}""")

async def _left(request, imr): return imr.oob(await _region(request, _tabs(await TM._load(request)), "left"), "cv-left")

async def _h_talk_meta_save(request, payload, imr):
    user = _user(request)
    t = _talk(user, payload["cid"])
    if not payload.get("cancel"):
        _talk_save(user, {**t, "title": (payload.get("title") or "").strip() or t["title"], "folder": (payload.get("new_folder") or "").strip() or payload.get("folder") or ""})
        imr.oob(_esc((payload.get("title") or "").strip() or t["title"]), f"""cv-talk-title-{t["id"]}""")
    return await _left(request, imr)

def _free_title(user: str, face_id: str, title: str) -> str:
    base, have = re.sub(r" -\d+$", "", title), {t["title"] for t in _talks(user, face_id)}
    return next(f"{base} -{n}" for n in range(2, 10000) if f"{base} -{n}" not in have)

async def _h_talk_branch(request, payload, imr):
    user = _user(request)
    t = _talk(user, payload["cid"])
    upto = next((i for i, m in enumerate(t["messages"]) if m.get("id") == payload.get("mid")), len(t["messages"]) - 1)
    new = {**t, "id": uuid.uuid4().hex[:10], "title": _free_title(user, t["face"], t["title"]), "messages": [{**m, "id": uuid.uuid4().hex[:8]} for m in t["messages"][:upto + 1]], "pending": "", "changed": time.time(), "from": t["id"]}
    _talk_save(user, new)
    return await _show(request, imr, t["face"], new["id"])

async def p_roles(c) -> str:
    conv, t = _conv_spec(c.face), _current(c.request, c.face, c.tab)
    pl, offers = AV.lib.get("pipeline", _pipe(conv, t)) if AV.lib.has("pipeline", _pipe(conv, t)) else None, _mine(c.request, await _offers())
    if not pl: return _no_pipelines()
    NV, pls = BESIDE["needs_view"], _conv_pipes(conv, t)
    voiced = conv.get("speak") and any(p["id"] == conv["speak"] and "voice" in (p.get("roles") or {}) for p in pls)
    roles = {r: need for p in pls for r, need in (p.get("roles") or {}).items() if not (voiced and r == "voice" and p["id"] == conv["speak"]) and not need.get("own_first") and not need.get("pinned_only")}
    got = {r: await NV.now(next(p["id"] for p in pls if r in (p.get("roles") or {})), r, need, _user(c.request), c.face.get("profiles", [])) for r, need in roles.items()}
    def usual(r):
        g = got[r]
        return "placed when it starts (being placed now ...)" if g.get("pending") else "placed when it starts: nothing can do it now" if g.get("error") else f"""placed when it starts (now: {g["asset"]} on {(AV.lib.get("provider", g["provider"]) if AV.lib.has("provider", g["provider"]) else {}).get("name") or g["provider"]})"""
    fields = _role_fields(roles, offers, "")
    for f in fields: f.options, f.hx_intent, f.hx_target = [("", usual(f.name)), *f.options[1:]] if f.type == "select" else f.options, "corvid_pin", "none"
    return f"""{_unreached(offers)}<form onsubmit="return false"><input type="hidden" name="cid" value="{_esc(t["id"])}"><input type="hidden" name="pipeline" value="{_esc(",".join(p["id"] for p in pls))}">{_group(fields).render(_role_values(_pins(conv, t)), name_prefix="r_")}</form>{_dim("A choice here is a pin: it holds for this conversation.")}"""

async def p_params(c) -> str:
    conv, t = _conv_spec(c.face), _current(c.request, c.face, c.tab)
    if not AV.lib.has("pipeline", _pipe(conv, t)): return _no_pipelines()
    pl, pick = AV.lib.get("pipeline", _pipe(conv, t)), _pipe_pick(c.face, conv, t)
    own, params = t.get("inputs", {}), {k: v for k, v in (pl.get("params") or {}).items() if k != "messages" and not v.get("internal")}
    assets = _role_assets(pl, _mine(c.request, await _offers()), c.face.get("profiles", []), _pins(conv, t))
    levels = _levels(conv.get("show", {}), params)
    if all(v == "fixed" for v in levels.values()): return pick + _dim("This face keeps its own values for everything.")
    pick += f"""<form class="row" id="cv-mode-f" onsubmit="return false"><input name="mode_name" class="module-select grow" placeholder="name for a new mode">{_btn("Save as a mode", "mode_save", face=c.face["id"], cid=t["id"], include="#cv-mode-f")}</form>""" if _admin(c.request) and conv.get("modes") == "*" else ""
    back = _btn("Back to the face's", "param_save", face=c.face["id"], cid=t["id"], clear="1") if own else ""
    to_face = _btn("Use these in every conversation of this face", "param_save", face=c.face["id"], cid=t["id"], to_face="1", include="#cv-param-f", confirm="Use these values for every conversation of this face?") if _admin(c.request) and not COLLAB.is_stream(t["id"]) else ""
    values = {k: own.get(k, _base(conv, t).get(k, v.get("default"))) for k, v in params.items()}
    return f"""{pick}<form id="cv-param-f" onsubmit="return false" hx-trigger="change" {_act("param_save", face=c.face["id"], cid=t["id"], auto="1")}>{_exposed(_param_fields({"params": params}, assets), levels, _spread(values, params), "p_", "cv-param-f")}</form><div class="row">{BESIDE["sent_view"].link(t["id"])}</div><div id="cv-sent"></div><div id="cv-param-said">{_dim(_esc(_set_here(own, params)))}</div><div class="row">{back}{to_face}</div>"""

def _set_here(own: dict, params: dict) -> str:
    changed = {k: v for k, v in own.items() if k in params and v not in ("", None, [], {})}
    return "Changed for this conversation: " + ", ".join(f"""{params[k].get("label") or k}: {_shown(v)}""" for k, v in changed.items()) if changed else "All as the face sets them."

async def _h_param_save(request, payload, imr):
    user, face = _user(request), AV.lib.get("face", payload["face"])
    t, conv = _talk(user, payload["cid"]), _conv_spec(face)
    pl = AV.lib.get("pipeline", _pipe(conv, t))
    params, assets = {k: v for k, v in (pl.get("params") or {}).items() if k != "messages" and not v.get("internal")}, _role_assets(pl, _mine(request, await _offers()), face.get("profiles", []), _pins(conv, t))
    vals = _gathered({k: v for k, v in _group(_param_fields({"params": params}, assets)).parse(payload, "p_").items() if k in _held(payload, "p_")}, params, assets)
    if payload.get("to_face"):
        if not _admin(request): return imr.oob(_note("Only a portal admin changes a face.", True), "cv-msg")
        conv["inputs"] = {**conv.get("inputs", {}), **vals}
        AV.lib.save("face", {k: v for k, v in face.items() if k not in ("modified", "by")}, by=user)
    kept = {} if payload.get("clear") or payload.get("to_face") else {k: v for k, v in vals.items() if v != _base(conv, t).get(k, params[k].get("default"))}
    _talk_save(user, {**t, "inputs": {**{k: v for k, v in t.get("inputs", {}).items() if k not in params}, **kept}})
    if payload.get("auto"): return imr.oob(_dim(_esc(_set_here(kept, params))), "cv-param-said")
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right")

def _pipe_pick(face: dict, conv: dict, t: dict) -> str:
    if i := _identity(conv): return _dim(f"""Answering as {_esc(i.get("name") or conv["identity"])}: {_esc(_mode(conv, t).get("name") or AV.lib.get("pipeline", _pipe(conv, t)).get("name") or _pipe(conv, t))}.""")
    ids, modes = [conv["pipeline"]] + [i for i in conv.get("pipelines", []) if i != conv["pipeline"] and AV.lib.has("pipeline", i)], _modes(conv, face["id"])
    fm = [BI.SettingField("mode", "Mode", "select", options=[("", "(none: as set below)")] + [(m["id"], m.get("name") or m["id"]) for m in modes], hint=_mode(conv, t).get("about") or "", hx_intent="corvid_talk_mode", hx_target="none")] if modes else []
    fp = [BI.SettingField("pipeline", "What answers", "select", options=[(i, AV.lib.get("pipeline", i).get("name") or i) for i in ids], hx_intent="corvid_talk_pipe", hx_target="none")] if len(ids) > 1 and not _mode(conv, t) else []
    return f"""<form onsubmit="return false"><input type="hidden" name="cid" value="{_esc(t["id"])}"><input type="hidden" name="face" value="{_esc(face["id"])}">{_group([*fm, *fp]).render({"pipeline": _pipe(conv, t), "mode": _mode(conv, t).get("id", "")})}</form>""" if fm or fp else ""

async def _h_talk_mode(request, payload, imr):
    user = _user(request)
    t, conv = _talk(user, payload["cid"]), _conv_spec(AV.lib.get("face", payload["face"]))
    if not payload.get("mode") or payload["mode"] in [m["id"] for m in _modes(conv, payload["face"])]: _talk_save(user, {**t, "mode": payload.get("mode", ""), "pipeline": "", "inputs": {}, "pins": {}})
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right")

async def _h_mode_save(request, payload, imr):
    if not _admin(request): return imr.raw(_chat_note(payload["cid"], "Only a portal admin saves a mode."))
    user, face = _user(request), AV.lib.get("face", payload["face"])
    t, conv, name = _talk(user, payload["cid"]), _conv_spec(face), payload.get("mode_name", "").strip()
    if not _slug(name): return imr.raw(_chat_note(t["id"], "Give the mode a name first."))
    AV.lib.save("mode", {"id": _slug(name), "name": name, "pipeline": _pipe(conv, t), "inputs": {**(_mode(conv, t).get("inputs") or {}), **t.get("inputs", {})}, "pins": _pins(conv, t), "faces": []}, by=user)
    _talk_save(user, {**t, "mode": _slug(name), "pipeline": "", "inputs": {}, "pins": {}})
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right").raw(_chat_note(t["id"], _esc(f"Saved the mode {name}.")))

async def _h_talk_pipe(request, payload, imr):
    user = _user(request)
    t, conv = _talk(user, payload["cid"]), _conv_spec(AV.lib.get("face", payload["face"]))
    if payload.get("pipeline") in [conv["pipeline"], *conv.get("pipelines", [])]: _talk_save(user, {**t, "pipeline": payload["pipeline"], "inputs": {}, "pins": {}})
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right")

async def _h_pin(request, payload, imr):
    t = _talk(_user(request), payload["cid"])
    pls = [AV.lib.get("pipeline", i) for i in payload["pipeline"].split(",") if AV.lib.has("pipeline", i)]
    pl = pls[0]
    t["pins"] = _picked(payload, {r: need for p in pls for r, need in (p.get("roles") or {}).items()}, "r_")
    _talk_save(_user(request), t)
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right") if any(p.get("type") == "options" for p in (pl.get("params") or {}).values()) else imr

async def _show(request, imr, face_id: str, cid: str): return await IM.scripts["corvid_open_tab"][0](request, _opens(face_id, cid), imr)
async def _h_talk_new(request, payload, imr): return await _show(request, imr, payload["face"], _talk_new(_user(request), payload["face"])["id"])

async def _h_talk_del(request, payload, imr):
    (_talk_dir(_user(request)) / f"""{payload["cid"]}.json""").unlink()
    return await _show(request, imr, payload["face"], "")

def _msg(role: str, text: str, **more) -> dict: return {"id": uuid.uuid4().hex[:8], "role": role, "content": text, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"), **more}
def _acted(t: dict) -> list: return [{**m, "actions": [*(m.get("actions") or []), {"vals": {"type": "corvid_talk_branch", "cid": t["id"], "mid": m["id"], "face": t["face"], "lvl": 1}, "title": "Another attempt from here", "icon": "&#x2442;"}]} if m.get("id") and not COLLAB.is_stream(t["id"]) else m for m in t["messages"]]
def _msgs_html(t: dict, user: str) -> str: return COLLAB.earlier_html(t, user) + _drawn(t, COLLAB.shown(t, user), user)
def _drawn(t: dict, messages: list, user: str) -> str: return _cm(t["face"]).render_messages(_acted({**t, "messages": messages}), viewer_name=user, owns_conversation=bool(ENV.get("services", {}).get("scope", {}).get("admin", lambda u: False)(user)))
def _find(user: str, mid: str) -> tuple:
    for t in (json.loads(f.read_text()) for f in _files(user)):
        for i, m in enumerate(t["messages"]):
            if m["id"] == mid: return t, i
    raise KeyError(mid)

async def _exec_reply(user: str, cid: str, text: str, badge: str = "executive"):
    """Delivers an immediate reply or status update from the executive loop straight into the user's stream."""
    t = _talk(user, cid)
    face_id_real = str(t.get("face") or "").split(":", 1)[0]
    face = AV.lib.get("face", face_id_real) if AV.lib.has("face", t.get("face", "")) else {"id": t.get("face", ""), "name": "Executive"}
    m = _msg("assistant", MEDIA.plain(text), persona_name=f"""{face.get("name") or face["id"]} (exec)""", badge=badge, **COLLAB.answer_tags(t))
    t["messages"].append(m)
    _talk_save(user, {**t, "changed": time.time()})
    await WS.send_personal_message(_cm(t["face"]).append_message_html(cid, m, viewer_name=user), user)

async def _h_say(request, payload, imr):
    user, cid, content = _user(request), payload.get("cid", ""), (payload.get("content") or "").strip()
    t, files = _talk(user, cid), MEDIA.message_files(user, payload.get("cid", ""), payload.get("att"))
    if not (content or files): return imr
    cm = _cm(t["face"])
    imr.oob("", f"cm-att-{cid}")
    imr.raw(f"""<textarea id="cm-in-{cid}" name="content" class="cm-input" placeholder="{_esc(cm.placeholder)}" hx-swap-oob="outerHTML"></textarea>""")
    if _working(t):
        mine = _msg("user", content, user_name=user, badge="interjection (sent to active turn)", **({"files": files} if files else {}), **(await COLLAB.tags(request, t)))
        t["messages"].append(mine)
        _talk_save(user, {**t, "changed": time.time()})
        imr.raw(cm.append_message_html(cid, mine, viewer_name=user))
        if (active := AV.director.runs.get(t["pending"])):
            q = list(active.live.get("steer") or [])
            q.append({"t": round(time.time(), 1), "by": user, "block": f"""[User interjection while you were working]\n- New input from {user}: {content}\n- Direction: Acknowledge or adjust at the next round boundary; keep going if unrelated, or pivot cleanly if the goal changed."""})
            active.keep_live("steer", q)
            active.note("user_interjection", by=user, text=content[:300])
        if hasattr(AV, "executive"):
            AV.executive.interject(user, cid, content, active_rid=t["pending"], priority=2)
        return imr
    t_tags = await COLLAB.tags(request, t)
    csig, cnote = COLLAB.project_state_note(t, user, t_tags.get("project", ""), ptab=t_tags.get("ptab", "")) if COLLAB.is_stream(cid) else ("", "")
    # Distinct message boundaries: state updates are their OWN system-badged message BEFORE the user's message (never appended to the user's text!)
    if cnote:
        st_m = _msg("user", cnote, user_name="system", badge="state update", **t_tags, **({"ctx_sig": csig} if csig else {}))
        t["messages"].append(st_m)
        _talk_save(user, {**t, "changed": time.time()})
        if len(t["messages"]) > 1:
            imr.raw(cm.append_message_html(cid, st_m, viewer_name=user))
    mine = _msg("user", content, user_name=user, **({"files": files} if files else {}), **t_tags, **({"ctx_sig": csig} if (csig and not cnote) else {}))
    ov_once = str(t.get("next_route_override") or "")
    if ov_once:
        t["next_route_override"] = ""
    imr.raw(_take(user, t, mine))
    if ov_once: _changed(imr, "tessa:status")
    _spawn(_turn(user, _talk(user, cid), _think_sent(payload.get("think")), _may(request), route_override=ov_once))
    return imr
def _take(user: str, t: dict, mine: dict) -> str:
    cid, cm = t["id"], _cm(t["face"])
    t["messages"].append(mine)
    if len(t["messages"]) == 1: t["title"] = mine["content"][:50]
    _talk_save(user, {**t, "changed": time.time()})
    shown = f"""<span id="cv-talk-title-{cid}" hx-swap-oob="innerHTML">{_esc(t["title"])}</span><div id="cm-msgs-{cid}" hx-swap-oob="innerHTML">{_msgs_html(t, user)}</div>""" if len(t["messages"]) == 1 else cm.append_message_html(cid, mine, viewer_name=user)
    return shown + cm.working_html(cid, None if COLLAB.is_stream(cid) else _stop_vals(cid))

def _chat_note(cid: str, html_: str) -> str: return f"""<div id="cm-msgs-{cid}" hx-swap-oob="beforeend"><div class="cv-note">{html_}</div></div>"""
async def _shown_everywhere(t: dict, user: str): await WS.send_personal_message(f"""<div id="cm-msgs-{t["id"]}" hx-swap-oob="innerHTML">{_msgs_html(t, user)}</div>""", user)

async def _again(request, imr, t: dict, i: int):
    user, cid = _user(request), t["id"]
    if _working(t): return imr.raw(_chat_note(cid, "It is still answering: stop that first, then ask again."))
    if (why := COLLAB.cut_refused(t, i, user)): return imr.raw(_chat_note(cid, why))
    if t["messages"][i + 1:]: t.setdefault("earlier", []).append({"cut": time.time(), "messages": t["messages"][i + 1:]})
    t["messages"] = t["messages"][:i + 1]
    _talk_save(user, {**t, "changed": time.time()})
    if COLLAB.is_stream(cid):
        BESIDE["status_view"].invalidate_stream_kv(cid, reason="conversation cut/retried")
        _changed(imr, "tessa:status")
    await _shown_everywhere(t, user)
    imr.oob(_msgs_html(t, user), "cm-msgs-" + cid)
    imr.raw(_cm(t["face"]).working_html(cid, None if COLLAB.is_stream(cid) else _stop_vals(cid)))
    _spawn(_turn(user, t, None, _may(request)))
    return imr

async def _h_msg_retry(request, payload, imr):
    t, i = _find(_user(request), payload["id"])
    while i >= 0 and t["messages"][i]["role"] != "user": i -= 1
    return await _again(request, imr, t, i) if i >= 0 else imr

async def _h_msg_edit_form(request, payload, imr):
    t, i = _find(_user(request), payload["id"])
    m = t["messages"][i]
    again = _btn("Save and send again", "msg_edit_save", id=m["id"], resend="1", include="#cv-edit-f") if m["role"] == "user" else ""
    return imr.oob(f"""<form class="cv-form cv-edit" id="cv-edit-f" onsubmit="return false"><textarea name="content" class="cm-input" rows="5">{_esc(m["content"])}</textarea><div class="row"><span class="grow"></span>{_btn("Save", "msg_edit_save", id=m["id"], include="#cv-edit-f")}{again}{_btn("Cancel", "msg_edit_save", id=m["id"], cancel="1")}</div></form>""", "cm-msg-" + m["id"])

async def _h_msg_edit_save(request, payload, imr):
    user = _user(request)
    t, i = _find(user, payload["id"])
    if not payload.get("cancel") and (payload.get("content") or "").strip():
        t["messages"][i].update(content=payload["content"].strip(), edited=True)
        _talk_save(user, t)
        if COLLAB.is_stream(t["id"]):
            BESIDE["status_view"].invalidate_stream_kv(t["id"], reason="message edited")
            _changed(imr, "tessa:status")
        if payload.get("resend"): return await _again(request, imr, t, i)
        await _shown_everywhere(t, user)
    return imr.oob(_msgs_html(t, user), "cm-msgs-" + t["id"])

def _think_sent(v):
    vals = v if isinstance(v, list) else [v] if v not in (None, "") else []
    return True if "1" in vals or True in vals or "true" in vals else False if vals else None

def _think_now(spec: dict, t: dict):
    params = AV.lib.get("pipeline", _pipe(spec, t)).get("params") or {} if AV.lib.has("pipeline", _pipe(spec, t)) else {}
    default_t = False if COLLAB.is_stream(t["id"]) else params.get("think", {}).get("default")
    return bool(t.get("inputs", {}).get("think", _base(spec, t).get("think", default_t))) if "think" in params else None

def _turn_inputs(spec: dict, t: dict, user: str, think: bool = None, route_override: str = "") -> dict:
    params, last = AV.lib.get("pipeline", _pipe(spec, t)).get("params") or {}, t["messages"][-1] if t["messages"] else {}
    unread = [f for f in last.get("files") or [] if f.get("image")] if not last.get("seen") else []
    def _msg_for_model(m: dict) -> str:
        raw_txt = MEDIA.for_model(user, t["id"], m)
        if m.get("role") == "user" and (m.get("audio") or m.get("speaker")):
            spk = m.get("speaker") or {}
            who_s = spk.get("name") or spk.get("said") or "unverified voice (voice-ID off)"
            raw_txt = f"[via STT | speaker: {who_s} | note: speech transcription may contain wording/spelling errors]\n{raw_txt}"
        parts = [raw_txt]
        if m is last and unread and "pictures" not in params: parts.append("[Pictures are attached, but this conversation's pipeline cannot read pictures.]")
        elif m is last and unread and not _beyond(spec, t, "see"): parts.append("[Pictures are attached, but this conversation is kept to talk.]")
        if m.get("ctx_note"): parts.append(str(m["ctx_note"]))
        if m.get("turn_note"): parts.append(str(m["turn_note"]))
        return "\n\n".join(x for x in parts if x)
    msgs = []
    for m in COLLAB.recalled(t, user):
        if m.get("role") not in ("user", "assistant"): continue
        if m.get("role") == "assistant" and isinstance(m.get("state_exchange"), dict):
            se = m["state_exchange"]
            if se.get("first_raw"): msgs.append({"role": "assistant", "content": str(se["first_raw"])})
            if se.get("state_msg"): msgs.append({"role": "user", "content": str(se["state_msg"])})
            if se.get("cont_raw"): msgs.append({"role": "assistant", "content": str(se["cont_raw"])})
            continue
        if m.get("role") == "assistant" and m.get("model_content"):
            msgs.append({"role": "assistant", "content": str(m["model_content"])})
        else:
            msgs.append({"role": m["role"], "content": _msg_for_model(m)})
    talk_only = {"reach": "none"} if "reach" in params and not _beyond(spec, t, "tools") else {}
    out = {**BESIDE["blocks_view"].for_turn(spec, params, COLLAB.with_project(t, user, params, {**{k: v for k, v in {**_base(spec, t), **t.get("inputs", {})}.items() if not (v == "" and k in params and "default" not in params[k])}, "messages": msgs, **({"pictures": MEDIA.pictures(user, t["id"], last)} if unread and "pictures" in params and _beyond(spec, t, "see") else {}), **({"think": think} if think is not None else {}), **({"session": f"""{user}-{t["id"]}"""} if "session" in params else {}), **({"route_override": route_override} if route_override and "route_override" in params else {})})), **talk_only}
    if "fill" in params and hasattr(STEPS, "reach_fill"):
        ident_ti = COLLAB.ident_of(t) if COLLAB.is_stream(t["id"]) else _identity(spec)
        kept_to_talk = out.get("reach") == "none"
        acct_ti = str((None if kept_to_talk else out.get("reach")) or t.get("ai") or (ident_ti or {}).get("account") or "").strip()
        clk_s = "off"
        try:
            ex_ti = getattr(AV, "executive", None)
            if ex_ti:
                c_ex = ex_ti.calibrate()
                if c_ex.get("cycle_s"): clk_s = f"""{c_ex["cycle_s"]}s"""
        except Exception:
            pass
        if acct_ti: out["fill"] = {"clock_period": clk_s, "most_tasks": out.get("most_tasks") or (params.get("most_tasks") or {}).get("default") or 1, **STEPS.reach_fill(AV, acct_ti, ident_ti), **({**dict.fromkeys(("own_space", "granted_files", "granted_projects", "granted_tools"), "none"), **dict.fromkeys(("has_own_space", "can_delegate", "can_background"), "no")} if kept_to_talk else {}), **(out.get("fill") or {})}
    return out

# --- Async background task completion -> debounced, stacked auto-turn ---

def _recovery_packet(r) -> dict:
    """Extracts surviving working notes, rounds used, proposed files, AND actual recent failed tool error messages from `journal.jsonl`/`work.json` so Slot 1 & Executive Loop see exact errors instead of guessing."""
    out = {}
    wf = r.dir / "agent" / "work.json"
    if wf.exists():
        try:
            wd = json.loads(wf.read_text())
            if wd.get("round") is not None: out["rounds_used"] = wd["round"]
            if wd.get("notes"): out["working_notes"] = str(wd["notes"])[:2000]
            bad_calls = [
                f"""{c.get("name")}({json.dumps(c.get("arguments") or {}, ensure_ascii=False)[:140]}): {str(c.get("result") or c.get("error") or "")[:240]}"""
                for c in (wd.get("calls") or [])[-12:]
                if not c.get("ok", True) or str(c.get("result") or "").lower().startswith("error")
            ]
            if bad_calls: out["failed_calls"] = bad_calls[-6:]
        except Exception: pass
    jf = r.dir / "journal.jsonl"
    if jf.exists():
        try:
            j_errs = []
            for ln in jf.read_text(errors="replace").splitlines()[-40:]:
                ev = json.loads(ln)
                if ev.get("what") in ("stuck_notice", "error", "tool_error") or (ev.get("what") == "call" and ev.get("ok") is False):
                    j_errs.append(f"""{ev.get("what")}: {ev.get("name") or ""} {str(ev.get("error") or ev.get("said") or ev.get("result") or "")[:240]}""".strip())
            if j_errs: out["recent_errors"] = j_errs[-6:]
        except Exception: pass
    for k in ("status", "proposed", "summary", "notes"):
        if r.data.get(k): out[k] = str(r.data[k])[:1500]
    return out

ENDED = {"stalled": "three replies in a row without a tool call", "rounds": "all its rounds are used", "stuck": "the same call kept failing", "check_failed": "its goal check kept failing", "context_limit": "its context window is full"}   # how a task's loop ends short of its goal
SAID_CHARS = 1500   # the longest summary of a task that is written into the conversation whole

def _told(r, state: str) -> str:
    """What the conversation is told about a task that ended: its own summary first; what it proposed; and, when it ended short, why. Everything else stays in the run, which the message opens."""
    d, rec = r.data, _recovery_packet(r) if state != "done" or r.data.get("status") not in (None, "done", "answered") else {}
    say = str(d.get("summary") or d.get("text") or "").strip()
    gives = [k for s in r.plan["steps"][-1:] for k in s.get("gives", []) if d.get(k) and k not in ("summary", "text", "status", "proposed", "notes", "messages", "calls")] if not say else []
    files = d.get("proposed") if isinstance(d.get("proposed"), list) else []
    notes = str(rec.get("working_notes") or "")
    return "\n".join(x for x in (
        say if len(say) <= SAID_CHARS else f"{say[:SAID_CHARS]} [... {len(say) - SAID_CHARS} more characters; all of it: <trigger:state>{r.id}</trigger:state>]",
        *(f"{k}: {str(d[k])[:300]}" for k in gives),
        f"""Proposed: {", ".join(map(str, files[:8]))}{f" and {len(files) - 8} more" if len(files) > 8 else ""}""" if files else "",
        f"""Why: {str(r.meta["error"])[:300]}""" if r.meta.get("error") else f"""Why: {ENDED[d["status"]]}""" if d.get("status") in ENDED else "",
        *(f"Failed: {x[:240]}" for x in ((rec.get("failed_calls") or rec.get("recent_errors") or [])[-2:] if rec else [])),
        f"Its notes: {notes[:800]}" if notes and not say and "[removed to fit" not in notes else "") if x)

async def _exec_wake_main(user: str, cid: str, summary: str, kind: str = "status"):
    """Wakes Slot 1 asynchronously (never blocking Slot 1!) for a state block, status ping, or recovery handoff. kind "note": only written into the conversation, answered by nobody; the next turn knows it."""
    if kind == "note":
        t = _talk(user, cid)
        m = _msg("user", summary, user_name="system", badge="note, not answered", **COLLAB.answer_tags(t))
        t["messages"].append(m)
        _talk_save(user, {**t, "changed": time.time()})
        return await WS.send_personal_message(_cm(t["face"]).append_message_html(cid, m, viewer_name=user), user)
    lbl = "state block" if kind == "state_block" else f"Executive {kind}"
    _NOTIFY_Q.setdefault((user, cid), []).append({"task": kind, "label": lbl, "tool": kind, "state": kind, "priority": 1 if kind in ("recovery", "state_block") else 0, "told": summary, "raw_summary": summary if kind == "state_block" else ""})
    key = (user, cid)
    if (old := _NOTIFY_TIMERS.get(key)) and not old.done(): old.cancel()
    _NOTIFY_TIMERS[key] = _spawn(_flush_notify(user, cid, delay_s=0.25 if kind == "state_block" else None))

def _on_run_state(r, state: str):
    """Director state listener: when a background run launched from a stream finishes (or fails/hits context limit), stack its summary + recovery packet and trigger a debounced response."""
    if state not in ("done", "failed", "held", "unplaced") or not r.meta.get("started_by"): return
    cid, user = r.meta.get("notify_cid"), r.meta.get("owner")
    if not (cid and user): return
    err_s = str(r.meta.get("error") or state)
    is_transient_node = any(k in err_s.lower() for k in ("503", "unreachable", "connecterror", "remoteprotocolerror", "active pace watchdog"))
    if state in ("failed", "unplaced") and not is_transient_node and hasattr(AV, "executive"):
        AV.executive.on_run_failed(r.id, r.meta.get("label") or r.plan.get("name") or r.id, err_s, user=user, cid=cid)
    _NOTIFY_Q.setdefault((user, cid), []).append({"task": r.id, "label": r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id, "tool": r.meta.get("tool", ""), "state": state, "priority": int(r.meta.get("priority", 0)), "told": _told(r, state), "short": state != "done" or r.data.get("status") not in (None, "done", "answered"), "status": str(r.data.get("status") or state), "took": time.time() - float(r.meta.get("created") or time.time())})
    key = (user, cid)
    if (old := _NOTIFY_TIMERS.get(key)) and not old.done(): old.cancel()
    _NOTIFY_TIMERS[key] = _spawn(_flush_notify(user, cid))
    AVATAR.on_branch_state(user, cid, state, r.meta.get("label") or r.meta.get("tool") or "")
    _spawn(_push_changed(user, "tessa:tasks", "tessa:status", "approvals", "runs"))

async def _flush_notify(user: str, cid: str, delay_s: float = None):
    """Debounces for NOTIFY_DEBOUNCE_S (or 0.25s for state blocks), waits for any active stream turn, drains all stacked completions into one visible update, and starts a response turn."""
    key = (user, cid)
    try:
        await asyncio.sleep(NOTIFY_DEBOUNCE_S if delay_s is None else delay_s)
        t = _talk(user, cid)
        if _working(t):
            active = AV.director.runs.get(t["pending"])
            active_prio = int(active.meta.get("priority", 0)) if active else 0
            max_prio = max((int(x.get("priority", 0)) for x in _NOTIFY_Q.get(key, [])), default=0)
            if active and max_prio > active_prio:
                AV.director.stop(t["pending"], now=True)
                await AV.director.wait(t["pending"])
            elif active:
                await AV.director.wait(t["pending"])
                await asyncio.sleep(1.0)
        items = _NOTIFY_Q.pop(key, [])
        if not items: return
        meant = lambda x: f""" (`{x["task"]}`, {x["status"] if x["short"] else x["state"]}, {BESIDE["status_view"]._fmt_runtime(x["took"])})""" if "took" in x else ""
        line = lambda x: f"""- **{x["label"]}**{meant(x)}: {x["told"] or "no summary was written"}"""
        hint = " A task ended short: start it again with a better brief or another model, or tell the person." if any(x.get("short") for x in items) else ""
        if len(items) == 1 and items[0].get("raw_summary"):
            note_text = items[0]["raw_summary"]
            badge_n = "state block"
        else:
            note_text = f"""[Background task update ({len(items)}): answer in a sentence or two, only where it helps.{hint}]\n""" + "\n".join(map(line, items))
            badge_n = "branch update"
        t = _talk(user, cid)
        m = _msg("user", note_text, user_name="system", badge=badge_n, actions=[{"icon": "&#x2699;", "title": f"""Everything it did: {x["label"]}""", "vals": {"type": "corvid_run_view", "id": x["task"], "lvl": 1, "branch": IM.branch_id}} for x in items if "took" in x], **COLLAB.answer_tags(t))
        await WS.send_personal_message(_take(user, t, m), user)
        _spawn(_turn(user, _talk(user, cid), None, _may_for(user)))
    except asyncio.CancelledError:
        return
    finally:
        if _NOTIFY_TIMERS.get(key) is asyncio.current_task(): _NOTIFY_TIMERS.pop(key, None)

async def _turn(user: str, t: dict, think, may: list, spoken: bool = False, route_override: str = ""):
    face, cid, seen = AV.lib.get("face", t["face"]), t["id"], {"text": "", "thinking": "", "sent": 0.0, "first": None}
    spec, cm = _conv_spec(face, t=t), _cm(face["id"])
    async def push(html_): await WS.send_personal_message(html_, user)
    sp_on = (t.get("speech") or {}).get("speak_on")
    want_speak = MEDIA.speaks(spec, t, spoken) if sp_on is None else bool(sp_on)
    sp = MEDIA.Speaker(user, t, face, spec, uuid.uuid4().hex[:8], may) if want_speak else None
    av_r = AVATAR.begin_turn(user, t, face, spec, may)
    is_stream = COLLAB.is_stream(cid)
    def watch(step, ev):
        if ev.get("type") not in ("text", "thinking"): return
        if is_stream and ev.get("type") == "thinking": return
        seen[ev["type"]] += ev["text"]
        if seen["first"] is None and ev["type"] == "text" and ev["text"].strip(): seen["first"] = round(time.perf_counter() - t_turn0, 2)   # from sending to the first word: what the person waits
        if sp and ev["type"] == "text": sp.feed(ev["text"])
        if av_r and ev["type"] == "text": av_r.feed(ev["text"])
        if time.time() - seen["sent"] > 0.12: seen["sent"] = time.time(); _spawn(push(cm.stream_content_html(cid, MEDIA.plain(seen["text"]), "" if is_stream else seen["thinking"][-2000:])))
    if is_stream and think is None and "think" not in (t.get("inputs") or {}): think = False
    t_turn0 = time.perf_counter()
    bind_ms = None
    try:
        inputs = _turn_inputs(spec, t, user, think, route_override=route_override)
        turn_prio = 2 if t.get("focus") else (1 if is_stream else 0)
        rid = await AV.start(_pipe(spec, t), inputs, owner=user, profiles=_profiles(face), pins=_pins(spec, t), priority=turn_prio, watch=watch, may=may, case=face.get("case"), notify_cid=cid)
        bind_ms = round((time.perf_counter() - t_turn0) * 1000, 1)
    except Exception as e:
        traceback.print_exc()
        if sp: sp.cancel()
        if av_r: av_r.cancel()
        err_txt = f"No answer: {type(e).__name__}: {e}"
        t = _talk(user, cid)
        if is_stream:
            BESIDE["status_view"]._append_log(cid, err_txt)
            BESIDE["status_view"].PREPARE_JOBS[cid] = {"running": False, "stage": "", "started": 0.0, "result": err_txt, "ok": False}
            BESIDE["status_view"].invalidate_stream_kv(cid, reason="turn start failed")
            _talk_save(user, {**t, "pending": "", "changed": time.time()})
            _spawn(_push_changed(user, "tessa:status", "tessa:tasks"))
            return await push(cm.working_hide_html(cid) + _note_oob(err_txt, True))
        t["messages"].append(note := _msg("system", err_txt))
        _talk_save(user, {**t, "pending": "", "changed": time.time()})
        return await push(cm.append_message_html(cid, note, viewer_name=user) + cm.working_hide_html(cid))
    _talk_save(user, {**t, "pending": rid, "changed": time.time()})
    state, r, mid = await AV.director.wait(rid), AV.director.runs[rid], uuid.uuid4().hex[:8]
    acts = [{"icon": "&#x2699;", "title": "The run behind this", "vals": {"type": "corvid_run_view", "id": rid, "lvl": 1, "branch": IM.branch_id}}, {"icon": "&#x21BA;", "title": "Answer again", "vals": {"type": "corvid_msg_retry", "id": mid, "lvl": 1, "branch": IM.branch_id}}, *([{"icon": "&#x1F4C4;", "title": "Save as a Word file", "vals": {"type": "corvid_msg_docx", "id": mid, "lvl": 1, "branch": IM.branch_id}}] if _office() else [])]
    ans_raw = r.data.get("final_text") if (r.data.get("final_text") is not None and str(r.data.get("final_text")).strip()) else r.data.get(spec.get("answer", "text"))
    model_raw = str(r.data.get("model_raw_text") or "")
    st_ex = r.data.get("state_exchange") if isinstance(r.data.get("state_exchange"), dict) else None
    vis_txt = MEDIA.plain(_shown(ans_raw))
    trigs_fired = r.data.get("triggers") if isinstance(r.data.get("triggers"), list) else []
    trig_badge = ", ".join((f"state({x.get('scope', 'all')})" if x.get("kind") == "state" else str(x.get("kind") or "")) for x in trigs_fired if x.get("kind"))
    kv_extra = {**({"state_exchange": st_ex} if st_ex else ({"model_content": model_raw} if (model_raw and model_raw.strip() != vis_txt.strip()) else {}))}
    out = _msg("assistant", vis_txt, persona_name=face.get("name") or face["id"], thinking=_shown(r.data.get(spec.get("thinking", ""))), model=(next(iter((r.meta.get("bound") or {}).values()), {}) or {}).get("asset", ""), **({"badge": f"triggers: {trig_badge}"} if trig_badge else {}), **kv_extra, actions=acts) if state == "done" else _msg("system", f"""No answer: the run is {state}. {r.meta.get("error", "")}""", actions=acts[:1] + _short_of_memory(r, cid))
    t = _talk(user, cid)
    if isinstance(r.data.get("route"), dict):
        rt_d = r.data["route"]
        kv_u = {}
        try:
            jf_u = r.dir / "journal.jsonl"
            if jf_u.exists():
                for ln_u in reversed(jf_u.read_text(errors="replace").splitlines()[-20:]):
                    ev_u = json.loads(ln_u)
                    if ev_u.get("what") == "work" and ev_u.get("step") == "reply" and isinstance(ev_u.get("usage"), dict):
                        u_r = ev_u["usage"]
                        kv_u = {k: u_r.get(k) for k in ("cache_n", "prompt_n", "prompt_ms", "gen_n", "tps", "wait_ms", "ttft_ms") if u_r.get(k) is not None}
                        break
        except Exception:
            pass
        if trigs_fired:
            dec_lbl = "Trigger: " + ", ".join((f"state({x.get('scope', 'all')})" if x.get("kind") == "state" else str(x.get("kind") or "")) for x in trigs_fired)
        else:
            dec_lbl = "Task" if rt_d["needs_task"] else "Chat"
        dec_rec = {
            **rt_d,
            **kv_u,
            **({"triggers": trigs_fired} if trigs_fired else {}),
            **({"bind_ms": bind_ms} if bind_ms is not None else {}),
            **({"first_s": seen["first"]} if seen["first"] is not None else {}),
            "total_ms": round((time.perf_counter() - t_turn0) * 1000, 1),
            "at": time.strftime("%H:%M:%S"),
            "decision": dec_lbl,
        }
        BESIDE["status_view"].LAST_ROUTE[cid] = dec_rec
        dlog = BESIDE["status_view"].TURN_LOG.setdefault(cid, [])
        dlog.append(dec_rec)
        if len(dlog) > 20: del dlog[:-20]
    if state == "done" and (asked := next((m for m in reversed(t["messages"]) if m["role"] == "user"), None)):
        if r.data.get("turn_note") and not asked.get("turn_note"):
            asked["turn_note"] = str(r.data["turn_note"])
        if r.data.get("seen_text"):
            asked["seen"] = r.data["seen_text"]
            await push(cm.render_message(asked, is_me=True, can_edit=True, can_delete=True).replace("<div ", """<div hx-swap-oob="outerHTML" """, 1))
    if is_stream and state != "done":
        err_txt = f"""No answer: run {state}. {r.meta.get("error", "")}""".strip()
        BESIDE["status_view"]._append_log(cid, err_txt)
        BESIDE["status_view"].PREPARE_JOBS[cid] = {"running": False, "stage": "", "started": 0.0, "result": err_txt, "ok": False}
        BESIDE["status_view"].invalidate_stream_kv(cid, reason=f"turn {state}")
        _talk_save(user, {**t, "pending": "", "changed": time.time()})
        await push(cm.stream_clear_html(cid) + cm.working_hide_html(cid) + _note_oob(err_txt, True) + f"""<div id="cv-run-view" hx-swap-oob="innerHTML">{_run_view(r)}</div>""")
    elif is_stream and state == "done" and not str(out.get("content") or "").strip():
        _talk_save(user, {**t, "pending": "", "changed": time.time()})
        _spawn(BESIDE["status_view"].sync_stream_sig(spec, _talk(user, cid), user))
        await push(cm.stream_clear_html(cid) + cm.working_hide_html(cid))
    else:
        t["messages"].append({**out, **COLLAB.answer_tags(t), "id": mid})
        _talk_save(user, {**t, "pending": "", "changed": time.time()})
        if is_stream and state == "done":
            kv_toks = None
            if isinstance(r.data.get("route"), dict):
                lr_d = BESIDE["status_view"].LAST_ROUTE.get(cid) or {}
                if lr_d.get("prompt_n") is not None:
                    kv_toks = int(lr_d.get("cache_n") or 0) + int(lr_d.get("prompt_n") or 0) + int(lr_d.get("gen_n") or 0)
            _spawn(BESIDE["status_view"].sync_stream_sig(spec, _talk(user, cid), user, n_tokens=kv_toks))
        await push(cm.append_message_html(cid, t["messages"][-1], viewer_name=user) + cm.stream_clear_html(cid) + cm.working_hide_html(cid) + (f"""<div id="cv-run-view" hx-swap-oob="innerHTML">{_run_view(r)}</div>""" if state != "done" else ""))
    if is_stream and state == "done": AV.executive.after_reply(r, user, cid)
    _spawn(_push_changed(user, "tessa:tasks", "tessa:status", "approvals", "tessa:day"))
    if sp and state == "done": _spawn(MEDIA.spoken(user, t, mid, sp, _shown(ans_raw)))
    elif sp: sp.cancel()
    if av_r: av_r.close(_shown(ans_raw), state, trigs_fired)

def _short_of_memory(r, cid: str) -> list:
    err, bound = str(r.meta.get("error", "")), [b for b in (r.meta.get("bound") or {}).values() if isinstance(b, dict) and b.get("provider") and AV.lib.has("provider", b["provider"])]
    p = next((b["provider"] for b in bound if (AV.lib.get("provider", b["provider"]).get("name") or b["provider"]) in err), bound[0]["provider"] if bound else "")
    return [{"icon": "&#x1F9F9;", "title": "What holds that machine's memory", "vals": {"type": "corvid_free_memory", "pid": p, "cid": cid, "lvl": 1, "branch": IM.branch_id}}] if p and ("not started" in err or "memory" in err.lower()) else []

def _office(): return ENV["tools"].get("office_files") if hasattr(ENV["tools"].get("office_files"), "md_to_docx") else None

async def _h_msg_docx(request, payload, imr):
    user = _user(request)
    t, i = _find(user, payload["id"])
    ex = _conv_spec(AV.lib.get("face", t["face"])).get("export") or {}
    space = ex.get("space", "media")
    if not AV.lib.get("space", space).get("direct"): return imr.raw(_chat_note(t["id"], _esc(f"Not saved: space {space} takes proposals only.")))
    fm = AV.space(space)[0]
    rel = fm.free_name("/".join(x for x in (ex.get("into", "answers").strip("/"), f"""{_slug(t["title"])[:40] or "answer"}-{time.strftime("%Y-%m-%d")}.docx""") if x))
    fm.resolve(rel).parent.mkdir(parents=True, exist_ok=True)
    _office().md_to_docx(t["messages"][i]["content"], fm.resolve(rel))
    return imr.raw(_chat_note(t["id"], f"""Saved as <a href="{_P}/media/{_esc(space)}/{quote(rel)}" download>{_esc(rel)}</a>."""))

async def _h_stop(request, payload, imr):
    t = _talk(_user(request), payload["cid"])
    if _working(t): AV.director.stop(t["pending"], now=True)
    await ENV["push_to_client"](_user(request), {"t": "trigger", "event": "cm-voice-stop", "detail": {"sid": t["id"]}})
    return imr

async def _h_msg_delete(request, payload, imr):
    user, mid = _user(request), payload["id"]
    for t in (json.loads(f.read_text()) for f in _files(user)):
        ms = t.get("messages") or []
        idx = next((i for i, m in enumerate(ms) if m.get("id") == mid), None)
        if idx is None: continue
        removed = ms[idx]
        new_ms = [m for m in ms if m.get("id") != mid]
        upd = {**t, "messages": new_ms}
        if COLLAB.is_stream(t["id"]):
            upd["earlier"] = [*t.get("earlier", []), {"removed": time.time(), "messages": [removed]}]
            if t.get("day_after") == mid:
                if idx > 0: upd["day_after"] = ms[idx - 1]["id"]
                else: upd.pop("day_after", None)
        _talk_save(user, upd)
        if COLLAB.is_stream(t["id"]) and removed.get("role") in ("user", "assistant"):
            BESIDE["status_view"].invalidate_stream_kv(t["id"], reason="message deleted")
            _changed(imr, "tessa:status")
        await _shown_everywhere(upd, user)
    return imr.oob("", f"""cm-msg-{mid}""", swap="delete")

PANELS = {"voice_lab": BESIDE["voice_lab"].p_lab, "needs": BESIDE["needs_view"].p_needs, "status": BESIDE["status_view"].p_status, "tessa_controls": BESIDE["status_view"].p_tessa_controls, "collab_bottom": BESIDE["status_view"].p_collab_bottom, "tessa_identity_build": BESIDE["status_view"].p_tessa_identity_build, "loading": BESIDE["loading_view"].p_loading, "prompts": BESIDE["prompts_view"].p_prompts, "prompt": BESIDE["prompts_view"].p_prompt, "make": BESIDE["prompts_view"].p_make, "latest": BESIDE["prompts_view"].p_latest, "progress": BESIDE["prompts_view"].p_progress, "providers": SHELF.p_providers, "bindings": SHELF.p_bindings, "guide": SHELF.p_guide, "limits": SHELF.p_limits, "library": SHELF.p_library, "runs": p_runs, "review": p_review, "conversation": p_conversation, "conversations": p_conversations, "roles": p_roles, "params": p_params, "assets": ASSETS.p_assets, "records": ASSETS.p_records, "graph": ASSETS.p_graph, "gallery": MEDIA.p_gallery, "speech": MEDIA.p_speech, "models": BESIDE["resources_view"].p_models, "machines": MACHINES.p_machines, "chart": FIGURES.p_chart, "usage": FIGURES.p_usage, "keeping": FIGURES.p_keeping, "fits": FIGURES.p_fits, "now": FIGURES.p_now, "resources": BESIDE["resources_view"].p_resources, "flow": BESIDE["flow_view"].p_flow, "report": BESIDE["report_view"].p_report, "watch": BESIDE["watch_view"].p_watch, "member": BESIDE["members_view"].p_member, "trace": BESIDE["trace_view"].p_trace, "collab_tasks": BESIDE["trace_view"].p_collab_tasks, "catalog": BESIDE["catalog_view"].p_catalog, "spread": BESIDE["spread_view"].p_spread, "scopes": BESIDE["scopes_view"].p_scopes, "reach": BESIDE["reach_view"].p_reach, "blocks": BESIDE["blocks_view"].p_blocks, "stream": COLLAB.p_stream, "projects": COLLAB.p_projects, "workspace": COLLAB.p_workspace, "learning": BESIDE["learn_view"].p_learning, "day": BESIDE["night_view"].p_day, "notes": BESIDE["notes_view"].p_notes, "settings": BESIDE["settings_view"].p_settings, "verify": BESIDE["verify_view"].p_verify}

# --- The face shell ---

def _face_visible(f: dict, user: str) -> bool:
    if not user: return True
    sc = (ENV.get("services") or {}).get("scope") or {}
    if sc.get("admin", lambda u: False)(user): return True
    if f["id"] == "athena": return True
    may = sc.get("may")
    return bool(may and may(user, f"""face:{f["id"]}""", "see"))

def _tabs(state: dict, user: str = "") -> dict:
    faces = [f for f in _faces() if not f.get("under") and _face_visible(f, user)] or [f for f in _faces() if not f.get("under")]
    old = state.get("tabs", {})
    state["tabs"] = {f["id"]: {**old.get(f["id"], {}), "id": f["id"], "label": f.get("name") or f["id"], "icon": f.get("icon", ""), "order": n, "path": f["id"]} for n, f in enumerate(faces)}
    if state.get("active") not in state["tabs"]: state["active"] = next((f.get("under") for f in _faces() if f["id"] == state.get("active") and f.get("under") in state["tabs"]), None) or faces[0]["id"]
    return state

SLOW_S = 0.5
INLINE = {"conversation", "projects"}

PANEL_TAGS = {
    "models": ("models", "resources"),
    "resources": ("resources", "models"),
    "fits": ("fits", "models"),
    "needs": ("needs", "bindings"),
    "bindings": ("bindings", "needs"),
    "guide": ("guide", "needs", "providers"),
    "providers": ("providers", "machines", "models"),
    "machines": ("machines", "providers"),
    "loading": ("machines", "loading"),
    "limits": ("limits",),
    "library": ("library", "needs", "bindings"),
    "runs": ("runs", "tessa:tasks"),
    "progress": ("runs",),
    "review": ("review", "approvals"),
    "tessa_controls": ("tessa:status", "tessa:tasks"),
    "tessa_identity_build": ("tessa:core_kv", "tessa:status", "tessa:day"),
    "collab_tasks": ("tessa:tasks", "tessa:status"),
    "collab_bottom": ("tessa:tasks", "tessa:status"),
    "trace": ("tessa:tasks",),
    "day": ("tessa:day", "tessa:status", "tessa:core_kv"),
    "learning": ("tessa:learn",),
    "notes": ("notes",),
    "settings": ("settings",),
    "spread": ("pools",),
    "watch": ("watch", "runs"),
    "chart": ("chart",),
    "usage": ("usage",),
    "keeping": ("keeping",),
    "prompts": ("prompts",),
    "prompt": ("prompts",),
    "make": ("prompts",),
    "projects": ("projects",),
    "report": ("report",),
    "verify": ("verify",),
}

def _panel_url(face_id: str, vid: str, region: str, n: int, host: str) -> str:
    return f"""{_P}/panel?face={quote(face_id)}&amp;view={quote(vid)}&amp;region={region}&amp;n={n}&amp;host={quote(host)}&amp;bare=1"""

def _panel_tags(spec: dict) -> list:
    p = spec.get("panel", "")
    tags = [f"panel:{p}", *PANEL_TAGS.get(p, ())]
    if p == "settings" and spec.get("set"): tags.append(f"""settings:{spec["set"]}""")
    return list(dict.fromkeys(tags))

def _panel_box(face_id: str, vid: str, region: str, n: int, host: str, spec: dict, inner: str) -> str:
    if spec.get("panel") in ("conversation", "stream", "workspace", "collab_bottom"): return inner
    url = _panel_url(face_id, vid, region, n, host)
    return f"""<div class="cv-panel" data-tags="{_esc(" ".join(_panel_tags(spec)))}" hx-get="{url}" hx-trigger="cv-refresh" hx-swap="innerHTML">{inner}</div>"""

def _later(face_id: str, vid: str, region: str, n: int, host: str) -> str:
    return f"""<div hx-get="{_panel_url(face_id, vid, region, n, host)}" hx-trigger="load" hx-swap="outerHTML"><span class="cv-dim">&#x23F3; being asked ...</span></div>"""

async def _panel(c) -> str:
    t0 = time.perf_counter()
    try:
        html_ = await PANELS[c.spec["panel"]](c)
        if (dt := time.perf_counter() - t0) > SLOW_S: print(f"""[corvid] panel {c.spec["panel"]} on {c.face["id"]} took {dt:.1f} s""")
        return html_
    except Exception as e:
        traceback.print_exc()
        return _note(f"""The panel "{c.spec["panel"]}" failed: {type(e).__name__}: {e}. The server log has the traceback.""", True)

async def _region_inner(request, state: dict, region: str, msg: str = "") -> str:
    """Renders the inner content of one region (`main`, `left`, `right`, `bottom`) for the active face/view."""
    host, tab = AV.lib.get("face", state["active"]), state["tabs"][state["active"]]
    guest, gview = _guest(host, tab)
    face = guest if guest and (region == "main" or guest.get("under")) else host
    lay = _layout(face, {"view": gview} if face is guest else tab)
    vid = lay["id"] if _views(face) else ""
    specs = lay.get(region, [])
    parts = [(spec, _panel_box(face["id"], vid, region, n, host["id"], spec, await _panel(SimpleNamespace(request=request, face=face, spec=spec, key=f"{vid}:{region}.{n}", tab=tab, host=host["id"])) if spec["panel"] in INLINE or spec.get("inline") else _later(face["id"], vid, region, n, host["id"]))) for n, spec in enumerate(specs)]
    if region == "right" and len(parts) == 1 and parts[0][0]["panel"] == "stream":
        return parts[0][1]
    if region == "bottom" and len(parts) == 1 and parts[0][0]["panel"] == "collab_bottom":
        return parts[0][1]
    help_ = f"""{_btn("?", "help", cls="ui-btn cv-small", title="Guide", open=face.get("name", ""))}<div id="cv-help-slot"></div>"""
    if region == "main" and len(parts) == 1 and parts[0][0]["panel"] == "conversation":
        return f"""<div class="row" style="padding:.2rem .4rem"><span class="grow"></span>{help_}</div>{parts[0][1]}"""
    body = "".join(_sec(spec.get("title", ""), html_) for spec, html_ in parts)
    is_collab = any(sp.get("panel") == "stream" for sp in lay.get("right", []))
    mob_bar = """<button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-leftbar')" title="Toggle Projects / Approvals">&#x2630; Projects</button><button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-rightbar')" title="Toggle Interaction">&#x1F4AC; Interaction</button><button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-bottombar')" title="Toggle Bottom Drawer">&#x25BC; Drawer</button>""" if is_collab else ""
    st_av = COLLAB.stream_of(host, user=_user(request), ident_id=tab.get("identity", "")) if region == "main" and is_collab else None
    if region == "main":
        top = f"""<div class="row" style="flex-wrap:wrap;gap:.25rem">{mob_bar}{_dim(_esc(face.get("about", "")))}<span class="grow"></span>{AVATAR.menu_html(host["id"], st_av, _user(request), on=False) if st_av else ""}{help_}<button type="button" class="ui-btn cv-small" onpointerdown="cvChanged(['*'])">&#x21BB;</button></div><div id="cv-msg">{msg}</div><div id="cv-modal"></div><div id="cv-sig" style="display:none"></div>"""
    elif region == "left":
        left_lbl = "Projects & Scope" if is_collab else ((specs[0].get("title") or "Sidebar") if specs else "Sidebar")
        top = f"""<div class="row" style="gap:.25rem;align-items:center"><b style="font-size:.82rem">{_esc(left_lbl)}</b><span class="grow"></span><button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-leftbar')" title="Hide projects / left toolbar">&#x2715;</button></div>"""
    elif region == "right":
        right_lbl = (specs[0].get("title") or "Details") if specs else "Details"
        top = f"""<div class="row" style="gap:.25rem;align-items:center"><b style="font-size:.82rem">{_esc(right_lbl)}</b><span class="grow"></span><button type="button" class="ui-btn cv-small" onclick="UI_toggleToolbar('cv-rightbar')" title="Hide right toolbar">&#x2715;</button></div>"""
    else:
        top = ""
    view_here = region == lay.get("run_view", "right")
    if region in ("left", "right") and top:
        return f"""<div class="cv-bar-frame"><div class="cv-bar-top">{top}</div><div class="scroll-pane cv cv-bar-body">{body}{"<div id='cv-run-view'></div>" if view_here else ""}</div></div>"""
    if region == "main" and is_collab:
        av_top = AVATAR.render_slot(host["id"], st_av, _user(request), "workspace_top")
        av_ov = AVATAR.render_slot(host["id"], st_av, _user(request), "overlay")
        return f"""<div class="cv-main-frame">{av_top}<div class="scroll-pane cv cv-main-body">{top}{"<div id='cv-run-view'></div>" if view_here else ""}{body}</div>{av_ov}</div>"""
    return f"""<div class="scroll-pane cv">{top}{"<div id='cv-run-view'></div>" if view_here and region == "main" else ""}{body}{"<div id='cv-run-view'></div>" if view_here and region != "main" else ""}</div>"""

async def _region(request, state: dict, region: str, msg: str = "") -> str:
    """Matryoshka Doll Frame Renderer:
    - For `region == "main"`: renders the Face Frame (collapsible view bar) wrapping a Level-2 `UI.frame()`
      whose `left`, `right`, and `bottom` toolbars belong strictly to the active view (zero cross-tab bleed!).
    - For targeted OOB refreshes of `left` / `right` / `bottom`: returns just that toolbar's inner HTML."""
    if region != "main":
        return await _region_inner(request, state, region, msg)
    host, tab = AV.lib.get("face", state["active"]), state["tabs"][state["active"]]
    guest, gview = _guest(host, tab)
    face = guest if guest else host
    lay = _layout(face, {"view": gview} if face is guest else tab)
    vid = lay["id"] if _views(face) else ""
    hosted = [(host.get("name") or host["id"], not guest, {"embed": ""})] + [(f.get("name") or f["id"], bool(guest) and guest["id"] == f["id"], {"embed": f["id"] + ":"}) for f in _embeds(host)]
    views = [(v.get("name") or v["id"], v["id"] == vid, {"embed": f"""{guest["id"]}:{v["id"]}"""} if guest else {"view": v["id"]}) for v in _views(face)]
    bar = (_tab_row("cv-host-tabs", host["id"], hosted) if _embeds(host) else "") + (_tab_row("cv-view-tabs", host["id"], views) if views else "")
    # Build Level-2 scoped toolbars (including native Matryoshka top toolbar for view/host tabs!)
    is_collab = any(sp.get("panel") == "stream" for sp in lay.get("right", []))
    l2_bars = {}
    if bar:
        top_sz = "4.8rem" if (_embeds(host) and views) else "2.4rem"
        l2_bars["top"] = UI.toolbar(side="top", content=bar, size=top_sz, id=f"""cv-l2-top-{face["id"]}""", nesting_level=2, start_open=True, resizable=False)
    if lay.get("left"):
        left_h = await _region_inner(request, state, "left")
        l2_bars["left"] = UI.toolbar(side="left", content=f"""<div id="cv-left">{left_h}</div>""", size="min(22rem, 85vw)" if is_collab else "min(20rem, 85vw)", id="cv-leftbar", nesting_level=2, phone_closed=True, close_on_select=False, start_open=True, resizable=True)
    if lay.get("right"):
        right_h = await _region_inner(request, state, "right")
        l2_bars["right"] = UI.toolbar(side="right", content=f"""<div id="cv-right">{right_h}</div>""", size="min(26rem, 90vw)" if is_collab else "20rem", id="cv-rightbar", nesting_level=2, phone_closed=True, phone_full=is_collab, start_open=True, resizable=True)
    if lay.get("bottom"):
        bot_h = await _region_inner(request, state, "bottom")
        l2_bars["bottom"] = UI.toolbar(side="bottom", content=f"""<div id="cv-bottom">{bot_h}</div>""", size="16rem", id="cv-bottombar", nesting_level=2, phone_closed=True, start_open=False, resizable=True)

    main_h = await _region_inner(request, state, "main", msg)
    frame_h = UI.frame(main_h, toolbars=l2_bars, nesting_level=2, shell_id=f"""cv-l2-{face["id"]}-{vid or "main"}""") if l2_bars else main_h
    return f"""<div class="cv-l2-host">{frame_h}</div>"""

async def _tab_content(request, state: dict):
    state = _tabs(state, _user(request))
    return state, await _region(request, state, "main")

def _with_sides(base_fn):
    async def _h(request, payload, imr):
        state = _tabs(await TM._load(request), _user(request))
        await TM._save(request, state)
        tab = state["tabs"].get(payload.get("id"), {})
        return await base_fn(request, {**payload, "label": tab.get("label", "Tab"), "icon": tab.get("icon", "")}, imr)
    return _h

async def _refresh(request, imr, face_id: str, msg: str = "", regions: tuple = ()):
    state = _tabs(await TM._load(request), _user(request))
    if _guest(AV.lib.get("face", state["active"]), state["tabs"][state["active"]])[0] is None or state["tabs"][state["active"]]["embed"].split(":")[0] != face_id: state["active"] = _host(face_id)
    if not regions or "main" in regions:
        imr.oob(await _region(request, state, "main", msg), "cv-workspace")
    else:
        for region in regions:
            if region in REGIONS:
                imr.oob(await _region(request, state, region, msg), REGIONS[region])
        if msg: imr.oob(msg, "cv-msg")
    return imr

# --- Routes and init ---

@router.get("")
@router.get("/")
async def root(request: Request):
    """Level-1 Corvid Module Frame: owns ONLY the top Face tab bar (`cv-top`) and `#cv-workspace`. View-specific toolbars live inside Level-2 sub-frames."""
    state = _tabs(await TM._load(request), _user(request))
    bars = {"top": UI.toolbar(side="top", content=await TM.tab_bar_fn(state, "cv-tab-bar", "corvid", 1, allow_new=False, closable=False), size="2.5rem", id="cv-top", nesting_level=1, start_open=True, resizable=False)}
    return ENV["templates"].TemplateResponse(name="base.html", request=request, context={"request": request, "user": request.state.user, "nesting_level": 1, "shell_id": IM.branch_id, "content": f"""<div id="cv-workspace">{await _region(request, state, "main")}</div>""", "extra_css": CSS + CM.CSS, "extra_script": CM.SCRIPT + KEEP_OPEN_JS, "toolbars": bars})

@router.post("/upload", response_class=HTMLResponse)
async def upload(request: Request):
    form = await request.form()
    field, fm, rel = str(form["field"]), AV.space(str(form["space"]))[0], "/".join(x for x in (str(form.get("parent") or ""), str(form.get("new_folder") or "").strip()) if x)
    folder = fm.safe_rel(rel) if rel else ""
    saved = await fm.save_uploads(folder, form.getlist("files"))
    pl = AV.lib.get("pipeline", str(form["pid"]))
    return HTMLResponse(await _run_form_html(request, str(form["face"]), pl["id"], str(form["key"]), {field: saved, pl["params"][field]["space_from"]: str(form["space"])}))

@router.post("/attach", response_class=HTMLResponse)
async def attach(request: Request): return await MEDIA.attach(request)
@router.get("/talkfile/{cid}/{name}")
async def talk_file(request: Request, cid: str, name: str, small: int = 0): return await MEDIA.talk_file(request, cid, name, bool(small))
@router.post("/temp_pool/upload", response_class=HTMLResponse)
async def temp_pool_upload(request: Request): return await BESIDE["pool_view"].upload(request)
@router.get("/temp_pool/file/{name:path}")
async def temp_pool_file(request: Request, name: str): return await BESIDE["pool_view"].file(request, name)
@router.get("/temp_pool", response_class=HTMLResponse)
async def temp_pool_get(request: Request, face: str = "tessa"): return await BESIDE["pool_view"].get(request, face)
@router.get("/media/{space}/{path:path}")
async def media_file(request: Request, space: str, path: str): return await MEDIA.media_file(request, space, path)
@router.get("/thumb/{space}/{path:path}")
async def thumb_file(request: Request, space: str, path: str): return await MEDIA.thumb_file(request, space, path)
@router.get("/audio/{name}")
async def audio_file(request: Request, name: str): return await MEDIA.audio_file(request, name)
@router.get("/install", response_class=HTMLResponse)
async def install(pid: str, name: str): return HTMLResponse(MACHINES.install_view(pid, name))
@router.get("/now", response_class=HTMLResponse)
async def now(request: Request, face: str): return HTMLResponse(await FIGURES.now_html(request, face))
@router.get("/collab_bottom", response_class=HTMLResponse)
async def collab_bottom(request: Request, face: str, host: str):
    f, state = AV.lib.get("face", face), _tabs(await TM._load(request))
    return HTMLResponse(await BESIDE["status_view"].p_collab_bottom(SimpleNamespace(request=request, face=f, spec={"panel": "collab_bottom"}, key="collab:bottom.0", tab=state["tabs"].get(host, {}), host=host)))

@router.get("/run_view", response_class=HTMLResponse)
async def run_view(request: Request, id: str): return HTMLResponse(_run_view(_run(request, id), request) if id in AV.director.runs else "")

@router.get("/tessa_ctl", response_class=HTMLResponse)
async def tessa_ctl(request: Request, face: str, host: str):
    f, state = AV.lib.get("face", face), _tabs(await TM._load(request))
    return HTMLResponse(await BESIDE["status_view"].p_tessa_controls(SimpleNamespace(request=request, face=f, spec={"panel": "tessa_controls"}, key="collab:right.0", tab=state["tabs"].get(host, {}), host=host)))

@router.get("/panel", response_class=HTMLResponse)
async def panel(request: Request, face: str, view: str, region: str, n: int, host: str, bare: int = 0):
    f, state = AV.lib.get("face", face), _tabs(await TM._load(request))
    spec = _layout(f, {"view": view})[region][n]
    inner = await _panel(SimpleNamespace(request=request, face=f, spec=spec, key=f"{view}:{region}.{n}", tab=state["tabs"].get(host, {}), host=host))
    return HTMLResponse(inner if bare else _panel_box(face, view, region, n, host, spec, inner))
@router.get("/offer_status", response_class=HTMLResponse)
async def offer_status(request: Request, pid: str): return HTMLResponse(BESIDE["shelf"].offer_status(next(o for o in _offers_now() if o["p"]["id"] == pid)))
@router.get("/machines_grid", response_class=HTMLResponse)
async def machines_grid(request: Request, face: str):
    looks = [await MACHINES._look(o["p"]) for o in _offers_now() if not o["p"].get("speaks")]
    return HTMLResponse(MACHINES.grid_box(face, looks, MACHINES._source()))
@router.get("/machine_section", response_class=HTMLResponse)
async def machine_section(request: Request, face: str, pid: str, open: str = ""): return HTMLResponse(await MACHINES.section(face, _admin(request), await MACHINES._look(AV.lib.get("provider", pid)), MACHINES._source(), bool(open)))
@router.get("/machine_age", response_class=HTMLResponse)
async def machine_age(request: Request, face: str, pid: str, t: float): return HTMLResponse(MACHINES.age_chip(face, pid, {**(AV.seen.rows.get(f"{pid}:modules") or {"t": 0.0, "error": ""}), "t": t}))
@router.get("/loading", response_class=HTMLResponse)
async def loading_row(request: Request, pid: str, face: str = "", inside: int = 0, wrap: int = 0): return HTMLResponse(await (BESIDE["loading_view"].wrapped(AV.lib.get("provider", pid), face) if wrap else BESIDE["loading_view"].row(AV.lib.get("provider", pid), face, bool(inside))))
@router.get("/prompts", response_class=HTMLResponse)
async def prompts_list(request: Request, face: str): return HTMLResponse(await BESIDE["prompts_view"].p_prompts(SimpleNamespace(request=request, face=AV.lib.get("face", face), key="", spec={})))
@router.get("/spread_row", response_class=HTMLResponse)
async def spread_row(request: Request, face: str, pid: str): return HTMLResponse(await BESIDE["spread_view"].row(face, pid))
@router.get("/catalog", response_class=HTMLResponse)
async def catalog_body(request: Request, face: str): return HTMLResponse(BESIDE["catalog_view"].body(_user(request), face))
@router.get("/report", response_class=HTMLResponse)
async def report(request: Request): return HTMLResponse(BESIDE["report_view"].report_html())
@router.get("/code_updates", response_class=HTMLResponse)
async def code_updates(request: Request): return HTMLResponse(MACHINES.updates_html(int(request.query_params.get("seen") or 0)))
@router.get("/downloads", response_class=HTMLResponse)
async def downloads(request: Request, face: str): return HTMLResponse(await BESIDE["resources_view"].downloads_html(face) if _admin(request) else "")
@router.get("/voice_pick", response_class=HTMLResponse)
async def voice_pick(request: Request, face: str, cid: str): return await MEDIA.voice_pick_get(request, face, cid)
@router.get("/res_tests", response_class=HTMLResponse)
async def res_tests(request: Request, face: str = ""): return HTMLResponse(BESIDE["resources_view"].tests_html(face if _admin(request) else ""))
@router.get("/runs", response_class=HTMLResponse)
async def runs(request: Request, face: str, key: str): return HTMLResponse(_run_list(request, AV.lib.get("face", face), key))
@router.api_route("/avatar/{pid}/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def avatar_proxy(request: Request, pid: str, path: str): return await AVATAR.proxy_http(request, pid, path)
@router.websocket("/avatar/{pid}/ws")
async def avatar_ws(websocket: WebSocket, pid: str): await AVATAR.proxy_ws(websocket, pid)

def init_module(env: dict):
    global UI, BI, WS, IM, TM, CM, AV, PROV, ROLES, SEEN, STEPS, DATA, AVP
    ENV.update(env)
    BI, WS, UI = env["tools"]["built_ins"], env["ws"], env["templates"].env.globals["UI"]
    AV, PROV, ROLES, SEEN, STEPS, DATA = env["tools"]["aviary"].AVIARY, env["tools"]["aviary"].providers, env["tools"]["aviary"].roles, env["tools"]["aviary"].seen, env["tools"]["aviary"].steps, Path(env["data_dir"])
    AVP = env["tools"]["aviary"].P
    AV.lib.shipped.append(Path(__file__).parent / "library")
    if hasattr(AV.director, "on_state") and _on_run_state not in AV.director.on_state: AV.director.on_state.append(_on_run_state)
    if hasattr(AV, "executive"):
        AV.executive.stream_reply_cb = _exec_reply
        AV.executive.wake_main_cb = _exec_wake_main
        AV.executive.event_cb = AVATAR.on_exec_event
    for p in ("now", "runs", "panel", "loading", "machine_age", "machine_section", "machines_grid", "downloads", "install", "offer_status", "res_tests", "voice_pick", "code_updates", "report"): env.get("quiet_log", lambda x: None)(f"{_P}/{p}")
    IM = env["InterfaceManager"](nesting_level=1, db_path=f"""{env["data_dir"]}/im_registry.db""")
    TM = BI.TabManager(namespace="corvid", tab_bar_id="cv-tab-bar", content_id="cv-workspace", render_content_fn=_tab_content, intent_prefix="corvid", IM=IM, scope="user", allow_new=False, closable=False)
    for intent in ("open", "focus"): IM.scripts[f"corvid_{intent}_tab"] = [_with_sides(getattr(TM, f"_{intent}"))]
    CM_OPTS.update(namespace="corvid", view_style="bubble", stream_toggle=False, think_toggle=True, stop_enabled=True, pin_enabled=True, allow_edit=True, allow_delete=True, allow_copy=True, show_info=True, show_model=True, markdown_mode="standard", action_intent_prefix="corvid", branch_id=IM.branch_id, nesting_level=1, IM=IM, intent_name="corvid_say", on_submit=_h_say, placeholder="Say something… (Ctrl+Enter to send)")
    CM = BI.ChatManager(**CM_OPTS)
    IM.scripts.update({f"corvid_{k}": [fn] for k, fn in {"run_form": _h_run_form, "run_edit": _h_run_edit, "run_amend": _h_run_amend, "run_draft": _h_run_draft, "run_setup": _h_run_setup, "run_start": _h_run_start, "run_go": _h_run_go, "run_stop": _h_run_stop, "run_view": _h_run_view, "run_decide": _h_run_decide, "review": _h_review, "review_batch": _h_review_batch, "review_project": _h_review_project, "review_look": _h_review_look, "pin": _h_pin, "talk_new": _h_talk_new, "talk_del": _h_talk_del, "talk_meta": _h_talk_meta, "talk_meta_save": _h_talk_meta_save, "talk_branch": _h_talk_branch, "stop": _h_stop, "msg_delete": _h_msg_delete, "msg_retry": _h_msg_retry, "msg_edit_form": _h_msg_edit_form, "msg_edit_save": _h_msg_edit_save, "msg_docx": _h_msg_docx, "param_save": _h_param_save, "talk_pipe": _h_talk_pipe, "talk_mode": _h_talk_mode, "mode_save": _h_mode_save, "run_remove": _h_run_remove, "run_again": _h_run_again}.items()})
    for mod in BESIDE.values(): mod.init(_Live())
    env["register_service"]("corvid", {"run_setup": run_setup, "learning_gather": BESIDE["learn_view"].gather, "stream_new_day": BESIDE["night_view"].new_day})
    env["register_startup"](BESIDE["night_view"].loop)
    env["register_startup"](BESIDE["learn_view"].loop)
    env["register_startup"](BESIDE["notes_view"].loop)
    print(f"""[corvid] ready | faces: {[f["id"] for f in _faces()]}""")

async def run_setup(setup: str) -> str:
    s = AV.lib.get("setup", setup)
    pl = AV.lib.get("pipeline", s["pipeline"])
    rid = await AV.start(pl, {**{k: v.get("default") for k, v in (pl.get("params") or {}).items() if "default" in v}, **(s.get("inputs") or {})}, owner=s.get("owner", ""), pins=s.get("pins") or {}, may=[w for w in _LIMITS if AV.allows(w, s.get("owner", ""), False)])
    return f"""started {s.get("name") or setup} (run {rid})"""

KEEP_OPEN_JS = """
if (!window.cvKeepOpen) {
    window.cvKeepOpen = {};
    var keep = function(root){ if (root && root.querySelectorAll) root.querySelectorAll('details[id]').forEach(function(d){ window.cvKeepOpen[d.id] = d.open; }); };
    document.addEventListener('click', function(e){ var s = e.target.closest && e.target.closest('summary'), d = s && s.parentElement; if (d && d.tagName === 'DETAILS' && d.id) setTimeout(function(){ window.cvKeepOpen[d.id] = d.open; }, 0); }, true);
    document.body.addEventListener('htmx:beforeSwap', function(e){ keep(e.detail.target); });
    document.body.addEventListener('htmx:oobBeforeSwap', function(e){ keep(e.detail.target); });
    window.cvRestoreOpen = function(root){ if (!root || !root.querySelectorAll) return; var all = Array.prototype.slice.call(root.querySelectorAll('details[id]')); if (root.matches && root.matches('details[id]')) all.push(root); all.forEach(function(d){ if (d.id in window.cvKeepOpen && d.open !== window.cvKeepOpen[d.id]) d.open = window.cvKeepOpen[d.id]; }); };
    document.body.addEventListener('htmx:load', function(e){ window.cvRestoreOpen(e.detail.elt); });
    document.body.addEventListener('htmx:afterSettle', function(){ window.cvRestoreOpen(document); });
}
window._cvLastRef = window._cvLastRef || {};
window._cvScrollY = window._cvScrollY || {};
if (!window._cvScrollGuard) {
    window._cvScrollGuard = 1;
    var _saveScr = function(){ document.querySelectorAll('.scroll-pane.cv').forEach(function(p, i){ window._cvScrollY[i] = p.scrollTop; }); };
    var _restScr = function(){ document.querySelectorAll('.scroll-pane.cv').forEach(function(p, i){ if (typeof window._cvScrollY[i] === 'number' && window._cvScrollY[i] > 0 && p.scrollTop === 0) p.scrollTop = window._cvScrollY[i]; }); };
    document.body.addEventListener('htmx:beforeSwap', _saveScr);
    document.body.addEventListener('htmx:afterSettle', _restScr);
}
window.cvChanged = window.cvChanged || function (tags) {
    var now = Date.now(), matched = [];
    document.querySelectorAll('[data-tags]').forEach(function (el) {
        var mine = el.dataset.tags.split(' ');
        if (!(tags.indexOf('*') >= 0 || mine.some(function (t) { return tags.indexOf(t) >= 0 || tags.indexOf(t.split(':')[0]) >= 0; }))) return;
        matched.push(el);
    });
    matched.forEach(function (el) {
        if (matched.some(function (other) { return other !== el && other.contains(el); })) return;
        var key = el.id || el.getAttribute('hx-get') || el.dataset.tags;
        var last = window._cvLastRef[key] || 0;
        if (now - last < 2500) return;
        if (el.querySelector('.cv-form, .cv-log')) { el.classList.add('cv-stale'); el.title = 'Changed since it was drawn'; return; }
        window._cvLastRef[key] = now;
        htmx.trigger(el, 'cv-refresh');
    });
};
if (!window.cvChangedHeard) {
    window.cvChangedHeard = 1;
    var _onCvCh = function (e) { if (e._cvDone) return; e._cvDone = 1; cvChanged((e.detail || {}).tags || []); };
    document.addEventListener('cv-changed', _onCvCh);
    document.body.addEventListener('cv-changed', _onCvCh);
    document.body.addEventListener('htmx:afterSettle', function () { document.querySelectorAll('.cv-stale').forEach(function (el) { if (el.querySelector('.cv-form, .cv-log')) return; el.classList.remove('cv-stale'); htmx.trigger(el, 'cv-refresh'); }); });
}
"""

CSS = """
.cv{font-size:.8rem;padding:.3rem .5rem}.cv-sec{border:var(--border-thick) solid var(--border);border-radius:var(--radius);padding:.4rem .55rem;margin:.4rem 0;background:var(--surface)}
.cv-dim{font-size:.72rem;color:var(--text_muted)}.cv-stale{outline:.1em dashed var(--accent)}.cv-key{min-width:7rem}.cv-on{border-color:var(--accent);background:var(--accent_dim)}.cv-small{font-size:.65rem}.cv-link{cursor:pointer}
.cv-ok{color:#00ffa2}.cv-mid{color:#ffcc00}.cv-bad{color:#ff6b6b}.cv-danger{color:#ff6b6b}#cv-workspace{height:100%;min-height:0;display:flex;flex-direction:column}#cv-workspace>.cv{flex:1;min-height:0;overflow-y:auto}.cv-chat{flex:1;min-height:0;height:100%}#cv-workspace>.tabs-container{flex:none}.cv-role{margin:.35rem 0;padding:.25rem 0;border-top:var(--border-thick) solid var(--border)}.cv-edit{width:100%}.cv-machine{border:var(--border-thick) solid var(--border);border-radius:var(--radius);padding:.3rem .5rem;margin:.35rem 0}.cv-machine>summary{cursor:pointer}.cv-gallery{height:72vh}.cv-graph{height:68vh;min-height:20rem;border:var(--border-thick) solid var(--border);border-radius:var(--radius)}
.cv-form{border-left:3px solid var(--accent);padding:.3rem .5rem;margin:.3rem 0}.cv-log{max-height:18rem;font-size:.7rem;overflow:auto;white-space:pre-wrap}.cv-json{width:100%;min-height:18rem;font-size:.72rem}.cv-doc{max-height:60vh;overflow:auto;font-size:.75rem}.cv-lib-form textarea[name="o_text"]{min-height:20rem}
.cv-note{border-left:3px solid var(--accent);padding:.3rem .5rem;margin:.3rem 0}.cv-err{border-left:.2em solid #ff6b6b;padding:.3rem .5rem;margin:.3rem 0}
.cv-tbl{border-collapse:collapse;font-size:.72rem;margin:.2rem 0 .5rem}.cv-tbl td,.cv-tbl th{border:var(--border-thick) solid var(--border);padding:.12rem .4rem;text-align:left;vertical-align:top;word-break:normal;overflow-wrap:anywhere}.cv-tbl td:first-child{min-width:7em}.cv-tbl tr.cv-group td{border-top:calc(var(--border-thick) * 3) solid var(--border)}.cv-tbl.cv-roomy td,.cv-tbl.cv-roomy th{padding:.25rem .7rem}
.cv-l2-host{flex:1;min-height:0;display:flex;flex-direction:column;overflow:hidden;position:relative}
#cv-left,#cv-right,#cv-bottom{flex:1;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden}
#cv-bottom>.cv-panel,#cv-left>.cv-panel{flex:1;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden}
#cv-left>.cv,#cv-right>.cv,#cv-bottom>.cv{flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch}
.toolbar-bottom>.toolbar-internal{overflow:hidden}
.cv-bar-frame,.cv-interaction-frame{flex:1;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden}
.cv-bar-top,.cv-interaction-top{flex:none;padding:.35rem .45rem;border-bottom:var(--border-thick) solid var(--border);background:var(--bg_panel);z-index:5}
.cv-bar-body{flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch;overscroll-behavior:contain;padding:.35rem .5rem}
.cv-interaction-chat{flex:1;min-height:0;overflow:hidden;height:auto!important}
.cv-night{display:flex;flex-wrap:wrap;gap:.25rem .9rem;align-items:center;font-size:.74rem;margin:.3rem 0}.cv-night .module-select{margin:0;padding:.12rem .3rem;font-size:.74rem}.cv-night label{display:inline-flex;align-items:center;gap:.3rem;flex-wrap:wrap}
.cv-static-ctl{font-size:.72rem;line-height:1.35}
.cv-ctl-head{display:flex;flex-wrap:nowrap;align-items:center;gap:.35rem;white-space:nowrap;overflow:hidden}.cv-ctl-head>b{font-size:.82rem;overflow:hidden;text-overflow:ellipsis;flex:0 1 auto}.cv-ctl-head>.cv-ib:last-child{margin-left:auto}
.cv-ctl-acts{display:flex;flex-wrap:wrap;align-items:center;gap:.2rem;margin:.1rem 0 .2rem}.cv-ctl-acts .ui-btn,.cv-ctl-head .ui-btn{margin:0;padding:.12rem .45rem;border-radius:.25rem;font-size:.68rem;line-height:1.3;min-height:0}
.cv-ctl-pick{font-size:.68rem;padding:.08rem .15rem;margin:0;border:var(--border-thick) solid var(--border);border-radius:.25rem;background:var(--bg);color:var(--text);max-width:11rem}
.cv-ib{background:none;border:0;color:var(--text_muted);font-size:.68rem;padding:0 .25rem;margin:0;cursor:pointer;line-height:1.3}.cv-ib:hover{color:var(--accent)}.cv-ib.cv-danger{color:#ff6b6b}
.cv-slots{margin-top:.15rem;border-top:var(--border-thick) solid var(--border)}.cv-slots>summary{cursor:pointer;color:var(--text_muted);font-size:.68rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:.1rem 0}
.cv-slots[open]{max-height:38dvh;overflow-y:auto}
.cv-sl{display:grid;grid-template-columns:1.7rem minmax(0,1fr) auto auto auto auto;align-items:baseline;column-gap:.35rem;padding:.08rem 0;font-size:.7rem;border-top:var(--border-thick) solid color-mix(in srgb,var(--border) 55%,transparent)}
.cv-sl-what{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cv-sl-state{white-space:nowrap;font-size:.66rem}.cv-sl-line{grid-column:2/-1;font-size:.64rem;color:var(--text_muted);font-family:var(--font-mono);overflow-wrap:anywhere}
.cv-now-text{max-height:14rem;overflow:auto;font-size:.7rem}
.cv-server{margin:.25rem 0 .35rem}
.cv-sl-looks{font-size:.66rem;padding-left:2.05rem}.cv-sl-looks>summary{cursor:pointer;color:var(--text_muted)}.cv-sl-looks>div{overflow-wrap:anywhere}

.cv-main-frame{flex:1;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden;position:relative}
.cv-main-body{flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch}
.cv-avatar-drawer{flex:none;height:var(--cv-av-h,24dvh);min-height:8rem;max-height:48dvh;display:flex;flex-direction:column;border-bottom:var(--border-thick) solid var(--border);background:var(--surface);overflow:hidden;transition:height .2s ease}
.cv-avatar-frame{flex:1;width:100%;height:100%;min-height:0;border:0;background:transparent;display:block}
.cv-avatar-overlay{position:absolute;right:.6rem;bottom:.6rem;width:min(18rem,42vw);height:min(22rem,42dvh);z-index:18;display:flex;flex-direction:column;pointer-events:none;border-radius:var(--radius);overflow:visible}
.cv-avatar-overlay .cv-avatar-frame{pointer-events:none}
@media (max-width:46rem){
  .cv-interaction-top{padding:.22rem .32rem}
  .cv-avatar-drawer{height:min(var(--cv-av-h,24dvh),13.5rem);min-height:6.5rem}
  .cv-avatar-overlay{width:min(13rem,52vw);height:min(15rem,36dvh);right:.3rem;bottom:.3rem}
  .cv-bar-body,.cv-main-body{padding:.25rem .35rem}
}
"""
