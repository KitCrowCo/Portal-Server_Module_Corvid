"""blocks_view.py - what a model is given besides the conversation, as context blocks. Prompts, skills, reference pieces and assemblies are all context blocks; what differs is the group a use places one in (Aviary steps.LEVELS):
- System prompt ("system"): goes with the model every turn, not part of the conversation.
- Opening ("start", the user prompt): placed with the conversation's first message - a warm-up, a starting template, a specialist's brief.
- On hand ("known"): named to the model and read whole when it needs it (read_block) - a skill's reference, condensed background.
("latest", with the latest message every turn, is kept for uses that set it.)
Blocks come from the pool (the library: contexts, prompts, skills, assemblies, sorted by tags) or are written here, kept only where they are used or also put in the pool. Each group holds as many as needed, in order; {{keys}} take values from an assembly's defaults, the identity's and this conversation's values. Where the conversation answers as an identity there are two sets: the identity's own (in the identity, placed first in every use of it) and this conversation's, after them. Chat turn and Agent turn read them as one set (for_turn)."""

C = None
KINDS = (("context", "context"), ("prompt", "prompt"), ("skill", "skill"))   # library kinds a block written here can be kept as
PICK = (*KINDS, ("assembly", "assembly"))   # what the pool holds: a text, or an assembly (a kept, ordered set of blocks)
GROUPS = ("system", "start", "known")   # the groups a person sets; any other level is shown only where a set uses it

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_blocks_{n}": [fn] for n, fn in (("add", _h_add), ("set", _h_set), ("remove", _h_remove), ("new", _h_new), ("text", _h_text), ("topool", _h_topool), ("keep", _h_keep), ("fill", _h_fill))})

def LV() -> dict: return C.ENV["tools"]["aviary"].steps.LEVELS
def _title(lv: str) -> tuple: return tuple(x.strip() for x in LV().get(lv, lv).partition(":")[::2])   # (group name, what it is for)

# --- Sets ---
def _ident(face: str) -> dict: return C._identity(C._conv_spec(C.AV.lib.get("face", face))) if C.AV.lib.has("face", face) else {}   # the identity this face's conversation answers as, if it names one
def _list(face: str, t: dict, where: str) -> list: return list((_ident(face) if where == "own" else (t.get("inputs") or {})).get("blocks") or [])

def _migrated(user: str, t: dict) -> dict:
    """A conversation's written instructions ("system", the older free-text field) kept as a block written here in its System prompt group, once: nothing is lost, and there is one place to see and change them."""
    if not str((t.get("inputs") or {}).get("system") or "").strip(): return t
    i = t["inputs"]
    t = {**t, "inputs": {**i, "system": "", "blocks": [{"text": str(i["system"]), "name": "Written for this conversation", "level": "system", "order": -1}, *(i.get("blocks") or [])]}}
    C._talk_save(user, t)
    return t

def for_turn(conv: dict, params: dict, inputs: dict) -> dict:
    """A turn's blocks as one set, for a pipeline that takes blocks: the identity's own first (every use of it), then what a face, mode or conversation still gives in the older fields (a kept prompt and contexts, written instructions: as System prompt blocks, in that order), then the conversation's own. {{key}} values: the identity's, then the conversation's. A pipeline without blocks is given its inputs as they are."""
    if "blocks" not in params: return inputs
    i = C._identity(conv)
    older = [*([{"kind": "prompt", "id": inputs["prompt"]}] if inputs.get("prompt") and "prompt" not in params else []), *({"kind": "context", "id": c} for c in (inputs.get("contexts") or [] if "contexts" not in params else [])), *([{"text": str(inputs["system"]), "name": "Written instructions"}] if str(inputs.get("system") or "").strip() else [])]
    placed = [*({**b, "order": float(b.get("order") or 0) - 2000} for b in i.get("blocks") or []), *({**b, "level": "system", "order": n - 1000} for n, b in enumerate(older)), *(inputs.get("blocks") or [])]
    return {**{k: v for k, v in inputs.items() if not (k in ("prompt", "contexts") and k not in params)}, "blocks": placed, **({"system": ""} if "system" in params else {}), **({"fill": {**(i.get("fill") or {}), **(inputs.get("fill") or {})}} if "fill" in params else {})}

# --- Panel ---
async def p_blocks(c) -> str:
    """Panel spec "only": "own" draws the identity's own blocks alone (where it is set up), "use" this conversation's alone; empty both."""
    t, only = _migrated(C._user(c.request), C._current(c.request, c.face, c.tab)), c.spec.get("only", "")
    return f"""<div id="{_did(only)}">{_body(c.face["id"], t, only)}</div>"""

def _did(only: str) -> str: return f"cv-blocks{'-' + only if only else ''}"   # one holder per way of drawing, so two can be on one page

def _opt(v: str, label: str, cur: str) -> str: return f"""<option value="{C._esc(v)}"{" selected" if v == cur else ""}>{C._esc(label)}</option>"""
def _sel(name: str, opts, cur: str, **act) -> str:
    """A select; with act, a change of it is sent at once as that intent (its own value included)."""
    on = f"""{C._act(**act)} hx-trigger="change" """ if act else ""
    return f"""<select name="{name}" class="module-select" {on}>{"".join(_opt(v, label, cur) for v, label in opts)}</select>"""

def _pool() -> str:
    """The pool as options grouped by tag (an object with several tags is under each; untagged ones last): "kind: name"."""
    lib, by = C.AV.lib, {}
    for k, _ in PICK:
        for o in lib.list(k): [by.setdefault(tg, []).append((f"""{k}:{o["id"]}""", f"""{k}: {o.get("name") or o["id"]}""")) for tg in (o.get("tags") or ["(no tag)"])]
    keys = sorted((x for x in by if x != "(no tag)"), key=str.lower) + (["(no tag)"] if "(no tag)" in by else [])
    return "".join(f"""<optgroup label="{C._esc(tg)}">{"".join(_opt(v, label, "") for v, label in sorted(by[tg], key=lambda x: x[1].lower()))}</optgroup>""" for tg in keys)

def _row(face: str, t: dict, where: str, i: int, b: dict, who: str, only: str = "") -> str:
    """One block of one set: whose, what (pool entry or written here, with an edit), its order, a move to another group, remove."""
    lib, ids = C.AV.lib, dict(face=face, cid=t["id"], i=i, where=where, only=only)
    groups = [(g, _title(g)[0]) for g in (*GROUPS, *([b["level"]] if b.get("level") and b["level"] not in GROUPS else []))]
    if "text" in b:
        what = f"""<b>{C._esc(b.get("name") or "written here")}</b> <span class="cv-dim">(written here)</span><details><summary class="cv-dim">its text</summary><form id="cv-bt-{where}-{i}" onsubmit="return false"><textarea name="text" class="cm-input" rows="5" style="width:100%">{C._esc(b["text"])}</textarea><div class="row"><input name="name" class="grow module-select" value="{C._esc(b.get("name", ""))}" placeholder="name">{C._btn("Save", "blocks_text", include=f"#cv-bt-{where}-{i}", **ids)}{C._btn("Put it in the pool too", "blocks_topool", include=f"#cv-bt-{where}-{i}", title="Saved to the library as a context (to use elsewhere); here it then names that one", **ids)}</div></form></details>"""
    else:
        o = lib.get(b.get("kind", "context"), b["id"]) if lib.has(b.get("kind", "context"), b["id"]) else {}
        inner = f""" <span class="cv-dim">({len(o.get("blocks") or [])} blocks: {C._esc(", ".join(x.get("id") or x.get("name") or "written" for x in o.get("blocks") or []))})</span>""" if o and b.get("kind") == "assembly" else ""
        tags = f""" <span class="cv-dim">{C._esc(" ".join("#" + x for x in o.get("tags") or []))}</span>""" if o.get("tags") else ""
        what = f"""<b>{C._esc(o.get("name") or b["id"])}</b> <span class="cv-dim">{C._esc(b.get("kind", "context"))}</span>{tags}{inner}""" + ("" if o else """ <span class="chip cv-bad">not in the pool: a turn stops until it is removed or made again</span>""")
    return f"""<tr><td class="cv-dim">{C._esc(who)}</td><td>{what}</td><td><input type="number" name="order" value="{C._esc(b.get("order", 0))}" class="module-select" style="width:4em" {C._act("blocks_set", **ids)} hx-trigger="change"></td><td>{_sel("level", groups, b.get("level", "system"), t="blocks_set", **ids)}</td><td>{C._btn("&#x2715;", "blocks_remove", "ui-btn cv-small", title="Take it out of this set (a pool entry stays in the library)", **ids)}</td></tr>"""

def _sets(face: str, only: str) -> list:
    i = _ident(face)
    return [(w, who) for w, who in ((("own", f"""{i.get("name") or "its"}'s own"""),) if i else ()) + (("use", "this conversation"),) if not only or w == only]

def _group(face: str, t: dict, lv: str, only: str = "") -> str:
    """One group: its blocks from the sets shown (the identity's own first), then adding from the pool or writing one here."""
    i, sets = _ident(face), _sets(face, only)
    rows = "".join(_row(face, t, w, n, b, who, only) for w, who in sets for n, b in enumerate(_list(face, t, w)) if b.get("level", "system") == lv)
    to = f"""<input type="hidden" name="where" value="{only or "use"}">""" if only or not i else _sel("where", [("own", f"""its own (every use of {i.get("name") or "it"})"""), ("use", "this conversation only")], "own" if lv == "system" else "use")
    fid = f"{_did(only)}-{lv}"
    add = f"""<form id="{fid}-add" class="row" onsubmit="return false"><select name="pick" class="module-select grow">{_pool()}</select>{to}<input type="hidden" name="level" value="{lv}">{C._btn("Add", "blocks_add", face=face, cid=t["id"], only=only, include=f"#{fid}-add")}</form>"""
    kinds = _sel("kind", KINDS, "context")
    new = f"""<details><summary class="cv-dim">Write one here</summary><form id="{fid}-new" onsubmit="return false"><div class="row"><input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)"><input name="tags" class="module-select" placeholder="tags, space between">{to}</div><textarea name="text" class="cm-input" rows="5" style="width:100%" placeholder="the text ({{{{Key}}}} for a value filled per use)"></textarea><div class="row"><label class="cv-dim"><input type="checkbox" name="pool" value="1"> also keep it in the pool as a</label>{kinds}<input type="hidden" name="level" value="{lv}"><span class="grow"></span>{C._btn("Add", "blocks_new", face=face, cid=t["id"], only=only, include=f"#{fid}-new")}</div></form></details>"""
    title, about = _title(lv)
    table = f"""<table class="cv-tbl"><tr><th></th><th>block</th><th>order</th><th>group</th><th></th></tr>{rows}</table>""" if rows else C._dim("none")
    return f"""<div class="sec"><b>{C._esc(title)}</b>{C._dim(C._esc(about))}{table}{add}{new}</div>"""

def _body(face: str, t: dict, only: str = "") -> str:
    i = _ident(face)
    used = {b.get("level", "system") for w, _ in _sets(face, only) for b in _list(face, t, w)}
    who = "" if only == "use" else f""" {C._esc(i.get("name") or "Its")}'s own blocks are kept in the identity and placed first in every use of it{"" if only else "; this conversation's come after them"}.""" if i else ""
    head = C._dim(f"""Everything given to the model besides the conversation is a context block: from the pool (the library, by tag) or written here. Each group holds as many as needed, in order (order within a group; the group can be changed per block).{who}""")
    shown = [b for w, _ in _sets(face, only) for b in _list(face, t, w)]
    keep = "" if only == "own" else _keep_form(face, t, _list(face, t, "use"))
    return f"""{head}{"".join(_group(face, t, lv, only) for lv in (*GROUPS, *(x for x in LV() if x not in GROUPS and x in used)))}<div class="sec"><b>Arranging</b>{_fill_form(face, t, shown, only)}{keep}</div>"""

def _keep_form(face: str, t: dict, have: list) -> str:
    if not have: return ""
    return f"""<details><summary class="cv-dim">Keep this conversation's blocks as an assembly (to use whole elsewhere)</summary><form id="cv-blocks-keep" class="row" onsubmit="return false"><input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)"><input name="tags" class="module-select" placeholder="tags">{C._btn("Keep", "blocks_keep", face=face, cid=t["id"], include="#cv-blocks-keep", title="Saved to the pool as a new assembly with these blocks, groups, order and this conversation's values; this list stays as it is")}</form></details>"""

def _fill_form(face: str, t: dict, have: list, only: str = "") -> str:
    """Values for {{keys}}, one "key = value" a line - the identity's own where only its blocks are shown, else the conversation's - with the keys the blocks hold that have no value anywhere."""
    lib, steps = C.AV.lib, C.ENV["tools"]["aviary"].steps
    vals = (_ident(face).get("fill") if only == "own" else (t.get("inputs") or {}).get("fill")) or {}
    try: placed = steps.expand(lib, have, {**(_ident(face).get("fill") or {}), **vals})   # the identity's values hold too ("fill" in the identity), below this conversation's
    except ValueError: placed = []
    text = lambda b: str(b["text"]) if "text" in b else str(lib.get(b.get("kind", "context"), b["id"]).get("text", "")) if lib.has(b.get("kind", "context"), b["id"]) else ""
    open_keys = sorted({k for b in placed for k in steps.FILL.findall(text(b)) if k not in (b.get("fill") or {})})
    lines = "\n".join(f"{k} = {v}" for k, v in vals.items())
    return f"""<details{" open" if open_keys else ""}><summary class="cv-dim">Values for {{{{keys}}}} in these blocks{": " + C._esc(", ".join(open_keys)) + " have none" if open_keys else ""}</summary><form id="{_did(only)}-fill" onsubmit="return false"><textarea name="fill" class="cm-input mono" rows="4" style="width:100%" placeholder="Name = Tessa">{C._esc(lines)}</textarea><div class="row"><span class="grow"></span>{C._btn("Set", "blocks_fill", face=face, cid=t["id"], only=only, include=f"#{_did(only)}-fill")}</div></form></details>"""

# --- Intents ---
def _save(request, payload, change) -> dict:
    """Changes one set of blocks and keeps it: the identity's own ("where": "own", a portal admin only; saved as a new version of the identity) or the conversation's. Returns the conversation."""
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    if payload.get("where") == "own" and (i := _ident(payload["face"])):
        if not C._admin(request): raise PermissionError("Only a portal admin changes an identity's own blocks.")
        bl = list(i.get("blocks") or [])
        change(bl)
        C.AV.lib.save("identity", {**{k: v for k, v in i.items() if k not in ("modified", "by")}, "blocks": bl}, by=user)
        return t
    bl = list((t.get("inputs") or {}).get("blocks") or [])
    change(bl)
    t = {**t, "inputs": {**(t.get("inputs") or {}), "blocks": bl}}
    C._talk_save(user, t)
    return t

def _redraw(request, payload, imr, t: dict = None, said: str = "", bad: bool = False):
    only = payload.get("only", "")
    return imr.oob((C._note(said, bad) if said else "") + _body(payload["face"], t or C._talk(C._user(request), payload["cid"]), only), _did(only))

def _changed(request, payload, imr, change, said: str = ""):
    try: t = _save(request, payload, change)
    except PermissionError as e: return _redraw(request, payload, imr, None, str(e), True)
    return _redraw(request, payload, imr, t, said)

def _end(bl: list, lv: str) -> float: return max((float(b.get("order") or 0) for b in bl if b.get("level", "system") == lv), default=-1) + 1   # after the last of its group
def _tags(v) -> list: return [x.lstrip("#") for x in str(v or "").replace(",", " ").split() if x.strip("#")]
def _free(kind: str, name: str) -> str:
    base = C._elid(name.lower())
    return next(x for x in (base, *(f"{base}-{n}" for n in range(2, 1000))) if not C.AV.lib.has(kind, x))   # a used name gets a free one beside it: nothing is overwritten

async def _h_add(request, payload, imr):
    kind, _, oid = str(payload.get("pick", "")).partition(":")
    lv = payload.get("level", "system")
    return _changed(request, payload, imr, lambda bl: bl.append({"kind": kind, "id": oid, "level": lv, "order": _end(bl, lv)}) if oid else None)

async def _h_set(request, payload, imr):
    i = int(payload["i"])
    def ch(bl):
        moved = payload.get("level") and payload["level"] != bl[i].get("level", "system")
        bl[i] = {**bl[i], "level": payload["level"], "order": _end(bl, payload["level"])} if moved else {**bl[i], **({"order": float(payload["order"])} if str(payload.get("order", "")).strip() else {})}   # a block moved to another group goes to its end
    return _changed(request, payload, imr, ch)

async def _h_remove(request, payload, imr): return _changed(request, payload, imr, lambda bl: bl.pop(int(payload["i"])))

async def _h_new(request, payload, imr):
    """A block written here, added to the group it was written in: kept only where it is used, or (pool ticked) also saved to the library and named from there."""
    name, text, lv = str(payload.get("name", "")).strip(), str(payload.get("text", "")), payload.get("level", "system")
    if not text.strip(): return _redraw(request, payload, imr, None, "A block needs a text.", True)
    if not payload.get("pool"): return _changed(request, payload, imr, lambda bl: bl.append({"text": text, "name": name or "written here", "about": str(payload.get("about", "")).strip(), "level": lv, "order": _end(bl, lv)}))
    if not name: return imr.oob(C._note("A block kept in the pool needs a name.", True), "cv-msg")
    kind = payload.get("kind", "context")
    oid = _free(kind, name)
    C.AV.lib.save(kind, {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "text": text, "tags": _tags(payload.get("tags"))})
    return _changed(request, payload, imr, lambda bl: bl.append({"kind": kind, "id": oid, "level": lv, "order": _end(bl, lv)}), f"Kept {kind} {oid} in the pool and added it.")

async def _h_text(request, payload, imr):
    i = int(payload["i"])
    def ch(bl): bl[i] = {**bl[i], "text": str(payload.get("text", "")), **({"name": str(payload["name"]).strip()} if str(payload.get("name", "")).strip() else {})}
    return _changed(request, payload, imr, ch)

async def _h_topool(request, payload, imr):
    """A block written here saved to the library as a context, the entry then naming it (its group and order kept)."""
    i, name = int(payload["i"]), str(payload.get("name", "")).strip() or "written here"
    def ch(bl):
        oid = _free("context", name)
        C.AV.lib.save("context", {"id": oid, "name": name, "about": bl[i].get("about", ""), "text": str(payload.get("text") or bl[i]["text"]), "tags": []})
        bl[i] = {k: v for k, v in {**bl[i], "kind": "context", "id": oid}.items() if k not in ("text", "name", "about")}
    return _changed(request, payload, imr, ch, "Put in the pool as a context; here it names that one now.")

async def _h_keep(request, payload, imr):
    """This conversation's blocks saved as a new library assembly (a free id beside a used one: nothing is overwritten)."""
    t, name = C._talk(C._user(request), payload["cid"]), str(payload.get("name", "")).strip()
    if not name: return _redraw(request, payload, imr, t, "An assembly needs a name.", True)
    oid = _free("assembly", name)
    C.AV.lib.save("assembly", {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "blocks": list((t.get("inputs") or {}).get("blocks") or []), "fill": dict((t.get("inputs") or {}).get("fill") or {}), "tags": _tags(payload.get("tags"))})
    return _redraw(request, payload, imr, t, f"Kept as assembly {oid}: add it wherever blocks are chosen.")

async def _h_fill(request, payload, imr):
    """Values for {{keys}}: the identity's own (a portal admin, where only its blocks are shown) or the conversation's."""
    user = C._user(request)
    t = C._talk(user, payload["cid"])
    vals = {k.strip(): v.strip() for k, _, v in (ln.partition("=") for ln in str(payload.get("fill", "")).splitlines()) if k.strip() and _}
    if payload.get("only") == "own" and (i := _ident(payload["face"])):
        if not C._admin(request): return _redraw(request, payload, imr, t, "Only a portal admin changes an identity's own values.", True)
        C.AV.lib.save("identity", {**{k: v for k, v in i.items() if k not in ("modified", "by")}, "fill": vals}, by=user)
        return _redraw(request, payload, imr, t)
    t = {**t, "inputs": {**(t.get("inputs") or {}), "fill": vals}}
    C._talk_save(user, t)
    return _redraw(request, payload, imr, t)
