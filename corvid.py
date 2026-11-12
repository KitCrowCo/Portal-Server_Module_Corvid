"""corvid.py - Corvid: the faces of Aviary. A face is a manifest (library kind "face"): a name and the panels it puts in the page's three regions - "main" (the workspace), "left" and "right" (the side toolbars). This file draws any face from the panels below and holds no face of its own: a new face, or a changed one, is data.
Built from the portal's own parts: faces are tabs (TabManager) in the top toolbar, a conversation is the portal's chat interface (ChatManager), every form is settings fields (SettingField / SettingsGroup). What is specific to Corvid is only how those are fed from the engine.
The panels know Aviary (tools/aviary) and nothing under it: no machine, model or program is named here. What a panel shows comes from the library, the providers' own answers and the runs.
A face may have "views" (each with its own three regions) when one screen is not enough for a focused tool. A face that lists others under "embeds" can show any of their views in its own workspace, beside its own toolbars (Tessa shows the focused tools this way).
How much a face shows of a pipeline's inputs is data: "show": {input: "shown" | "advanced" | "fixed", "*": the rest, "roles": the role choices}, on a conversation panel or a runs panel ("show_for": {pipeline: {...}} for one pipeline); "inputs" gives the values that hold where nothing is shown.
Panels: params (the inputs of the conversation's pipeline at their levels: pipeline default, the face's, this conversation's), assets / records (what a provider lets a manager make there, and what such a thing holds), conversation / conversations / roles (a talk whose every turn is a run of the pipeline the face names, with the inputs the face gives it; the talks kept; who fills that pipeline's roles in this talk), runs (start a pipeline, follow and steer its runs), review (what work proposed to change in a space, to accept or reject), providers / bindings / limits / guide / library (where work is done, who fills which role by default, what the owner allows runs beyond the default, what is still missing, the stored objects as they are)."""
import re, json, html, time, uuid, asyncio, traceback, importlib.util
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, quote
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

MODULE_META = {"label": "Corvid", "icon": "&#x1F426;", "description": "Faces of Aviary: converse, hand off work, see and steer what runs", "persistence": "user"}
router = APIRouter(redirect_slashes=False)
ENV, UI, BI, WS, IM, TM, CM, AV, PROV, ROLES, DATA, _P = {}, None, None, None, None, None, None, None, None, None, None, "/module/corvid"
LIVE, _STATE = ("running", "stopping"), {"done": "cv-ok", "running": "cv-mid", "stopping": "cv-mid", "interrupted": "cv-mid", "next": "cv-mid", "held": "cv-bad", "failed": "cv-bad", "unplaced": "cv-bad"}
REGIONS = {"main": "cv-workspace", "left": "cv-left", "right": "cv-right"}
CM_OPTS, CMS = {}, {}   # the chat interface's settings in Corvid, and one chat interface per face setting that differs from them
class _Live:
    """A live view of this module's globals for the helper files beside it: what they read is what is here now."""
    def __getattr__(self, k): return globals()[k]
def _beside(name: str):
    """A helper file beside this one, loaded by path the way the portal loads this module. Each holds panels of one subject, reads this file's parts through a live view (C, given to its init) and registers its own intents there."""
    spec = importlib.util.spec_from_file_location(f"modules.corvid_{name}", Path(__file__).parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
BESIDE = {name: _beside(name) for name in ("media", "assets", "machines", "figures")}   # media: gallery and voice; assets: what providers hold (assets, records, graph); machines: each provider's programs, services and locations; figures: what runs measured (chart, usage)
MEDIA, ASSETS, MACHINES, FIGURES = BESIDE["media"], BESIDE["assets"], BESIDE["machines"], BESIDE["figures"]

# --- Parts ---

def _esc(s) -> str: return html.escape("" if s is None else str(s), quote=True)
def _attr(name: str, v: str) -> str: return f""" {name}="{_esc(v)}" """.rstrip() if v else ""
def _act(t: str, confirm: str = None, include: str = None, **kw) -> str: return f"""hx-post="/im/in" hx-swap="none" hx-vals="{_esc(json.dumps({"type": "corvid_" + t, "branch": IM.branch_id, "lvl": 1, **kw}))}"{_attr("hx-include", include)}{_attr("hx-confirm", confirm)}"""
def _btn(label: str, t: str, cls: str = "ui-btn", title: str = "", **kw) -> str: return f"""<button type="button" class="{cls}"{_attr("title", title)} {_act(t, **kw)}>{label}</button>"""
def _dim(text: str) -> str: return f"""<div class="cv-dim">{text}</div>""" if text else ""
def _note_oob(text: str, bad: bool = True) -> str: return f"""<div id="cv-msg" hx-swap-oob="innerHTML">{_note(text, bad)}</div>"""   # a note pushed to the page while nothing asked for it
def _note(text: str, bad: bool = False) -> str: return f"""<div class="{"cv-err" if bad else "cv-note"}">{_esc(text)}</div>"""
def _shown(v) -> str: return "" if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
def _elid(s: str) -> str: return re.sub(r"[^\w-]", "_", s)   # a name made fit for an element id
def _slug(s: str) -> str: return re.sub(r"[^\w.-]", "", re.sub(r"[\s-]+", "-", s.strip().lower()))
def _when(t) -> str: return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""
def _user(request) -> str: return request.state.user.username
def _admin(request) -> bool: return getattr(request.state.user, "role", "") == "admin"
def _sec(title: str, body: str) -> str: return f"""<div class="cv-sec"><b>{_esc(title)}</b>{body}</div>"""
def _tab_row(bar_id: str, host_id: str, items: list) -> str:
    """A row of the portal's own tabs (UI.tab_bar / UI.tab) that switch something shown inside a face: items [(label, active, values for the face's open intent)]."""
    return UI.tab_bar("".join(UI.tab(_esc(label), active=on, focus_attrs=_act("open_tab", id=host_id, **kw)) for label, on, kw in items), id=bar_id, nesting_level=2)

def _faces() -> list: return sorted(AV.lib.list("face"), key=lambda f: f.get("order", 50))
def _layout(face: dict, tab: dict) -> dict:
    """The panels of the face's three regions as they are now: the face's own, or those of the view its tab shows when the face has views (a focused tool with more than one screen)."""
    return next((v for v in face["views"] if v["id"] == tab.get("view")), face["views"][0]) if face.get("views") else face
def _spec(face: dict, key: str) -> dict: return _layout(face, {"view": key.split(":")[0]})[key.split(":")[1].split(".")[0]][int(key.split(".")[1])]   # key: "<view id>:<region>.<n>"
def _conv_spec(face: dict) -> dict: return next(sp for lay in (face.get("views") or [face]) for sp in lay.get("main", []) if sp["panel"] == "conversation")
def _pipe(spec: dict, t: dict) -> str: return t.get("pipeline") if t.get("pipeline") in spec.get("pipelines", []) else spec["pipeline"]   # the conversation's own choice among those the face allows, else the face's
def _cm(face_id: str):
    """The portal's chat interface as the face sets it: the face's "chat" {ChatManager option: value} over Corvid's defaults; one per distinct setting."""
    o, key = (AV.lib.get("face", face_id).get("chat") or {}) if AV.lib.has("face", face_id) else {}, ""
    if not o: return CM
    if (key := json.dumps(o, sort_keys=True)) not in CMS: CMS[key] = BI.ChatManager(**{**CM_OPTS, **o})
    return CMS[key]
def _guest(host: dict, tab: dict) -> tuple:
    """(guest face, its view id) when the host shows another face's view in its workspace, else (None, "")."""
    fid, _, vid = (tab.get("embed") or "").partition(":")
    return (AV.lib.get("face", fid), vid) if fid in host.get("embeds", []) and AV.lib.has("face", fid) else (None, "")

def _cands(role: str, profiles: list) -> list: return ROLES.candidates(AV.lib, role, [x for x in profiles if AV.lib.has("bindings", x)])

def _group(fields: list):
    """Settings fields used as a form: rendered and parsed here, stored by the caller. Drawn in the portal's compact form (.settings-compact: label and control on one line, the hint under them)."""
    g = BI.SettingsGroup("form", "", fields, "")
    g.render = lambda values, fm=None, name_prefix="", draw=g.render: f"""<div class="settings-compact">{draw(values, fm=fm, name_prefix=name_prefix)}</div>"""
    return g

# --- What providers offer (asked for at most every few seconds, all at once) ---

_OFFERS = {"t": 0.0, "rows": []}

async def _offers() -> list:
    """[{"p": provider, "assets": [its assets], "error": why it did not answer}] for every provider in the library."""
    async def one(p):
        try: return {"p": p, "assets": await PROV.assets(p, timeout=4.0), "error": ""}
        except PROV.ProviderError as e: return {"p": p, "assets": [], "error": str(e)}
    if time.time() - _OFFERS["t"] > 5: _OFFERS.update(t=time.time(), rows=list(await asyncio.gather(*(one(p) for p in AV.lib.list("provider")))))
    return _OFFERS["rows"]

def _choices(offers: list, need: dict, empty: str) -> list:
    """Select options for one role: every asset a provider offers for all the role needs, as "<provider id>|<asset>"."""
    fits = lambda a: all(c in a.get("capabilities", []) for c in need.get("needs") or [])
    return [("", empty)] + [(o["p"]["id"] + "|" + a["name"], a["name"] + "  -  " + (o["p"].get("name") or o["p"]["id"])) for o in offers for a in o["assets"] if fits(a)]

def _role_fields(roles: dict, offers: list, empty: str) -> list: return [BI.SettingField(r, r, "select", options=_choices(offers, need, empty), hint=" | ".join(x for x in (need.get("about", ""), "needs: " + ", ".join(need.get("needs") or [])) if x)) for r, need in roles.items()]
def _role_values(bound: dict) -> dict: return {r: (b.get("provider", "") + "|" + b["asset"]) if b.get("asset") else "" for r, b in bound.items()}
def _picked(form: dict, roles: dict, prefix: str = "") -> dict: return {r: dict(zip(("provider", "asset"), form[prefix + r].split("|", 1))) for r in roles if form.get(prefix + r)}
def older(e: Exception, what: str) -> str:
    """A provider's error in words. A route the machine does not know (404 without a reason of its own) means its Magpie is older than what this portal asks of it: said so, with what to do."""
    return f"""{e} - this machine's Magpie has no way to {what} yet: it is older than this portal's Corvid. Bring Magpie on it up to date (copy the Magpie files to it and restart the node), then try again.""" if '"detail":"Not Found"' in str(e) else str(e)

def _unreached(offers: list) -> str: return "".join(_note(o["error"], True) for o in offers if o["error"])
def _all_roles() -> dict:
    """Every role any pipeline in the library names, with what they say of it together: the capabilities any of them needs, every fact any of them works out for its cases, what each says it is for."""
    out = {}
    for pl in AV.lib.list("pipeline"):
        for r, need in (pl.get("roles") or {}).items():
            o = out.setdefault(r, {"needs": [], "facts": {}, "abouts": []})
            o["needs"] += [c for c in need.get("needs") or [] if c not in o["needs"]]
            o["facts"].update(need.get("facts") or {})
            if need.get("about") and need["about"] not in o["abouts"]: o["abouts"].append(need["about"])
    return {r: {**o, "about": " / ".join(o["abouts"])} for r, o in out.items()}
def _profile(pid: str) -> dict: return AV.lib.get("bindings", pid) if AV.lib.has("bindings", pid) else {"id": pid, "roles": {}}
def _no_pipelines() -> str: return _note(f"""The library holds no pipelines, so there are no roles to fill and nothing to run. The shipped ones belong in {AV.lib.shipped[0] / "pipeline"} (chat_turn.json, measure_text.json); that folder is empty or missing on this portal.""", True)

# --- Panels: providers, bindings, guide, library ---

def _provider_form(face_id: str, p: dict = None) -> str:
    key_hint = "A Magpie node: its own key, the admin key it showed when it was installed or another key made on that node. Another server: its API key, if it asks for one." + (" Leave empty to keep the stored one." if p else "")
    speaks = BI.SettingField("speaks", "What it speaks", "select", options=[("", "the node contract (a Magpie node)")] + [(t["id"], (t.get("name") or t["id"]) + " - through a translator") for t in AV.lib.list("translator")], hint="A server that is not a Magpie node (an Ollama server on a work machine, ...) is used through a translator: chat and embeddings as that server offers them, nothing of its memory or programs.")
    g = _group([BI.SettingField("name", "Name", "text", hint="What you call this machine."), BI.SettingField("url", "Address", "text", hint="host:port, for example 192.168.1.20:8790 (a Magpie node) or 192.168.1.30:11434 (an Ollama server)"), speaks, BI.SettingField("key", "API key", "password", hint=key_hint)])
    return f"""<form class="cv-form" id="cv-prov-f" onsubmit="return false"><b>{"Change " + _esc(p.get("name") or p["id"]) if p else "Add a provider"}</b>{g.render({"name": (p or {}).get("name", ""), "url": (p or {}).get("url", ""), "speaks": (p or {}).get("speaks", ""), "key": ""})}<div class="row"><span class="grow"></span>{_btn("Save", "provider_save", face=face_id, id=(p or {}).get("id", ""), include="#cv-prov-f")}{_btn("Cancel", "provider_form", face=face_id, close="1")}</div></form>"""

async def p_providers(c) -> str:
    def row(o):
        p, caps = o["p"], sorted({x for a in o["assets"] for x in a.get("capabilities", [])})
        status = """<span class="cv-bad">not reachable</span>""" if o["error"] else f"""<span class="cv-ok">answers</span> <span class="cv-dim">{len(o["assets"])} assets | {_esc(", ".join(caps))}</span>"""
        return f"""<div class="list-row"><div class="row"><b>{_esc(p.get("name") or p["id"])}</b><span class="cv-dim mono">{_esc(p["url"])}</span>{f'<span class="chip">speaks {_esc(p["speaks"])}</span>' if p.get("speaks") else ""}<span class="grow">{status}</span>{_btn("What it offers", "provider_check", id=p["id"])}{_btn("Change", "provider_form", face=c.face["id"], id=p["id"])}{_btn("Remove", "provider_del", "ui-btn cv-danger", face=c.face["id"], id=p["id"], confirm="Remove this provider? It is kept as an earlier version.")}</div>{_note(o["error"], True) if o["error"] else ""}<div id="cv-prov-{_esc(p["id"])}"></div></div>"""
    rows = "".join(row(o) for o in await _offers())
    return f"""{_dim("A provider is a machine that does work (a node). Corvid keeps only where it is and the key to it; what it can do, it answers itself.")}{rows or _dim("none yet")}<div class="row"><span class="grow"></span>{_btn("Add a provider", "provider_form", face=c.face["id"])}</div><div id="cv-prov-form"></div>"""

async def _h_provider_form(request, payload, imr): return imr.oob("" if payload.get("close") else _provider_form(payload["face"], AV.lib.get("provider", payload["id"]) if payload.get("id") else None), "cv-prov-form")

async def _h_provider_check(request, payload, imr):
    p = AV.lib.get("provider", payload["id"])
    try: d, assets = await PROV.ask(p, "describe", timeout=6.0), await PROV.assets(p, timeout=6.0)
    except PROV.ProviderError as e: return imr.oob(_note(str(e), True), f"""cv-prov-{payload["id"]}""")
    rows = "".join(f"""<div class="row cv-dim"><span class="cv-key">{_esc(cap)}</span><span class="mono">{_esc(", ".join(a["name"] for a in assets if cap in a.get("capabilities", [])))}</span></div>""" for cap in sorted({x for a in assets for x in a.get("capabilities", [])}))
    said = " | ".join(k + ": " + _shown(v)[:60] for k, v in d.items() if isinstance(v, (str, int, float)))
    waiting = ""
    if not p.get("speaks"):   # what its active programs can do but have nothing to do it with yet: a capability shows above only once something serves it
        try: mods, kinds = (await PROV.machine(p, "GET", "/modules", timeout=6.0))["modules"], (await PROV.manage(p, "GET"))["kinds"]
        except PROV.ProviderError as e: return imr.oob(f"""<div class="cv-form">{_dim(_esc(said))}{rows or _dim("offers nothing yet")}{_note(older(e, "list its programs and what can be made there"), True)}</div>""", f"""cv-prov-{payload["id"]}""")
        idle = sorted({c for m in mods if m["state"] == "active" for c in m.get("provides", [])} - {x for a in assets for x in a.get("capabilities", [])})
        where = lambda kind: ", ".join(f"""{f.get("name") or f["id"]}, {v.get("name") or v["id"]}""" for f in _faces() for v in (f.get("views") or [f]) for sp in v.get("main", []) if sp["panel"] == "assets" and sp.get("kind") == kind)   # the faces whose manifests manage that kind
        make = "; ".join(k.get("label", n) + (" - made in " + where(n) if where(n) else "") for n, k in kinds.items())
        waiting = _dim(_esc(f"Active, with nothing to serve yet: {', '.join(idle)}." + (f" Things that can be made there: {make}." if make else ""))) if idle else ""
    return imr.oob(f"""<div class="cv-form">{_dim(_esc(said))}{rows or _dim("offers nothing yet")}{waiting}</div>""", f"""cv-prov-{payload["id"]}""")

async def _h_provider_save(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin changes providers.", True), "cv-msg")
    old = AV.lib.get("provider", payload["id"]) if payload.get("id") else {}
    if not (payload.get("name", "").strip() and payload.get("url", "").strip()): return imr.oob(_note("A provider needs a name and an address.", True), "cv-msg")
    AV.lib.save("provider", {"id": old.get("id") or _slug(payload["name"]), "name": payload["name"].strip(), "url": PROV.address(payload["url"]), "key": payload.get("key") or old.get("key", ""), **({"speaks": payload["speaks"]} if payload.get("speaks") else {})}, by=_user(request))
    _OFFERS["t"] = 0
    return await _refresh(request, imr, payload["face"], _note(f"""Saved {payload["name"]}."""))

async def _h_provider_del(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin changes providers.", True), "cv-msg")
    AV.lib.remove("provider", payload["id"])
    _OFFERS["t"] = 0
    return await _refresh(request, imr, payload["face"], _note("Removed."))

def _cand_value(choices: list, cand: dict) -> str:
    """The option that is this candidate: its provider and asset, or the asset alone when it names no provider."""
    return next((v for v, _ in choices if v and (v == cand.get("provider", "") + "|" + cand.get("asset", "") or (not cand.get("provider") and v.split("|", 1)[1] == cand.get("asset")))), "|" + cand["asset"] if cand.get("asset") else "")

_OPS = {"number": [(">", "is more than"), ("<", "is less than"), (">=", "is at least"), ("<=", "is at most")], "yes/no": [("yes", "yes"), ("no", "no")], "": [("==", "is"), ("!=", "is not")]}   # how a case is put together from a fact, by the fact's kind

def _option(v, label, on) -> str: return f"""<option value="{_esc(v)}" {"selected" if v == on else ""}>{_esc(label)}</option>"""
def _options(pairs, on) -> str: return "".join(_option(v, l, on) for v, l in pairs)
def _fact(x) -> dict: return {"is": x, "label": "", "kind": ""} if isinstance(x, str) else {"label": "", "kind": "", **x}
def _case_parts(when: str) -> tuple:
    """(fact, op, value) when the condition is one the case chooser makes, else None: it is then shown as written."""
    if not when: return "", "", ""
    if m := re.fullmatch(r"\s*(not\s+)?(\w+)\s*", when): return m[2], "no" if m[1] else "yes", ""
    if m := re.fullmatch(r"""\s*(\w+)\s*(>=|<=|==|!=|>|<)\s*([\w.'"-]+)\s*""", when): return m[1], m[2], m[3]
    return None
def _case_made(fact: str, op: str, value: str) -> str: return "" if not fact else fact if op == "yes" else f"not {fact}" if op == "no" else f"{fact} {op} {value.strip()}" if value.strip() else ""

def _cand_row(role: str, i: int, cand: dict, choices: list, facts: dict) -> str:
    """One candidate: what fills the role, and in which case - chosen from the role's facts (always / a fact compared with a value), or written out as a condition when the chooser cannot say it."""
    cur, nm = _cand_value(choices, cand), f"{_esc(role)}_{i}"
    opts = "".join(f"""<option value="{_esc(v)}" {"selected" if v == cur else ""}>{_esc(label)}</option>""" for v, label in ([*choices, (cur, cand["asset"] + "  -  not offered now")] if cur and cur not in [v for v, _ in choices] else choices))
    parts, fs = _case_parts(cand.get("when", "")), {k: _fact(x) for k, x in facts.items()}
    parts = None if parts and parts[0] and parts[0] not in fs else parts   # a condition over a fact the role does not list (a caller's case) is shown as written
    f0, op0, v0 = parts or ("", "", "")
    sel = lambda name, pairs, on: f"""<select name="{name}_{nm}" class="module-select">{_options(pairs, on)}</select>"""
    ops = [x for k in {fs[f0]["kind"] if f0 in fs else ""} | {""} for x in _OPS.get(k, [])] if f0 else _OPS["number"] + _OPS["yes/no"] + _OPS[""]
    chooser = f"""<span class="cv-dim">used</span>{sel("cf", [("", "always")] + [(k, f["label"] or k) for k, f in fs.items()], f0)}{sel("co", ops, op0)}<input name="cv_{nm}" class="module-select" style="width:6rem" value="{_esc(v0)}" placeholder="value">""" if fs else """<span class="cv-dim">used always, unless a condition is written out:</span>"""   # a role without facts has nothing to choose a case from
    written = f"""<input name="w_{nm}" class="module-select mono grow" value="{_esc(cand.get("when", "") if parts is None else "")}" placeholder="or a condition written out (optional)" title="Any condition over the facts, as a Python expression, e.g. chars > 20000 and not images. When filled it is used instead of the choice before it.">"""
    return f"""<div class="row" style="flex-wrap:wrap"><span class="cv-dim">{i + 1}.</span><select name="r_{nm}" class="module-select mono">{opts}</select>{chooser}{written}<input name="n_{nm}" class="module-select" value="{_esc(cand.get("note", ""))}" placeholder="note"></div>"""

async def p_bindings(c) -> str:
    roles, offers = _all_roles(), await _offers()
    if not roles: return _no_pipelines()
    def one(r, need):
        choices, cands = _choices(offers, need, "(none)"), _cands(r, [c.spec["profile"]])
        facts = ", ".join(f"""{k} ({_fact(x)["label"]})""" if _fact(x)["label"] else k for k, x in (need.get("facts") or {}).items()) or "none"
        return f"""<div class="cv-role"><b>{_esc(r)}</b> <span class="cv-dim">{_esc(need.get("about", ""))} | needs: {_esc(", ".join(need.get("needs") or []))} | facts for its cases: {_esc(facts)}</span>{"".join(_cand_row(r, i, cand, choices, need.get("facts") or {}) for i, cand in enumerate([*cands, {}]))}</div>"""
    about = _dim(f"""A role is a need a pipeline names instead of a model - "main" is whoever answers in a conversation. Each role has candidates in order of preference (profile {_esc(c.spec["profile"])}): the first one whose case holds and which fits where it runs is used. "Used" says in which case a line is chosen: always, or when one of the role's facts (listed beside the role) compares with a value - for example a large model when the length of the conversation is more than 20000 characters, another when images come with it. Put the "always" line last: lines are tried from the top. A pin, in a conversation or a run, stands above this list. To drop a line set it to (none); an empty line for one more is always at the end.""")
    none = "" if any(o["assets"] for o in offers) else _note("No provider answers yet, so there is nothing to choose from. Add one above, or see why it does not answer.", True)
    return f"""{about}{_unreached(offers)}{none}<form id="cv-bind-f" onsubmit="return false">{"".join(one(r, need) for r, need in roles.items())}<div class="row"><span class="grow"></span>{_btn("Save", "bindings_save", face=c.face["id"], profile=c.spec["profile"], include="#cv-bind-f")}</div></form>"""

async def _h_bindings_save(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin changes this profile.", True), "cv-msg")
    old, new = _profile(payload["profile"]), {}
    for r in _all_roles():
        before, i, new[r] = {x.get("asset"): x for x in _cands(r, [payload["profile"]])}, 0, []
        while f"r_{r}_{i}" in payload:
            prov, _, asset = payload[f"r_{r}_{i}"].partition("|")
            if asset: new[r].append({**{k: v for k, v in before.get(asset, {}).items() if k not in ("provider", "when", "note")}, **({"provider": prov} if prov else {}), "asset": asset, **({"when": w} if (w := payload.get(f"w_{r}_{i}", "").strip() or _case_made(payload.get(f"cf_{r}_{i}", ""), payload.get(f"co_{r}_{i}", ""), payload.get(f"cv_{r}_{i}", ""))) else {}), **({"note": payload[f"n_{r}_{i}"].strip()} if payload.get(f"n_{r}_{i}", "").strip() else {})})   # what the line does not show (request defaults, streams) stays with its asset
            i += 1
    AV.lib.save("bindings", {**{k: v for k, v in old.items() if k not in ("modified", "by")}, "roles": {r: cs for r, cs in new.items() if cs}}, by=_user(request))
    return await _refresh(request, imr, payload["face"], _note("Saved. Work started from now on uses it; the version before is kept."))

_WHO = [("nobody", "nobody"), ("admins", "portal admins only"), ("everyone", "everyone who can open Corvid")]
_LIMITS = {"python": ("Who may run Python code of their own choosing", "Code given when the work starts, or read from a file that can change. It runs as the portal itself: it can read, change and delete anything the portal can, and reach the network."),
           "python_fixed": ("Who may run pipelines with Python code written into them", "The code is part of the pipeline and shown before it starts; only those who may change pipelines can change it (an approved tool used from Athena, for example). It still runs as the portal itself.")}   # each is the owner's decision alone; Aviary only asks what is set here

async def p_limits(c) -> str:
    """The owner's decisions on what runs may do beyond the default (library object policy "aviary")."""
    pol = AV.policy()
    fields = [BI.SettingField(k, label, "select", options=_WHO + ([(json.dumps(pol[k]), "these people: " + ", ".join(pol[k]))] if isinstance(pol.get(k), list) else []), hint=hint) for k, (label, hint) in _LIMITS.items()]
    return f"""{_dim("Nothing outside this portal sets these. A list of names instead of one of the choices can be written in the policy object itself (Library, policy).")}<form id="cv-lim-f" onsubmit="return false">{_group(fields).render({k: json.dumps(pol[k]) if isinstance(pol.get(k), list) else pol.get(k, "nobody") for k in _LIMITS})}<div class="row"><span class="grow"></span>{_btn("Save", "limits_save", face=c.face["id"], include="#cv-lim-f")}</div></form>"""

async def _h_limits_save(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin sets the limits.", True), "cv-msg")
    pol = AV.policy()
    AV.lib.save("policy", {**{k: v for k, v in pol.items() if k not in ("modified", "by", "id")}, "id": "aviary", **{k: json.loads(payload[k]) if payload[k].startswith("[") else payload[k] for k in _LIMITS if payload.get(k)}}, by=_user(request))
    return await _refresh(request, imr, payload["face"], _note("Saved. It holds for runs started from now on."))

async def p_guide(c) -> str:
    """What is still missing before anything can run, in the order to do it."""
    offers, roles, prof = await _offers(), _all_roles(), _profile(c.spec["profile"])
    up, open_roles = [o for o in offers if not o["error"]], [r for r in roles if not _cands(r, [prof["id"]])]
    steps = [(bool(roles), "Aviary has its pipelines", "" if roles else "none found - see the note under 2."),
             (bool(up), "A provider answers", f"{len(up)} of {len(offers)} answer" if offers else "add one under 1."),
             (bool(roles) and not open_roles, "Every role is filled", "still open: " + ", ".join(open_roles) if open_roles else ""),
             (False, "Try it", "open the Tessa tab and say something; \"the run behind this\" on an answer shows what was done")]
    rows = "".join(f"""<div class="row"><span class="{"cv-ok" if ok else "cv-dim"}">{"&#x2713;" if ok else "&#x25CB;"}</span><span class="grow">{_esc(label)}{_dim(_esc(hint))}</span></div>""" for ok, label, hint in steps)
    return rows

async def p_library(c) -> str:
    def info(kind, o): return " | ".join(x for x in (o["id"], f"""{len(AV.lib.versions(kind, o["id"]))} earlier versions""" if AV.lib.versions(kind, o["id"]) else "", str(o.get("objective") or o.get("about") or "")[:120]) if x)
    def rows(kind): return "".join(f"""<div class="list-row row"><b>{_esc(o.get("name") or o["id"])}</b><span class="chip">{AV.lib.origin(kind, o["id"])}</span><span class="cv-dim grow">{_esc(info(kind, o))}</span>{_btn("Open", "lib_open", face=c.face["id"], kind=kind, id=o["id"])}</div>""" for o in AV.lib.list(kind))
    kinds = "".join(f"""<details><summary class="cv-dim"><b>{_esc(k)}</b> ({len(AV.lib.list(k))})</summary>{rows(k) or _dim("none")}<div class="row"><span class="grow"></span>{_btn("New", "lib_open", face=c.face["id"], kind=k, id="")}</div></details>""" for k in c.spec["kinds"])
    return f"""{_dim("Everything Corvid and Aviary keep, as the JSON it is. Shipped objects come with the software and are never changed; saving one makes it yours, and removing yours brings the shipped one back. Every save keeps the version before it.")}{kinds}<div id="cv-lib-edit"></div>"""

async def _h_lib_open(request, payload, imr):
    kind, oid = payload["kind"], payload["id"]
    if payload.get("close"): return imr.oob("", "cv-lib-edit")
    obj = {k: v for k, v in AV.lib.get(kind, oid).items() if k not in ("modified", "by")} if oid else {"id": "", "name": ""}
    back = _btn("Back to shipped", "lib_remove", face=payload["face"], kind=kind, id=oid, confirm="Remove your version? It is kept as an earlier version.") if oid and AV.lib.origin(kind, oid) == "mine" else ""
    return imr.oob(f"""<form class="cv-form" id="cv-lib-f" onsubmit="return false"><div class="row"><b>{_esc(kind)}</b><span class="mono grow">{_esc(oid or "new")}</span>{_btn("Save as mine", "lib_save", face=payload["face"], kind=kind, include="#cv-lib-f")}{back}{_btn("Close", "lib_open", face=payload["face"], kind=kind, id=oid, close="1")}</div><textarea name="json" class="module-select mono cv-json" spellcheck="false">{_esc(json.dumps(obj, indent=1, ensure_ascii=False))}</textarea></form>""", "cv-lib-edit")

async def _h_lib_save(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin changes the library.", True), "cv-msg")
    try: obj = json.loads(payload["json"])
    except ValueError as e: return imr.oob(_note(f"Not saved, the text is not JSON: {e}", True), "cv-msg")
    if not _slug(str(obj.get("id", ""))): return imr.oob(_note("Not saved: it needs an id.", True), "cv-msg")
    AV.lib.save(payload["kind"], {**obj, "id": _slug(obj["id"])}, by=_user(request))
    _OFFERS["t"] = 0
    return await _refresh(request, imr, payload["face"], _note(f"""Saved {payload["kind"]} {obj["id"]}."""))

async def _h_lib_remove(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin changes the library.", True), "cv-msg")
    AV.lib.remove(payload["kind"], payload["id"])
    return await _refresh(request, imr, payload["face"], _note("Removed yours."))

# --- Panel: runs (start a pipeline, follow and steer what runs) ---

_FIELD = {"boolean": "checkbox", "integer": "number", "number": "number", "list": "json", "object": "json", "code": "textarea", "long": "textarea", "items": "items"}
def _levels(show: dict, keys) -> dict:
    """How much a face shows of each input: "shown", "advanced" (under More) or "fixed" (not shown: the face's value holds). show: {input: level, "*": the level of every input it does not name}."""
    return {k: show.get(k, show.get("*", "shown")) for k in keys}

def _exposed(fields: list, levels: dict, values: dict, prefix: str, form_id: str, fm=None) -> str:
    """Settings fields at their levels, drawn by the portal's settings group: the shown ones, the advanced ones in its Advanced section, a fixed one not at all. Also tells the form which fields it holds, so an unticked box is told from one that was not there. fm: the file manager an items field picks from."""
    values = {k: v for k, v in values.items() if v is not None}   # an input with no value yet shows its field's own empty state
    level = lambda f: levels.get(f.name, levels.get(f.name.split(".")[0], "shown"))   # a field that is one part of a parameter ("<parameter>.<option>") has its parameter's level
    held = [f for f in fields if level(f) != "fixed"]
    for f in held: f.advanced = level(f) == "advanced"
    return f"""{_group(held).render(values, fm=fm, name_prefix=prefix) if held else ""}<input type="hidden" name="{prefix}_held" value="{_esc(",".join(f.name for f in held))}">"""

def _held(payload: dict, prefix: str) -> set: return set(filter(None, payload.get(prefix + "_held", "").split(",")))

def _may(request) -> list: return [what for what in _LIMITS if AV.allows(what, _user(request), _admin(request))]   # what the owner's policy allows this person's runs beyond the default
def _free_code(plan: dict) -> list: return [st for st in _code_steps(plan) if not (st.get("config") or {}).get("script")]   # code steps whose code is not written into the pipeline
def _code_steps(plan: dict) -> list:
    """Every step of a plan that runs code, also inside groups and inside plans written into a step."""
    out = []
    for st in plan.get("steps", []): out += ([st] if st.get("type") == "python" else []) + _code_steps(st) + _code_steps((st.get("config") or {}).get("plan") or {})
    return out
def _param_fields(pl: dict, assets: dict = None) -> list:
    """A pipeline's parameters as form fields. "pick": <library kind> makes one a choice among that kind's objects (a space, a prompt, ...). "type": "options" with "of": <role> stands for the options the asset filling that role lists for its own program: one field each (_option_fields). assets: {role: that asset, as its provider lists it} (_role_assets)."""
    picks = lambda p: [(o["id"], o.get("name") or o["id"]) for o in AV.lib.list(p["pick"])]
    one = lambda k, p: [BI.SettingField(k, p.get("label") or k, "select" if p.get("pick") else _FIELD.get(p.get("type"), "text"), default=p.get("default"), options=picks(p) if p.get("pick") else None, hint=p.get("hint", ""), step=1 if p.get("type") == "integer" else None)]
    return [f for k, p in (pl.get("params") or {}).items() for f in (_option_fields(k, (assets or {}).get(p.get("of")) or {}) if p.get("type") == "options" else one(k, p))]

_OWN = "(its own default)"
def _option_fields(key: str, asset: dict) -> list:
    """One form field per option an asset lists for its own program ("options": {name: {"type", "label", "hint", "default", "choices"}}), named "<parameter>.<option>". Every one can be left empty: it is then not sent, and the program's own default holds."""
    def one(n, o):
        kind, opts = ("select", [("", _OWN), *((str(c), str(c)) for c in o["choices"])]) if o.get("choices") else ("select", [("", _OWN), ("true", "yes"), ("false", "no")]) if o.get("type") == "boolean" else (_FIELD.get(o.get("type"), "text"), None)
        return BI.SettingField(f"{key}.{n}", o.get("label") or n, kind, options=opts, hint=" ".join(x for x in (o.get("hint", ""), f"""Its own default: {_shown(o["default"])}.""" if o.get("default") is not None else "", f"""An option of {asset["name"]}.""") if x), step=1 if o.get("type") == "integer" else None)
    return [one(n, o) for n, o in (asset.get("options") or {}).items()]

def _role_assets(pl: dict, offers: list, profiles: list, pins: dict = None) -> dict:
    """{role: the asset that fills it as things stand (the pin, else the profiles' first candidate), as its provider lists it}: what a form can show of an asset before anything runs. A role nothing fills yet is left out."""
    out = {}
    for r in pl.get("roles") or {}:
        c = (pins or {}).get(r) or next(iter(_cands(r, profiles)), None)
        if c and (a := next((a for o in offers for a in o["assets"] if a["name"] == c.get("asset") and c.get("provider") in (None, "", o["p"]["id"])), None)): out[r] = a
    return out

def _spread(values: dict, params: dict) -> dict:
    """Values as the form's fields take them: an options parameter's object spread over its "<parameter>.<option>" fields."""
    return {**values, **{f"{k}.{n}": json.dumps(v) if isinstance(v, bool) else v for k, p in params.items() if p.get("type") == "options" for n, v in (values.get(k) or {}).items()}}

def _gathered(vals: dict, params: dict, assets: dict) -> dict:
    """The form's values with each options parameter gathered back into one object: an option left empty is left out, a yes/no option becomes true or false. A parameter none of whose fields were in the form is left out, so the value that holds without the form stays."""
    out = {k: v for k, v in vals.items() if "." not in k or params.get(k.split(".")[0], {}).get("type") != "options"}
    for k, p in params.items():
        kinds = {n: o.get("type") for n, o in ((assets.get(p.get("of")) or {}).get("options") or {}).items()} if p.get("type") == "options" else {}
        if any(f"{k}.{n}" in vals for n in kinds): out[k] = {n: (vals[f"{k}.{n}"] == "true") if kinds[n] == "boolean" else vals[f"{k}.{n}"] for n in kinds if vals.get(f"{k}.{n}") not in ("", None)}
    return out

def _run(request, rid: str):
    """The run, for its owner or an admin."""
    r = AV.director.runs[rid]
    if not (_admin(request) or r.meta.get("owner") == _user(request)): raise PermissionError(f"run {rid} belongs to someone else")
    return r

def _about(r) -> str:
    """What a run was asked to do, in a few words: the inputs its pipeline names under "about" (else its first parameters), as given."""
    keys = r.plan.get("about") or [k for k, p in (r.plan.get("params") or {}).items() if p.get("type") not in ("code", "boolean", "integer", "number") and not p.get("pick")][:2]
    short = lambda v: (", ".join(map(str, v[:3])) + (f" and {len(v) - 3} more" if len(v) > 3 else "")) if isinstance(v, list) else _shown(v)
    return " | ".join(short(r.data[k])[:90] for k in keys if r.data.get(k) not in (None, "", []))

def _run_row(face_id: str, r) -> str:
    v, st = r.view(), r.meta["state"]
    acts = _btn("Open", "run_view", id=r.id) + (_btn("Stop", "run_stop", face=face_id, id=r.id, title="No further steps start; those working finish") + _btn("Stop now", "run_stop", "ui-btn cv-danger", face=face_id, id=r.id, now="1", title="Steps working are cut off too; what they had not kept is done again if it goes on") if st in LIVE else (_btn("Go on", "run_go", face=face_id, id=r.id) if st != "done" else "") + _btn("Again", "run_again", face=face_id, id=r.id, title="A new run with the same inputs: syncs the same files again, asks the same again") + _btn("&#x2715;", "run_remove", "ui-btn cv-small", face=face_id, id=r.id, confirm="Remove this run and its records?"))
    info = " | ".join(x for x in (f"""{len(r.plan["steps"])} steps""" if st == "done" else f"""{len(v["done"])} of {len(r.plan["steps"])} steps""", ", ".join(v["busy"]), _esc(r.meta.get("error", ""))[:200], _when(r.meta["created"]), _esc(r.meta.get("owner", ""))) if x)
    return f"""<div class="list-row"><div class="row"><b>{_esc(r.plan.get("name") or r.id)}</b><span class="chip {_STATE.get(st, "")}">{_esc(st)}</span><span class="grow">{_esc(_about(r))}</span>{acts}</div>{_dim(info)}</div>"""

def _run_list(request, face: dict, key: str) -> str:
    """The runs this person may see here (their own; an admin: everyone's), of the groups the panel shows, newest first. Polls itself while one is under way."""
    spec = _spec(face, key)
    runs = sorted((r for r in AV.director.runs.values() if not r.meta.get("parent") and (_admin(request) or r.meta.get("owner") == _user(request)) and (not spec.get("groups") or r.plan.get("group") in spec["groups"])), key=lambda r: r.meta["created"], reverse=True)[:30]   # a run made by another run's step is shown inside that run
    poll = f"""hx-get="{_P}/runs?face={_esc(face["id"])}&amp;key={key}" hx-trigger="every 2s" hx-swap="outerHTML" """ if any(r.meta["state"] in LIVE for r in runs) else ""
    ended = [r.id for r in runs if r.meta["state"] not in LIVE]
    clear = f"""<div class="row"><span class="grow"></span>{_btn(f"Remove the {len(ended)} that ended", "run_remove", "ui-btn cv-small", face=face["id"], ids=",".join(ended), confirm="Remove every run here that is not under way, with its records?")}</div>""" if len(ended) > 1 else ""
    return f"""<div id="cv-runs" {poll}>{clear}{"".join(_run_row(face["id"], r) for r in runs) or _dim("nothing has run here yet")}</div>"""

async def p_runs(c) -> str:
    plans = "".join(f"""<div class="list-row row"><b>{_esc(pl.get("name") or pl["id"])}</b><span class="cv-dim grow">{_esc(pl.get("objective", ""))[:170]}</span>{_btn("Set up", "run_form", face=c.face["id"], id=pl["id"], key=c.key)}</div>""" for pl in AV.lib.list("pipeline") if not c.spec.get("groups") or pl.get("group") in c.spec["groups"])
    return f"""{_dim("A pipeline says what is to be done; Aviary decides how, with what is free. A run goes on when this page is closed.")}{plans or _no_pipelines()}<div id="cv-run-form"></div>{_run_list(c.request, c.face, c.key)}"""

def _run_spec(payload: dict) -> dict: return _spec(AV.lib.get("face", payload["face"]), payload["key"]) if payload.get("key") else {}

def _setups(pid: str) -> list: return [s for s in AV.lib.list("setup") if s.get("pipeline") == pid]

def _setup_row(face_id: str, pl: dict, key: str, cur: str = "") -> str:
    """The saved set-ups of a pipeline (library kind "setup": {"id", "name", "pipeline", "inputs", "pins", "owner"}): a named set of its inputs and role choices, loaded into the run form or saved from it. The same for every pipeline: a selection of files to sync again, a measurement's settings, a question with its options."""
    kw, have = {"face": face_id, "id": pl["id"], "key": key, "include": "#cv-run-f"}, _setups(pl["id"])
    opts = _options([("", "(saved set-ups)" if have else "(no saved set-ups yet)")] + [(s["id"], " - ".join(x for x in (s.get("name") or s["id"], s.get("owner", "")) if x)) for s in have], cur)
    return f"""<div class="row" style="flex-wrap:wrap"><select name="setup" class="module-select">{opts}</select>{_btn("Load", "run_setup", do="load", **kw)}{_btn("Remove", "run_setup", "ui-btn cv-danger", do="remove", confirm="Remove the chosen set-up? It is kept as an earlier version in the library.", **kw)}<span class="grow"></span><input name="setup_name" class="module-select" style="width:11rem" placeholder="name (optional)" title="Left empty: the chosen set-up is saved over (its earlier version is kept), or a new one is named after the pipeline and the time.">{_btn("Save this set-up", "run_setup", title="Keeps these inputs and role choices under a name in the portal's library, where everyone who can open this sees them", do="save", **kw)}</div>"""

async def _run_form_html(request, face_id: str, pid: str, key: str, picked: dict = None, pins: dict = None, setup: str = "") -> str:
    """The form that sets up one pipeline's run. picked: values to show instead of the defaults (the files just uploaded, ticked; a saved set-up's inputs). pins: who fills which role, shown chosen (a saved set-up's). setup: the saved set-up shown as chosen."""
    pl, offers, spec = AV.lib.get("pipeline", pid), await _offers(), _run_spec({"face": face_id, "key": key})
    show = {**spec.get("show", {}), **spec.get("show_for", {}).get(pl["id"], {})}   # the panel's levels for every pipeline it lists, then those it gives for this one
    params, assets = pl.get("params") or {}, _role_assets(pl, offers, AV.lib.get("face", face_id).get("profiles", []), pins)
    values = {**{k: spec.get("inputs", {}).get(k, p.get("default")) for k, p in params.items()}, **(picked or {})}
    items = next((k for k, p in params.items() if p.get("type") == "items"), None)
    fm = AV.space(values[params[items]["space_from"]])[0] if items else None
    role_level = show.get("roles", show.get("*", "shown"))
    roles = "" if role_level == "fixed" else _exposed(_role_fields(pl.get("roles") or {}, offers, "(as the profile says)"), {r: role_level for r in pl.get("roles") or {}}, _role_values(pins or {}), "r_", "cv-run-f")
    code, sure = _code_steps(pl), ""
    if code and not {"python" if _free_code(pl) else "python_fixed"} <= set(_may(request)): sure = _note("This pipeline runs " + ("Python code of your own choosing" if _free_code(pl) else "the Python code written into it") + ", and you are not among those who may on this portal. The owner decides who may: Settings, Limits.", True)
    elif code and not _free_code(pl): sure = _dim("Runs the Python code written into this pipeline: " + ", ".join(st["id"] for st in code) + ".") + "".join(f"""<details><summary class="cv-dim">step {_esc(st["id"])}: the code</summary><div class="quote-block mono cv-log">{_esc(st["config"]["script"])}</div></details>""" for st in code)
    elif code:
        shown = "".join(f"""<details><summary class="cv-dim">step {_esc(st["id"])}: the code</summary><div class="quote-block mono cv-log">{_esc((st.get("config") or {}).get("script") or "given when it runs (a parameter or a file)")}</div></details>""" for st in code)
        sure = f"""<div class="cv-err">This pipeline runs Python code as the portal itself: it can read, change and delete anything the portal can, and reach the network. Nothing limits it once started.{shown}<label><input type="checkbox" name="sure" value="1"> I have looked at what it runs and want it to run</label></div>"""
    upload = f"""<form class="cv-form" hx-post="{_P}/upload" hx-encoding="multipart/form-data" hx-target="#cv-run-form" hx-swap="innerHTML"><b>Bring files into {_esc(AV.lib.get("space", values[params[items]["space_from"]]).get("name") or values[params[items]["space_from"]])}</b>{_dim("From this computer, into a folder of the space; they are then ticked above.")}<input type="hidden" name="face" value="{_esc(face_id)}"><input type="hidden" name="pid" value="{_esc(pid)}"><input type="hidden" name="key" value="{_esc(key)}"><input type="hidden" name="space" value="{_esc(values[params[items]["space_from"]])}"><input type="hidden" name="field" value="{_esc(items)}">{_dim("Into the folder ticked here (the space itself when none is):")}{fm.folder_picker_html()}<div class="row"><input name="new_folder" class="module-select grow" placeholder="a new folder inside it (optional)"></div><div class="row"><input type="file" name="files" multiple class="module-select grow"><button type="submit" class="ui-btn">Upload</button></div></form>""" if items else ""
    return f"""<form class="cv-form" id="cv-run-f" onsubmit="return false"><div class="row"><b class="grow">{_esc(pl.get("name") or pl["id"])}</b>{_btn("Start", "run_start", face=face_id, id=pl["id"], key=key, include="#cv-run-f")}{_btn("Close", "run_form", face=face_id, close="1")}</div>{_dim(_esc(pl.get("objective", "")))}{_setup_row(face_id, pl, key, setup)}{_exposed(_param_fields(pl, assets), _levels(show, params), _spread(values, params), "p_", "cv-run-f", fm)}{_unreached(offers) if pl.get("roles") else ""}{roles}{sure}</form>{upload}"""

async def _h_run_form(request, payload, imr):
    if payload.get("close"): return imr.oob("", "cv-run-form")
    return imr.oob(await _run_form_html(request, payload["face"], payload["id"], payload.get("key", "")), "cv-run-form")

async def _run_given(request, payload: dict, pl: dict, face: dict) -> tuple:
    """(inputs, pins) as a submitted run form holds them: what the form did not hold is the panel's own value, else the pipeline's default."""
    spec, held, params, pins = _run_spec(payload), _held(payload, "p_"), pl.get("params") or {}, _picked(payload, pl.get("roles") or {}, "r_")
    assets = _role_assets(pl, await _offers(), face.get("profiles", []), pins)
    form = _gathered({k: v for k, v in _group(_param_fields(pl, assets)).parse(payload, "p_").items() if k in held}, params, assets)
    return {**{k: v for k, v in spec.get("inputs", {}).items() if k in params}, **{k: v for k, v in form.items() if v not in ("", None, {}, [])}}, pins

async def _h_run_setup(request, payload, imr):
    """A saved set-up loaded into the run form, the form saved as one, or one removed. Saving over or removing someone else's is an admin's to do; the library keeps the version before every save and removal."""
    face, pl, do, user, chosen = AV.lib.get("face", payload["face"]), AV.lib.get("pipeline", payload["id"]), payload["do"], _user(request), payload.get("setup", "")
    again = lambda picked=None, pins=None, cur="": _run_form_html(request, face["id"], pl["id"], payload.get("key", ""), picked, pins, cur)
    sid = chosen if do != "save" else _slug(payload.get("setup_name", "")) or chosen or _slug(f"""{pl["id"]}-{time.strftime("%Y-%m-%d-%H%M")}""")
    old = AV.lib.get("setup", sid) if sid and AV.lib.has("setup", sid) else None
    if do != "save" and not old: return imr.oob(_note("Choose a saved set-up first.", True), "cv-msg")
    if do == "load": return imr.oob(await again(old.get("inputs"), old.get("pins"), sid), "cv-run-form")
    if old and old.get("owner") != user and not _admin(request): return imr.oob(_note(f"""{old.get("name") or sid} was saved by {old.get("owner") or "someone else"}: save yours under another name.""", True), "cv-msg")
    if do == "remove":
        AV.lib.remove("setup", sid)
        return imr.oob(await again(), "cv-run-form").oob(_note(f"""Removed the set-up {old.get("name") or sid}; the library keeps it as an earlier version."""), "cv-msg")
    try: given, pins = await _run_given(request, payload, pl, face)
    except BI.SettingsError as e: return imr.oob(_note(f"Not saved: {e}", True), "cv-msg")
    AV.lib.save("setup", {"id": sid, "name": payload.get("setup_name", "").strip() or (old or {}).get("name") or sid, "pipeline": pl["id"], "inputs": given, "pins": pins, "owner": (old or {}).get("owner") or user}, by=user)
    return imr.oob(await again(given, pins, sid), "cv-run-form").oob(_note(f"Saved the set-up {sid}. Load brings it back into this form; Start runs what the form shows."), "cv-msg")

async def _h_run_start(request, payload, imr):
    face, pl = AV.lib.get("face", payload["face"]), AV.lib.get("pipeline", payload["id"])
    if _code_steps(pl) and ("python" if _free_code(pl) else "python_fixed") not in _may(request): return imr.oob(_note("Not started: it runs Python code, and you are not among those who may start that here (Settings, Limits).", True), "cv-msg")
    if _free_code(pl) and not payload.get("sure"): return imr.oob(_note("Not started: it runs Python code, and the box saying you have looked at it is not ticked.", True), "cv-msg")
    try:
        given, pins = await _run_given(request, payload, pl, face)
        rid = await AV.start(pl, given, owner=_user(request), profiles=face.get("profiles", []), pins=pins, may=_may(request))
    except ValueError as e: return imr.oob(_note(f"Not started: {e}", True), "cv-msg")
    return await _refresh(request, imr, face["id"], _note(f"Started as {rid}."))

async def _h_run_again(request, payload, imr):
    """A new run of the same pipeline (as the library holds it now) with the same inputs, profiles and pins: a sync done again, a question asked again."""
    old = _run(request, payload["id"])
    pl = AV.lib.get("pipeline", old.plan["id"]) if old.plan.get("id") and AV.lib.has("pipeline", old.plan["id"]) else old.plan
    if _free_code(pl) and "python" not in _may(request): return imr.oob(_note("Not started: it runs Python code of its starter's choosing, and you are not among those who may (Settings, Limits).", True), "cv-msg")
    try: rid = await AV.start(pl, {k: old.data[k] for k in (pl.get("params") or {}) if k in old.data}, owner=_user(request), profiles=old.meta.get("profiles", []), pins=old.meta.get("pins", {}), may=_may(request), case=old.meta.get("case"))
    except ValueError as e: return imr.oob(_note(f"Not started: {e}", True), "cv-msg")
    return await _refresh(request, imr, payload["face"], _note(f"Started again as {rid}."))

async def _h_run_go(request, payload, imr):
    await AV.go(_run(request, payload["id"]).id)
    return await _refresh(request, imr, payload["face"])

async def _h_run_stop(request, payload, imr):
    AV.director.stop(_run(request, payload["id"]).id, now=bool(payload.get("now")))
    return await _refresh(request, imr, payload["face"], _note("Stopping now: what was running is cut off, what was kept stays, and Go on picks it up from there." if payload.get("now") else "Stopping: nothing further starts; what is working finishes and is kept."))

async def _h_run_remove(request, payload, imr):
    for rid in (payload.get("ids") or payload["id"]).split(","):
        try: AV.director.remove(_run(request, rid).id)
        except (ValueError, KeyError) as e: return imr.oob(_note(str(e), True), "cv-msg")
    return await _refresh(request, imr, payload["face"])

def _run_view(r) -> str:
    """One run, whatever its pipeline: who fills its roles, each step and where it stands, what exists of its results, the last of its journal."""
    v, have = r.view(), set(r.data)
    nxt, kept = set(v["course"][0]) if v["course"] else set(), {unquote(f.stem) for f in (r.dir / "kept").glob("*.json")}
    def where(s): return "done" if "@" + s["id"] in have or (r.meta["state"] == "done" and s["id"] not in v["unreached"]) else "running" if s["id"] in v["busy"] else "unreached" if s["id"] in v["unreached"] else "next" if s["id"] in nxt else "waiting"   # a finished run read back from disk has only what its plan kept: its other steps were done all the same
    bound = "".join(f"""<div class="cv-dim"><b>{_esc(role)}</b>: <span class="mono">{_esc(b.get("asset"))}</span> on {_esc(b.get("provider"))}. {_esc(b.get("will", ""))}</div>""" for role, b in (r.meta.get("bound") or {}).items())
    steps = "".join(f"""<tr><td class="mono">{_esc(s["id"])}</td><td>{_esc(s["type"])}</td><td class="{_STATE.get(where(s), "")}">{where(s)}</td><td>{"kept" if "@" + s["id"] in kept else ""}</td></tr>""" for s in r.plan["steps"])
    start = set(r.plan.get("params") or {}) | set(r.plan.get("data") or {})
    keys = "".join(f"""<tr><td class="mono">{_esc(k)}</td><td>{_esc(_shown(val)[:400])}</td></tr>""" for k, val in r.data.items() if not k.startswith("@") and k not in start)
    again = _btn("It may run again", "run_decide", id=r.id, step=r.meta.get("held_at", "")) if r.meta["state"] == "held" else ""
    subs = "".join(f"""<div class="row cv-dim"><span class="mono grow">{_esc(c.id.split("~", 1)[1])}</span><span class="chip {_STATE.get(c.meta["state"], "")}">{_esc(c.meta["state"])}</span>{_btn("Open", "run_view", "ui-btn cv-small", id=c.id)}</div>""" for c in sorted(AV.director.runs.values(), key=lambda c: c.meta["created"]) if c.meta.get("parent") == r.id)
    up = _btn("Up", "run_view", id=r.meta["parent"]) if r.meta.get("parent") else ""
    return f"""<div class="cv-sec"><div class="row"><b class="grow">{_esc(r.plan.get("name") or r.id)}</b><span class="chip {_STATE.get(r.meta["state"], "")}">{_esc(r.meta["state"])}</span></div><div class="row">{again}{up}{_btn("Refresh", "run_view", id=r.id)}{_btn("Close", "run_view", id=r.id, close="1")}</div>{_dim(_esc(r.id) + " | " + _esc(r.meta.get("owner", "")))}{_note(r.meta["error"], True) if r.meta.get("error") else ""}<b>Roles</b>{bound or _dim("none placed yet")}<b>Steps</b><table class="cv-tbl"><tr><th>step</th><th>type</th><th>state</th><th></th></tr>{steps}</table>{"<b>Runs its steps made</b>" if subs else ""}{subs}<b>What exists of its results</b><table class="cv-tbl">{keys}</table><b>Journal</b><div class="quote-block mono cv-log">{_esc(chr(10).join((r.dir / "journal.jsonl").read_text().splitlines()[-12:]))}</div></div>"""

async def _h_run_view(request, payload, imr): return imr.oob("" if payload.get("close") else _run_view(_run(request, payload["id"])), "cv-run-view")

async def _h_run_decide(request, payload, imr):
    r = _run(request, payload["id"])
    AV.director.decide(r.id, payload["step"], again=True)
    await AV.go(r.id)
    return imr.oob(_run_view(r), "cv-run-view")

# --- Panel: review (what work proposed to change in a space; nothing there changes until it is accepted) ---

async def p_review(c) -> str:
    out = ""
    for sp in AV.lib.list("space"):
        if c.spec.get("spaces") and sp["id"] not in c.spec["spaces"]: continue
        if not Path(sp["root"]).is_dir():
            out += _dim(f"""{_esc(sp.get("name") or sp["id"])}: its folder {_esc(sp["root"])} does not exist on this portal""")
            continue
        out += f"""<div class="cv-dim"><b>{_esc(sp.get("name") or sp["id"])}</b> <span class="mono">{_esc(sp["root"])}</span></div>{BI.shadow_review_html(AV.space(sp["id"])[1], "corvid_review", {"space": sp["id"], "face": c.face["id"], "branch": IM.branch_id, "lvl": 1})}"""
    return out or _dim("no spaces in the library")

async def _h_review(request, payload, imr):
    if not _admin(request): return imr.oob(_note("Only a portal admin accepts or rejects changes for now.", True), "cv-msg")
    shadow = AV.space(payload["space"])[1]
    if payload["action"] == "diff": return imr.oob(_esc(shadow.diff(payload["path"])), payload["diff_target"])
    shadow.accept(payload["path"], force=bool(payload.get("force"))) if payload["action"] == "accept" else shadow.reject(payload["path"])
    return await _refresh(request, imr, payload["face"], _note(f"""{payload["path"]}: {payload["action"]}ed."""))

# --- Panels: conversation, conversations, roles (the portal's chat interface over runs) ---
# A conversation is a file: <data>/conversations/<user>/<id>.json {"id", "face", "title", "messages", "pins": {role: binding}, "pending": run id}. Each turn starts a run of the pipeline the face's conversation panel names; what the run's steps report while they work is shown as it comes.

def _talk_dir(user: str) -> Path: return DATA / "conversations" / user
def _talk(user: str, cid: str) -> dict: return json.loads((_talk_dir(user) / f"{cid}.json").read_text())
def _talk_save(user: str, t: dict): BI.write_json_atomic(_talk_dir(user) / f"""{t["id"]}.json""", t)
def _talks(user: str, face_id: str) -> list: return sorted((t for t in (json.loads(f.read_text()) for f in _talk_dir(user).glob("*.json")) if t["face"] == face_id), key=lambda t: t["changed"], reverse=True)
def _talk_new(user: str, face_id: str) -> dict:
    t = {"id": uuid.uuid4().hex[:10], "face": face_id, "title": "New conversation", "messages": [], "pins": {}, "pending": "", "changed": time.time()}
    _talk_dir(user).mkdir(parents=True, exist_ok=True)
    _talk_save(user, t)
    return t

def _current(request, face: dict, tab: dict) -> dict:
    """The conversation this face's tab shows: the one it names, else the latest, else a new one."""
    user, all_ = _user(request), _talks(_user(request), face["id"])
    return next((t for t in all_ if t["id"] == tab.get("cid")), None) or (all_[0] if all_ else _talk_new(user, face["id"]))

def _working(t: dict) -> bool: return bool(t["pending"]) and t["pending"] in AV.director.runs and AV.director.runs[t["pending"]].meta["state"] in LIVE
def _stop_vals(cid: str) -> dict: return {"type": "corvid_stop", "cid": cid, "lvl": 1, "branch": IM.branch_id}

async def p_conversation(c) -> str:
    t = _current(c.request, c.face, c.tab)
    head = f"""<b>{_esc(t["title"])}</b>"""
    return f"""<div class="cv-chat">{_cm(c.face["id"]).shell(t["id"], t["messages"], user=c.request.state.user, header_html=head, is_working=_working(t), stop_intent=_stop_vals(t["id"]))}</div>"""

async def p_conversations(c) -> str:
    cur = _current(c.request, c.face, c.tab)["id"]
    rows = "".join(f"""<div class="list-row row{" cv-on" if t["id"] == cur else ""}"><span class="grow cv-link" {_act("open_tab", id=c.face["id"], cid=t["id"])}><span id="cv-talk-title-{t["id"]}">{_esc(t["title"])}</span>{_dim(_when(t["changed"]))}</span>{_btn("&#x2715;", "talk_del", "ui-btn cv-small", face=c.face["id"], cid=t["id"], confirm="Delete this conversation? Its runs stay.")}</div>""" for t in _talks(_user(c.request), c.face["id"]))
    return f"""<div class="row">{_btn("New conversation", "talk_new", face=c.face["id"])}</div>{rows}"""

async def p_roles(c) -> str:
    """Who fills the roles of this face's conversation pipeline in the conversation shown: what the profile's candidates give, unless one is pinned here."""
    conv, t = _conv_spec(c.face), _current(c.request, c.face, c.tab)
    pl, offers = AV.lib.get("pipeline", _pipe(conv, t)) if AV.lib.has("pipeline", _pipe(conv, t)) else None, await _offers()
    if not pl: return _no_pipelines()
    def usual(r):
        cs = _cands(r, c.face.get("profiles", []))
        return "not pinned: " + ("; ".join(x["asset"] + (" when " + x["when"] if x.get("when") else "") for x in cs) if cs else "nothing yet - set it in Settings")
    fields = _role_fields(pl.get("roles") or {}, offers, "")
    for f in fields: f.options, f.hx_intent, f.hx_target = [("", usual(f.name)), *f.options[1:]], "corvid_pin", "none"
    return f"""{_unreached(offers)}<form onsubmit="return false"><input type="hidden" name="cid" value="{_esc(t["id"])}"><input type="hidden" name="pipeline" value="{_esc(pl["id"])}">{_group(fields).render(_role_values(t["pins"]), name_prefix="r_")}</form>{_dim("A choice here is a pin: it holds for this conversation and nothing switches it.")}"""

async def p_params(c) -> str:
    """The inputs of the face's conversation pipeline as they hold for the conversation shown: its own value where one was set here, else the face's, else the pipeline's default. How much is shown is the conversation panel's "show" (see _levels)."""
    conv, t = _conv_spec(c.face), _current(c.request, c.face, c.tab)
    if not AV.lib.has("pipeline", _pipe(conv, t)): return _no_pipelines()
    pl, pick = AV.lib.get("pipeline", _pipe(conv, t)), _pipe_pick(c.face, conv, t)
    own, params = t.get("inputs", {}), {k: v for k, v in (pl.get("params") or {}).items() if k != "messages"}
    assets = _role_assets(pl, await _offers(), c.face.get("profiles", []), t["pins"])
    levels = _levels(conv.get("show", {}), params)
    if all(v == "fixed" for v in levels.values()): return pick + _dim("This face keeps its own values for everything.")
    here = "Set in this conversation: " + ", ".join(params[k].get("label") or k for k in own if k in params) if own else "Nothing is set in this conversation: these are the face's values."
    back = _btn("Back to the face's", "param_save", face=c.face["id"], cid=t["id"], clear="1") if own else ""
    to_face = _btn("Make these the face's", "param_save", face=c.face["id"], cid=t["id"], to_face="1", include="#cv-param-f", confirm="Use these values for every conversation of this face that sets none of its own?") if _admin(c.request) else ""
    values = {k: own.get(k, conv.get("inputs", {}).get(k, v.get("default"))) for k, v in params.items()}
    return f"""{pick}<form id="cv-param-f" onsubmit="return false">{_exposed(_param_fields({"params": params}, assets), levels, _spread(values, params), "p_", "cv-param-f")}</form>{_dim(_esc(here))}<div class="row">{_btn("Use in this conversation", "param_save", face=c.face["id"], cid=t["id"], include="#cv-param-f")}{back}{to_face}</div>"""

async def _h_param_save(request, payload, imr):
    user, face = _user(request), AV.lib.get("face", payload["face"])
    t, conv = _talk(user, payload["cid"]), _conv_spec(face)
    pl = AV.lib.get("pipeline", _pipe(conv, t))
    params, assets = {k: v for k, v in (pl.get("params") or {}).items() if k != "messages"}, _role_assets(pl, await _offers(), face.get("profiles", []), t["pins"])
    vals = _gathered({k: v for k, v in _group(_param_fields({"params": params}, assets)).parse(payload, "p_").items() if k in _held(payload, "p_")}, params, assets)   # only what the form held: a fixed or hidden input keeps the face's value
    if payload.get("to_face"):
        if not _admin(request): return imr.oob(_note("Only a portal admin changes a face.", True), "cv-msg")
        conv["inputs"] = {**conv.get("inputs", {}), **vals}   # conv is the panel's own entry inside face, so the face now carries the values
        AV.lib.save("face", {k: v for k, v in face.items() if k not in ("modified", "by")}, by=user)
    _talk_save(user, {**t, "inputs": {} if payload.get("clear") or payload.get("to_face") else {k: v for k, v in vals.items() if v != conv.get("inputs", {}).get(k, params[k].get("default"))}})
    state = _tabs(await TM._load(request))
    return imr.oob(await _region(request, state, "right"), "cv-right")

def _pipe_pick(face: dict, conv: dict, t: dict) -> str:
    """The choice among what the face allows to answer in it (its conversation panel's "pipelines"), for the conversation shown; nothing when the face allows only its own."""
    ids = [conv["pipeline"]] + [i for i in conv.get("pipelines", []) if i != conv["pipeline"] and AV.lib.has("pipeline", i)]
    if len(ids) < 2: return ""
    f = BI.SettingField("pipeline", "What answers", "select", options=[(i, AV.lib.get("pipeline", i).get("name") or i) for i in ids if AV.lib.has("pipeline", i)], hint="For this conversation; its roles and options follow it.", hx_intent="corvid_talk_pipe", hx_target="none")
    return f"""<form onsubmit="return false"><input type="hidden" name="cid" value="{_esc(t["id"])}"><input type="hidden" name="face" value="{_esc(face["id"])}">{_group([f]).render({"pipeline": _pipe(conv, t)})}</form>"""

async def _h_talk_pipe(request, payload, imr):
    user = _user(request)
    t, conv = _talk(user, payload["cid"]), _conv_spec(AV.lib.get("face", payload["face"]))
    if payload.get("pipeline") in [conv["pipeline"], *conv.get("pipelines", [])]: _talk_save(user, {**t, "pipeline": payload["pipeline"], "inputs": {}, "pins": {}})   # inputs and pins belong to a pipeline: a new one starts from the face's
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right")

async def _h_pin(request, payload, imr):
    t = _talk(_user(request), payload["cid"])
    pl = AV.lib.get("pipeline", payload["pipeline"])
    t["pins"] = _picked(payload, pl.get("roles") or {}, "r_")
    _talk_save(_user(request), t)
    return imr.oob(await _region(request, _tabs(await TM._load(request)), "right"), "cv-right") if any(p.get("type") == "options" for p in (pl.get("params") or {}).values()) else imr   # the inputs shown follow who fills the role, where a pipeline takes an asset's own options

async def _show(request, imr, face_id: str, cid: str): return await IM.scripts["corvid_open_tab"][0](request, {"id": face_id, "cid": cid}, imr)   # the face's tab, showing that conversation
async def _h_talk_new(request, payload, imr): return await _show(request, imr, payload["face"], _talk_new(_user(request), payload["face"])["id"])

async def _h_talk_del(request, payload, imr):
    (_talk_dir(_user(request)) / f"""{payload["cid"]}.json""").unlink()
    return await _show(request, imr, payload["face"], "")

def _msg(role: str, text: str, **more) -> dict: return {"id": uuid.uuid4().hex[:8], "role": role, "content": text, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"), **more}
def _msgs_html(t: dict, user: str) -> str: return _cm(t["face"]).render_messages(t["messages"], viewer_name=user)
def _find(user: str, mid: str) -> tuple:
    """The conversation of this person that holds the message, and the message's place in it."""
    for t in (json.loads(f.read_text()) for f in _talk_dir(user).glob("*.json")):
        for i, m in enumerate(t["messages"]):
            if m["id"] == mid: return t, i
    raise KeyError(mid)

async def _h_say(request, payload, imr):
    """The chat form's send: the message joins the talk, the form answers at once (working indicator, emptied input) and the turn goes on by itself."""
    user, cid, content = _user(request), payload.get("cid", ""), (payload.get("content") or "").strip()
    t = _talk(user, cid)
    if not content or _working(t): return imr
    imr.raw(_take(user, t, _msg("user", content, user_name=user)))
    cm = _cm(t["face"])
    imr.raw(f"""<textarea id="cm-in-{cid}" name="content" class="cm-input" placeholder="{_esc(cm.placeholder)}" hx-swap-oob="outerHTML"></textarea>""")
    asyncio.create_task(_turn(user, t, payload.get("think") in ("1", "true", True), _may(request)))
    return imr

def _take(user: str, t: dict, mine: dict) -> str:
    """A person's message joins the conversation (the first one names it); answers what shows it: the message, and that an answer is being worked on."""
    cid, cm = t["id"], _cm(t["face"])
    t["messages"].append(mine)
    if len(t["messages"]) == 1: t["title"] = mine["content"][:50]
    _talk_save(user, {**t, "changed": time.time()})
    shown = f"""<span id="cv-talk-title-{cid}" hx-swap-oob="innerHTML">{_esc(t["title"])}</span><div id="cm-msgs-{cid}" hx-swap-oob="innerHTML">{_msgs_html(t, user)}</div>""" if len(t["messages"]) == 1 else cm.append_message_html(cid, mine, viewer_name=user)   # the first message replaces the empty-talk line
    return shown + cm.working_html(cid, _stop_vals(cid))

def _chat_note(cid: str, html_: str) -> str: return f"""<div id="cm-msgs-{cid}" hx-swap-oob="beforeend"><div class="cv-note">{html_}</div></div>"""   # a line shown in a conversation and not kept with it

async def _shown_everywhere(t: dict, user: str):
    """The conversation's messages as they are now, sent to every page of this person that shows it (another tab, the phone), not only the one that asked."""
    await WS.send_personal_message(f"""<div id="cm-msgs-{t["id"]}" hx-swap-oob="innerHTML">{_msgs_html(t, user)}</div>""", user)

async def _again(request, imr, t: dict, i: int):
    """The talk cut back to message i (a person's) and answered again from there. What came after it is taken off every page showing the talk; it is not lost: it is kept in the conversation's file under "earlier"."""
    user, cid = _user(request), t["id"]
    if _working(t): return imr.raw(_chat_note(cid, "It is still answering: stop that first (the stop button), then ask again."))
    if t["messages"][i + 1:]: t.setdefault("earlier", []).append({"cut": time.time(), "messages": t["messages"][i + 1:]})
    t["messages"] = t["messages"][:i + 1]
    _talk_save(user, {**t, "changed": time.time()})
    await _shown_everywhere(t, user)
    imr.oob(_msgs_html(t, user), "cm-msgs-" + cid)
    imr.raw(_cm(t["face"]).working_html(cid, _stop_vals(cid)))
    asyncio.create_task(_turn(user, t, False, _may(request)))
    return imr

async def _h_msg_retry(request, payload, imr):
    t, i = _find(_user(request), payload["id"])
    while i >= 0 and t["messages"][i]["role"] != "user": i -= 1   # asked on an answer: the message it answered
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
        if payload.get("resend"): return await _again(request, imr, t, i)
        await _shown_everywhere(t, user)
    return imr.oob(_msgs_html(t, user), "cm-msgs-" + t["id"])

async def _turn(user: str, t: dict, think: bool, may: list, spoken: bool = False):
    """One turn, for a talk whose last message is the person's: the face's pipeline runs with the talk so far and the inputs that hold for it (the face's, then the conversation's own), what its steps report is shown as it comes, and its answer (or why there is none) joins the talk with ways to open the run and to have it answered again."""
    face, cid, seen = AV.lib.get("face", t["face"]), t["id"], {"text": "", "thinking": "", "sent": 0.0}
    spec, cm = _conv_spec(face), _cm(t["face"])
    async def push(html_): await WS.send_personal_message(html_, user)
    def watch(step, ev):
        if ev.get("type") not in ("text", "thinking"): return
        seen[ev["type"]] += ev["text"]
        if time.time() - seen["sent"] > 0.12: seen["sent"] = time.time(); asyncio.ensure_future(push(cm.stream_content_html(cid, seen["text"], seen["thinking"][-2000:])))
    inputs = {**spec.get("inputs", {}), **t.get("inputs", {}), "messages": [{"role": m["role"], "content": m["content"]} for m in t["messages"] if m["role"] in ("user", "assistant")], **({"think": True} if think else {})}
    try: rid = await AV.start(_pipe(spec, t), inputs, owner=user, profiles=face.get("profiles", []), pins=t["pins"], watch=watch, may=may, case=face.get("case"))
    except (ValueError, KeyError) as e:
        t["messages"].append(note := _msg("system", f"No answer: {e}"))
        _talk_save(user, {**t, "changed": time.time()})
        return await push(cm.append_message_html(cid, note, viewer_name=user) + cm.working_hide_html(cid))
    _talk_save(user, {**t, "pending": rid, "changed": time.time()})
    state, r, mid = await AV.director.wait(rid), AV.director.runs[rid], uuid.uuid4().hex[:8]
    acts = [{"icon": "&#x2699;", "title": "The run behind this", "vals": {"type": "corvid_run_view", "id": rid, "lvl": 1, "branch": IM.branch_id}}, {"icon": "&#x21BA;", "title": "Answer again", "vals": {"type": "corvid_msg_retry", "id": mid, "lvl": 1, "branch": IM.branch_id}}, *([{"icon": "&#x1F4C4;", "title": "Save as a Word file", "vals": {"type": "corvid_msg_docx", "id": mid, "lvl": 1, "branch": IM.branch_id}}] if _office() else [])]
    out = _msg("assistant", _shown(r.data.get(spec.get("answer", "text"))), persona_name=face.get("name") or face["id"], thinking=_shown(r.data.get(spec.get("thinking", ""))), model=(next(iter((r.meta.get("bound") or {}).values()), {}) or {}).get("asset", ""), actions=acts) if state == "done" else _msg("system", f"""No answer: the run is {state}. {r.meta.get("error", "")}""", actions=acts[:1])
    t = _talk(user, cid)
    t["messages"].append({**out, "id": mid})
    _talk_save(user, {**t, "pending": "", "changed": time.time()})
    await push(cm.append_message_html(cid, t["messages"][-1], viewer_name=user) + cm.stream_clear_html(cid) + cm.working_hide_html(cid) + (f"""<div id="cv-run-view" hx-swap-oob="innerHTML">{_run_view(r)}</div>""" if state != "done" else ""))
    if state == "done" and spec.get("speak") and (spoken or spec.get("speak_typed")): asyncio.create_task(MEDIA.say(user, t, mid, t["messages"][-1]["content"], may))   # an answer to spoken words is spoken; "speak_typed" speaks every answer

def _office(): return ENV["tools"].get("office_files") if hasattr(ENV["tools"].get("office_files"), "md_to_docx") else None   # the portal's Office Files tool, when it is installed and writes Word files

async def _h_msg_docx(request, payload, imr):
    """One message written as a Word file by the portal's Office Files tool, into the space the face's conversation panel names ("export": {"space", "into"}; else made media, folder answers). A new file each time, under a name not taken yet: nothing is replaced. Only a space that takes files directly receives it."""
    user = _user(request)
    t, i = _find(user, payload["id"])
    ex = _conv_spec(AV.lib.get("face", t["face"])).get("export") or {}
    space = ex.get("space", "media")
    if not AV.lib.get("space", space).get("direct"): return imr.raw(_chat_note(t["id"], _esc(f"""Not saved: the space {space} takes proposals only, and a made file needs one that takes files directly ("direct": true).""")))
    fm = AV.space(space)[0]
    rel = fm.free_name("/".join(x for x in (ex.get("into", "answers").strip("/"), f"""{_slug(t["title"])[:40] or "answer"}-{time.strftime("%Y-%m-%d")}.docx""") if x))
    fm.resolve(rel).parent.mkdir(parents=True, exist_ok=True)
    _office().md_to_docx(t["messages"][i]["content"], fm.resolve(rel))
    return imr.raw(_chat_note(t["id"], f"""Saved as <a href="{_P}/media/{_esc(space)}/{quote(rel)}" download>{_esc(rel)}</a> in {_esc(AV.lib.get("space", space).get("name") or space)}."""))

async def _h_stop(request, payload, imr):
    t = _talk(_user(request), payload["cid"])
    if _working(t): AV.director.stop(t["pending"], now=True)
    return imr

async def _h_msg_delete(request, payload, imr):
    user = _user(request)
    for t in (json.loads(f.read_text()) for f in _talk_dir(user).glob("*.json")):
        if any(m["id"] == payload["id"] for m in t["messages"]):
            _talk_save(user, t := {**t, "messages": [m for m in t["messages"] if m["id"] != payload["id"]]})
            await _shown_everywhere(t, user)
    return imr.oob("", f"""cm-msg-{payload["id"]}""", swap="delete")

PANELS = {"providers": p_providers, "bindings": p_bindings, "guide": p_guide, "limits": p_limits, "library": p_library, "runs": p_runs, "review": p_review, "conversation": p_conversation, "conversations": p_conversations, "roles": p_roles, "params": p_params, "assets": ASSETS.p_assets, "records": ASSETS.p_records, "graph": ASSETS.p_graph, "gallery": MEDIA.p_gallery, "machines": MACHINES.p_machines, "chart": FIGURES.p_chart, "usage": FIGURES.p_usage}

# --- The face shell: faces are tabs; the active one's panels fill the workspace and the two side toolbars ---

def _tabs(state: dict) -> dict:
    """The tab state brought in line with the faces that exist now: one tab per face, in the faces' order; what a tab remembers (the conversation it shows) is kept."""
    faces, old = _faces(), state.get("tabs", {})
    state["tabs"] = {f["id"]: {**old.get(f["id"], {}), "id": f["id"], "label": f.get("name") or f["id"], "icon": f.get("icon", ""), "order": n, "path": f["id"]} for n, f in enumerate(faces)}
    if state.get("active") not in state["tabs"]: state["active"] = faces[0]["id"]
    return state

async def _panel(c) -> str:
    """One panel drawn. A panel that fails says so in its own place, with the error (the traceback goes to the server log), and the rest of the face is drawn: one failing panel does not take the page, and the way to another view, with it."""
    try: return await PANELS[c.spec["panel"]](c)
    except Exception as e:
        traceback.print_exc()
        return _note(f"""The panel "{c.spec["panel"]}" failed: {type(e).__name__}: {e}. The server log has the traceback.""", True)

def _folded(host: dict, tab: dict, guest, face: dict, vid: str) -> str:
    """A host face's rows of faces and views, folded: one line naming what is shown, which unfolds them."""
    shown = " - ".join(x for x in ((guest or host).get("name") or (guest or host)["id"], next((v.get("name") or v["id"] for v in face.get("views", []) if v["id"] == vid), "")) if x)
    return f"""<div class="row cv-rows"><span class="chip cv-link" title="Show the rows of faces and views" {_act("open_tab", id=host["id"], rows="shown")}>&#x25BE; {_esc(shown)}</span></div>"""

async def _region(request, state: dict, region: str, msg: str = "") -> str:
    host, tab = AV.lib.get("face", state["active"]), state["tabs"][state["active"]]
    guest, gview = _guest(host, tab)
    face = guest if guest and region == "main" else host
    lay = _layout(face, {"view": gview} if face is guest else tab)
    vid = lay["id"] if face.get("views") else ""
    parts = [(spec, await _panel(SimpleNamespace(request=request, face=face, spec=spec, key=f"{vid}:{region}.{n}", tab=tab, host=host["id"]))) for n, spec in enumerate(lay.get(region, []))]
    bar = ""
    if region == "main":
        hosted = [(host.get("name") or host["id"], not guest, {"embed": ""})] + [(f.get("name") or f["id"], bool(guest) and guest["id"] == f["id"], {"embed": f["id"] + ":"}) for f in _faces() if f["id"] in host.get("embeds", [])]
        views = [(v.get("name") or v["id"], v["id"] == vid, {"embed": f"""{guest["id"]}:{v["id"]}"""} if guest else {"view": v["id"]}) for v in face.get("views", [])]
        bar = (_tab_row("cv-host-tabs", host["id"], hosted) if host.get("embeds") else "") + (_tab_row("cv-view-tabs", host["id"], views) if views else "")
        if host.get("embeds"): bar = _folded(host, tab, guest, face, vid) if tab.get("rows") == "folded" else f"""<div class="row cv-rows"><div class="grow">{bar}</div><span class="chip cv-link" title="Fold these rows away; what is shown stays" {_act("open_tab", id=host["id"], rows="folded")}>&#x25B4;</span></div>"""
    if region == "main" and len(parts) == 1 and parts[0][0]["panel"] == "conversation": return bar + parts[0][1]   # a conversation alone fills the workspace
    body = "".join(_sec(spec.get("title", ""), html_) for spec, html_ in parts)
    top = f"""{_dim(_esc(face.get("about", "")))}<div id="cv-msg">{msg}</div>""" if region == "main" else ""
    return f"""{bar}<div class="scroll-pane cv">{top}{body}{"<div id='cv-run-view'></div>" if region == "right" else ""}</div>"""

async def _tab_content(request, state: dict):
    state = _tabs(state)
    return state, await _region(request, state, "main")

def _with_sides(base_fn):
    """A tab intent, acting on the faces as they are now, that also redraws the side toolbars for the face then shown."""
    async def _h(request, payload, imr):
        state = _tabs(await TM._load(request))
        await TM._save(request, state)   # the stored tabs are the faces that exist now, before the intent acts on them
        tab = state["tabs"].get(payload.get("id"), {})
        imr = await base_fn(request, {**payload, "label": tab.get("label", "Tab"), "icon": tab.get("icon", "")}, imr)   # opening a tab that exists again keeps its name and icon
        state = _tabs(await TM._load(request))
        for region in ("left", "right"): imr.oob(await _region(request, state, region), REGIONS[region])
        return imr
    return _h

async def _refresh(request, imr, face_id: str, msg: str = ""):
    """Everything of the face redrawn, with a message at the top of the workspace."""
    state = _tabs(await TM._load(request))
    if _guest(AV.lib.get("face", state["active"]), state["tabs"][state["active"]])[0] is None or state["tabs"][state["active"]]["embed"].split(":")[0] != face_id: state["active"] = face_id   # a face shown inside another stays inside it
    for region, el in REGIONS.items(): imr.oob(await _region(request, state, region, msg), el)
    return imr

# --- Routes and init ---

@router.get("")
@router.get("/")
async def root(request: Request):
    state = _tabs(await TM._load(request))
    bars = {"top": UI.toolbar(side="top", content=await TM.tab_bar_fn(state, "cv-tab-bar", "corvid", 1, allow_new=False, closable=False), size="2.5rem", id="cv-top", nesting_level=1, start_open=True, resizable=False),
            "left": UI.toolbar(side="left", content=f"""<div id="cv-left">{await _region(request, state, "left")}</div>""", size="14rem", id="cv-leftbar", nesting_level=1, phone_closed=True, close_on_select=True, start_open=bool(_layout(AV.lib.get("face", state["active"]), state["tabs"][state["active"]]).get("left")), resizable=True),
            "right": UI.toolbar(side="right", content=f"""<div id="cv-right">{await _region(request, state, "right")}</div>""", size="19rem", id="cv-rightbar", nesting_level=1, phone_closed=True, start_open=True, resizable=True)}
    return ENV["templates"].TemplateResponse(name="base.html", request=request, context={"request": request, "user": request.state.user, "nesting_level": 1, "shell_id": IM.branch_id, "content": f"""<div id="cv-workspace">{await _region(request, state, "main")}</div>""", "extra_css": CSS + CM.CSS, "extra_script": CM.SCRIPT, "toolbars": bars})

@router.post("/upload", response_class=HTMLResponse)
async def upload(request: Request):
    """Files from the person's computer into a folder of a space, through the portal's file manager; answers the run form again with them ticked."""
    form = await request.form()
    field, fm, rel = str(form["field"]), AV.space(str(form["space"]))[0], "/".join(x for x in (str(form.get("parent") or ""), str(form.get("new_folder") or "").strip()) if x)
    folder = fm.safe_rel(rel) if rel else ""   # the picked folder, and a new one inside it if named, made safe the way the file manager makes every upload path safe
    saved = await fm.save_uploads(folder, form.getlist("files"))
    pl = AV.lib.get("pipeline", str(form["pid"]))
    return HTMLResponse(await _run_form_html(request, str(form["face"]), pl["id"], str(form["key"]), {field: saved, pl["params"][field]["space_from"]: str(form["space"])}))

@router.get("/media/{space}/{path:path}")
async def media_file(request: Request, space: str, path: str): return await MEDIA.media_file(request, space, path)

@router.get("/audio/{name}")
async def audio_file(request: Request, name: str): return await MEDIA.audio_file(request, name)

@router.get("/install", response_class=HTMLResponse)
async def install(pid: str, name: str): return HTMLResponse(MACHINES.install_view(pid, name))

@router.get("/runs", response_class=HTMLResponse)
async def runs(request: Request, face: str, key: str): return HTMLResponse(_run_list(request, AV.lib.get("face", face), key))

def init_module(env: dict):
    global UI, BI, WS, IM, TM, CM, AV, PROV, ROLES, DATA
    ENV.update(env)
    BI, WS, UI = env["tools"]["built_ins"], env["ws"], env["templates"].env.globals["UI"]
    AV, PROV, ROLES, DATA = env["tools"]["aviary"].AVIARY, env["tools"]["aviary"].providers, env["tools"]["aviary"].roles, Path(env["data_dir"])
    AV.lib.shipped.append(Path(__file__).parent / "library")
    IM = env["InterfaceManager"](nesting_level=1, db_path=f"""{env["data_dir"]}/im_registry.db""")
    TM = BI.TabManager(namespace="corvid", tab_bar_id="cv-tab-bar", content_id="cv-workspace", render_content_fn=_tab_content, intent_prefix="corvid", IM=IM, scope="user", allow_new=False, closable=False)
    for intent in ("open", "focus"): IM.scripts[f"corvid_{intent}_tab"] = [_with_sides(getattr(TM, f"_{intent}"))]
    CM_OPTS.update(namespace="corvid", view_style="bubble", stream_toggle=False, think_toggle=True, stop_enabled=True, pin_enabled=True, allow_edit=True, allow_delete=True, allow_copy=True, show_info=True, show_model=True, markdown_mode="standard", action_intent_prefix="corvid", branch_id=IM.branch_id, nesting_level=1, IM=IM, intent_name="corvid_say", on_submit=_h_say, placeholder="Say something… (Ctrl+Enter to send)")
    CM = BI.ChatManager(**CM_OPTS)
    IM.scripts.update({f"corvid_{k}": [fn] for k, fn in {"provider_form": _h_provider_form, "provider_check": _h_provider_check, "provider_save": _h_provider_save, "provider_del": _h_provider_del, "bindings_save": _h_bindings_save, "limits_save": _h_limits_save, "lib_open": _h_lib_open, "lib_save": _h_lib_save, "lib_remove": _h_lib_remove, "run_form": _h_run_form, "run_setup": _h_run_setup, "run_start": _h_run_start, "run_go": _h_run_go, "run_stop": _h_run_stop, "run_view": _h_run_view, "run_decide": _h_run_decide, "review": _h_review, "pin": _h_pin, "talk_new": _h_talk_new, "talk_del": _h_talk_del, "stop": _h_stop, "msg_delete": _h_msg_delete, "msg_retry": _h_msg_retry, "msg_edit_form": _h_msg_edit_form, "msg_edit_save": _h_msg_edit_save, "msg_docx": _h_msg_docx, "param_save": _h_param_save, "talk_pipe": _h_talk_pipe, "run_remove": _h_run_remove, "run_again": _h_run_again}.items()})
    for mod in BESIDE.values(): mod.init(_Live())
    print(f"""[corvid] ready | faces: {[f["id"] for f in _faces()]}""")

CSS = """
.cv{font-size:.8rem;padding:.3rem .5rem}.cv-sec{border:var(--border-thick) solid var(--border);border-radius:var(--radius);padding:.4rem .55rem;margin:.4rem 0;background:var(--surface)}
.cv-dim{font-size:.72rem;color:var(--text_muted)}.cv-key{min-width:7rem}.cv-on{border-color:var(--accent);background:var(--accent_dim)}.cv-small{font-size:.65rem}.cv-link{cursor:pointer}
.cv-ok{color:#00ffa2}.cv-mid{color:#ffcc00}.cv-bad{color:#ff6b6b}.cv-danger{color:#ff6b6b}#cv-workspace{height:100%;min-height:0;display:flex;flex-direction:column}#cv-workspace>.cv{flex:1;min-height:0;overflow-y:auto}.cv-chat{flex:1;min-height:0;height:100%}#cv-workspace>.tabs-container{flex:none}.cv-role{margin:.35rem 0;padding:.25rem 0;border-top:var(--border-thick) solid var(--border)}.cv-edit{width:100%}.cv-machine{border:var(--border-thick) solid var(--border);border-radius:var(--radius);padding:.3rem .5rem;margin:.35rem 0}.cv-machine>summary{cursor:pointer}.cv-gallery{height:72vh}.cv-graph{height:68vh;min-height:20rem;border:var(--border-thick) solid var(--border);border-radius:var(--radius)}
.cv-form{border-left:3px solid var(--accent);padding:.3rem .5rem;margin:.3rem 0}.cv-log{max-height:14rem;font-size:.7rem}.cv-json{width:100%;min-height:18rem;font-size:.72rem}.cv-doc{max-height:60vh;overflow:auto;font-size:.75rem}
.cv-note{border-left:3px solid var(--accent);padding:.3rem .5rem;margin:.3rem 0}.cv-err{border-left:3px solid #ff6b6b;padding:.3rem .5rem;margin:.3rem 0}
.cv-tbl{border-collapse:collapse;font-size:.72rem;margin:.2rem 0 .5rem}.cv-tbl td,.cv-tbl th{border:var(--border-thick) solid var(--border);padding:.12rem .4rem;text-align:left;vertical-align:top;word-break:normal;overflow-wrap:anywhere}.cv-tbl td:first-child{white-space:nowrap}
"""
