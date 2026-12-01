"""blocks_view.py - a conversation's context blocks (Tessa's stream included): library texts (contexts, prompts, skills) placed by level, in order. The set is the conversation's own value "blocks" (Chat turn and Agent turn read it, steps.arrange places it); the pool is the library. A new block is written here and saved to the library, then added.
Levels (Aviary steps.LEVELS): system - with the standing instructions every turn; start - at the start of the conversation; latest - with the latest message; known - only named, read when needed (with tools)."""

C = None
KINDS = (("context", "context"), ("prompt", "prompt"), ("skill", "skill"))   # texts a new block can be
PICK = (*KINDS, ("assembly", "assembly"))   # what can be added: a text, or an assembly (a kept, ordered set of blocks)

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_blocks_{n}": [fn] for n, fn in (("add", _h_add), ("set", _h_set), ("remove", _h_remove), ("new", _h_new), ("absorb", _h_absorb), ("keep", _h_keep), ("fill", _h_fill))})

def LV() -> dict: return C.ENV["tools"]["aviary"].steps.LEVELS

# --- Panel ---
async def p_blocks(c) -> str:
    t = C._current(c.request, c.face, c.tab)
    return f"""<div id="cv-blocks">{_body(c.face["id"], t)}</div>"""

def _opt(v: str, label: str, cur: str) -> str: return f"""<option value="{C._esc(v)}"{" selected" if v == cur else ""}>{C._esc(label)}</option>"""
def _sel(name: str, opts, cur: str, **act) -> str:
    """A select; with act, a change of it is sent at once as that intent (its own value included)."""
    on = f"""{C._act(**act)} hx-trigger="change" """ if act else ""
    return f"""<select name="{name}" class="module-select" {on}>{"".join(_opt(v, label, cur) for v, label in opts)}</select>"""

def _body(face: str, t: dict) -> str:
    lib, have = C.AV.lib, list((t.get("inputs") or {}).get("blocks") or [])
    lvs = [(k, k) for k in LV()]
    def row(i, b):
        o = lib.get(b.get("kind", "context"), b["id"]) if lib.has(b.get("kind", "context"), b["id"]) else {}
        gone = "" if o else """ <span class="chip cv-bad">not in the library: a turn stops until it is removed or made again</span>"""
        if o and b.get("kind") == "assembly": gone = f""" <span class="cv-dim">({len(o.get("blocks") or [])} blocks: {C._esc(", ".join(x["id"] for x in o.get("blocks") or []))})</span>"""
        return f"""<tr><td>{C._esc(b.get("kind", "context"))}</td><td><b>{C._esc(o.get("name") or b["id"])}</b> <span class="cv-dim mono">{C._esc(b["id"])}</span>{gone}</td><td>{_sel("level", lvs, b.get("level", "system"), t="blocks_set", face=face, cid=t["id"], i=i)}</td><td><input type="number" name="order" value="{C._esc(b.get("order", 0))}" class="module-select" style="width:4em" {C._act("blocks_set", face=face, cid=t["id"], i=i)} hx-trigger="change"></td><td>{C._btn("&#x2715;", "blocks_remove", "ui-btn cv-small", face=face, cid=t["id"], i=i, title="Take it out of this conversation (it stays in the library)")}</td></tr>"""
    rows = "".join(row(i, b) for i, b in enumerate(have)) or """<tr><td colspan="5" class="cv-dim">none: the conversation's own values (prompt, contexts, standing instructions) alone</td></tr>"""
    pool = "".join(f"""<option value="{k}:{C._esc(o["id"])}">{k}: {C._esc(o.get("name") or o["id"])}</option>""" for k, _ in PICK for o in sorted(lib.list(k), key=lambda o: o.get("name") or o["id"]))
    add = f"""<form id="cv-blocks-add" class="row" onsubmit="return false"><select name="pick" class="module-select grow">{pool}</select>{_sel("level", lvs, "system")}{C._btn("Add", "blocks_add", face=face, cid=t["id"], include="#cv-blocks-add")}</form>"""
    new = f"""<details><summary class="cv-dim">Write a new block (saved to the library, then added here)</summary><form id="cv-blocks-new" onsubmit="return false"><div class="row">{_sel("kind", KINDS, "context")}<input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)">{_sel("level", lvs, "system")}</div><textarea name="text" class="cm-input" rows="6" style="width:100%" placeholder="the text"></textarea><div class="row"><span class="grow"></span>{C._btn("Save and add", "blocks_new", face=face, cid=t["id"], include="#cv-blocks-new")}</div></form></details>"""
    levels = "".join(f"<li><b>{C._esc(k)}</b>: {C._esc(v)}</li>" for k, v in LV().items())
    return f"""{C._dim("Library texts put before the model, by level and in order within a level: the blocks at the system level are the system prompt. The level belongs to this use: one block can be system here and latest elsewhere.")}<details><summary class="cv-dim">the levels</summary><ul>{levels}</ul></details>{_older(face, t)}<table class="cv-tbl"><tr><th>kind</th><th>block</th><th>level</th><th>order</th><th></th></tr>{rows}</table>{add}{new}{_keep_form(face, t, have)}{_fill_form(face, t, have)}"""

def _older(face: str, t: dict) -> str:
    """The older parts of the system prompt this conversation still sets (a kept prompt, contexts), with a way to make them blocks."""
    i = _effective(face, t)
    if not (i.get("prompt") or i.get("contexts")): return ""
    names = ", ".join([*([f"""prompt {i["prompt"]}"""] if i.get("prompt") else []), *(f"context {c}" for c in i.get("contexts") or [])])
    return f"""<div class="row cv-mid">{C._esc(f"Also sent before these, the older way: {names}.")}<span class="grow"></span>{C._btn("Make them blocks", "blocks_absorb", face=face, cid=t["id"], title="Each becomes a system-level block before the others, in the same order, and the older values are emptied for this conversation: what the model is sent stays the same")}</div>"""

def _effective(face: str, t: dict) -> dict:
    """The conversation's inputs as a turn gets them: the face's and its mode's, then its own."""
    return {**C._base(C._conv_spec(C.AV.lib.get("face", face)), t), **(t.get("inputs") or {})}

def _keep_form(face: str, t: dict, have: list) -> str:
    if not have: return ""
    return f"""<details><summary class="cv-dim">Keep these blocks as an assembly (to use whole elsewhere)</summary><form id="cv-blocks-keep" class="row" onsubmit="return false"><input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)">{C._btn("Keep", "blocks_keep", face=face, cid=t["id"], include="#cv-blocks-keep", title="Saved to the library as a new assembly with these blocks, levels, order and this conversation's values; this list stays as it is")}</form></details>"""

def _fill_form(face: str, t: dict, have: list) -> str:
    """The conversation's values for {{keys}}, one "key = value" a line, with the keys its blocks hold that have no value anywhere."""
    lib, steps = C.AV.lib, C.ENV["tools"]["aviary"].steps
    vals = (t.get("inputs") or {}).get("fill") or {}
    try: placed = steps.expand(lib, have, vals)
    except ValueError: placed = []
    open_keys = sorted({k for b in placed if lib.has(b.get("kind", "context"), b["id"]) for k in steps.FILL.findall(str(lib.get(b.get("kind", "context"), b["id"]).get("text", ""))) if k not in (b.get("fill") or {})})
    lines = "\n".join(f"{k} = {v}" for k, v in vals.items())
    return f"""<details{" open" if open_keys else ""}><summary class="cv-dim">Values for {{{{keys}}}} in these blocks{": " + C._esc(", ".join(open_keys)) + " have none" if open_keys else ""}</summary><form id="cv-blocks-fill" onsubmit="return false"><textarea name="fill" class="cm-input mono" rows="4" style="width:100%" placeholder="Name = Tessa">{C._esc(lines)}</textarea><div class="row"><span class="grow"></span>{C._btn("Set", "blocks_fill", face=face, cid=t["id"], include="#cv-blocks-fill")}</div></form></details>"""

# --- Intents ---
def _save(request, payload, change) -> tuple:
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    bl = list((t.get("inputs") or {}).get("blocks") or [])
    change(bl)
    t = {**t, "inputs": {**(t.get("inputs") or {}), "blocks": bl}}
    C._talk_save(user, t)
    return t

async def _h_add(request, payload, imr):
    kind, _, oid = str(payload.get("pick", "")).partition(":")
    t = _save(request, payload, lambda bl: bl.append({"kind": kind, "id": oid, "level": payload.get("level", "system"), "order": len(bl)}) if oid else None)
    return imr.oob(_body(payload["face"], t), "cv-blocks")

async def _h_set(request, payload, imr):
    i = int(payload["i"])
    def ch(bl): bl[i] = {**bl[i], **({"level": payload["level"]} if payload.get("level") else {}), **({"order": float(payload["order"])} if str(payload.get("order", "")).strip() else {})}
    return imr.oob(_body(payload["face"], _save(request, payload, ch)), "cv-blocks")

async def _h_remove(request, payload, imr): return imr.oob(_body(payload["face"], _save(request, payload, lambda bl: bl.pop(int(payload["i"])))), "cv-blocks")

async def _h_absorb(request, payload, imr):
    """The kept prompt and contexts this conversation sets become system-level blocks before the others (same order), and the older values are emptied for it."""
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    i = _effective(payload["face"], t)
    older = [*([{"kind": "prompt", "id": i["prompt"]}] if i.get("prompt") else []), *({"kind": "context", "id": c} for c in i.get("contexts") or [])]
    low = min([float(b.get("order") or 0) for b in i.get("blocks") or []] or [0])
    t = {**t, "inputs": {**(t.get("inputs") or {}), "prompt": "", "contexts": [], "blocks": [*({**b, "level": "system", "order": low - len(older) + n} for n, b in enumerate(older)), *(i.get("blocks") or [])]}}
    C._talk_save(user, t)
    return imr.oob(C._note(f"{len(older)} made blocks, first at the system level.") + _body(payload["face"], t), "cv-blocks")

async def _h_keep(request, payload, imr):
    """This conversation's blocks saved as a new library assembly (a free id beside a used one: nothing is overwritten)."""
    t, name = C._talk(C._user(request), payload["cid"]), str(payload.get("name", "")).strip()
    if not name: return imr.oob(C._note("An assembly needs a name.", True) + _body(payload["face"], t), "cv-blocks")
    base = C._elid(name.lower())
    oid = next(x for x in (base, *(f"{base}-{n}" for n in range(2, 1000))) if not C.AV.lib.has("assembly", x))
    C.AV.lib.save("assembly", {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "blocks": list((t.get("inputs") or {}).get("blocks") or []), "fill": dict((t.get("inputs") or {}).get("fill") or {})})
    return imr.oob(C._note(f"Kept as assembly {oid}: add it wherever blocks are chosen.") + _body(payload["face"], t), "cv-blocks")

async def _h_fill(request, payload, imr):
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    vals = {k.strip(): v.strip() for k, _, v in (ln.partition("=") for ln in str(payload.get("fill", "")).splitlines()) if k.strip() and _}
    t = {**t, "inputs": {**(t.get("inputs") or {}), "fill": vals}}
    C._talk_save(user, t)
    return imr.oob(_body(payload["face"], t), "cv-blocks")

async def _h_new(request, payload, imr):
    """A new library text from the panel, then added to the set. A name already used in that kind gets a free name beside it (-2, -3 ...): nothing is overwritten."""
    kind, name = payload.get("kind", "context"), str(payload.get("name", "")).strip()
    if not name or not str(payload.get("text", "")).strip(): return imr.oob(C._note("A new block needs a name and a text.", True) + _body(payload["face"], C._talk(C._user(request), payload["cid"])), "cv-blocks")
    base = C._elid(name.lower())
    oid = next(x for x in (base, *(f"{base}-{n}" for n in range(2, 1000))) if not C.AV.lib.has(kind, x))
    C.AV.lib.save(kind, {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "text": str(payload["text"])})
    t = _save(request, payload, lambda bl: bl.append({"kind": kind, "id": oid, "level": payload.get("level", "system"), "order": len(bl)}))
    return imr.oob(C._note(f"Saved {kind} {oid} to the library and added it.") + _body(payload["face"], t), "cv-blocks")
