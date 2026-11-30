"""blocks_view.py - a conversation's context blocks (Tessa's stream included): library texts (contexts, prompts, skills) placed by level, in order. The set is the conversation's own value "blocks" (Chat turn and Agent turn read it, steps.arrange places it); the pool is the library. A new block is written here and saved to the library, then added.
Levels (Aviary steps.LEVELS): system - with the standing instructions every turn; start - at the start of the conversation; latest - with the latest message; known - only named, read when needed (with tools)."""

C = None
KINDS = (("context", "context"), ("prompt", "prompt"), ("skill", "skill"))

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_blocks_{n}": [fn] for n, fn in (("add", _h_add), ("set", _h_set), ("remove", _h_remove), ("new", _h_new))})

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
        return f"""<tr><td>{C._esc(b.get("kind", "context"))}</td><td><b>{C._esc(o.get("name") or b["id"])}</b> <span class="cv-dim mono">{C._esc(b["id"])}</span>{gone}</td><td>{_sel("level", lvs, b.get("level", "system"), t="blocks_set", face=face, cid=t["id"], i=i)}</td><td><input type="number" name="order" value="{C._esc(b.get("order", 0))}" class="module-select" style="width:4em" {C._act("blocks_set", face=face, cid=t["id"], i=i)} hx-trigger="change"></td><td>{C._btn("&#x2715;", "blocks_remove", "ui-btn cv-small", face=face, cid=t["id"], i=i, title="Take it out of this conversation (it stays in the library)")}</td></tr>"""
    rows = "".join(row(i, b) for i, b in enumerate(have)) or """<tr><td colspan="5" class="cv-dim">none: the conversation's own values (prompt, contexts, standing instructions) alone</td></tr>"""
    pool = "".join(f"""<option value="{k}:{C._esc(o["id"])}">{k}: {C._esc(o.get("name") or o["id"])}</option>""" for k, _ in KINDS for o in sorted(lib.list(k), key=lambda o: o.get("name") or o["id"]))
    add = f"""<form id="cv-blocks-add" class="row" onsubmit="return false"><select name="pick" class="module-select grow">{pool}</select>{_sel("level", lvs, "system")}{C._btn("Add", "blocks_add", face=face, cid=t["id"], include="#cv-blocks-add")}</form>"""
    new = f"""<details><summary class="cv-dim">Write a new block (saved to the library, then added here)</summary><form id="cv-blocks-new" onsubmit="return false"><div class="row">{_sel("kind", KINDS, "context")}<input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)">{_sel("level", lvs, "system")}</div><textarea name="text" class="cm-input" rows="6" style="width:100%" placeholder="the text"></textarea><div class="row"><span class="grow"></span>{C._btn("Save and add", "blocks_new", face=face, cid=t["id"], include="#cv-blocks-new")}</div></form></details>"""
    levels = "".join(f"<li><b>{C._esc(k)}</b>: {C._esc(v)}</li>" for k, v in LV().items())
    return f"""{C._dim("Library texts put before the model, by level and in order within a level. The level belongs to this use: one block can be system here and latest elsewhere.")}<details><summary class="cv-dim">the levels</summary><ul>{levels}</ul></details><table class="cv-tbl"><tr><th>kind</th><th>block</th><th>level</th><th>order</th><th></th></tr>{rows}</table>{add}{new}"""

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

async def _h_new(request, payload, imr):
    """A new library text from the panel, then added to the set. A name already used in that kind gets a free name beside it (-2, -3 ...): nothing is overwritten."""
    kind, name = payload.get("kind", "context"), str(payload.get("name", "")).strip()
    if not name or not str(payload.get("text", "")).strip(): return imr.oob(C._note("A new block needs a name and a text.", True) + _body(payload["face"], C._talk(C._user(request), payload["cid"])), "cv-blocks")
    base = C._elid(name.lower())
    oid = next(x for x in (base, *(f"{base}-{n}" for n in range(2, 1000))) if not C.AV.lib.has(kind, x))
    C.AV.lib.save(kind, {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "text": str(payload["text"])})
    t = _save(request, payload, lambda bl: bl.append({"kind": kind, "id": oid, "level": payload.get("level", "system"), "order": len(bl)}))
    return imr.oob(C._note(f"Saved {kind} {oid} to the library and added it.") + _body(payload["face"], t), "cv-blocks")
