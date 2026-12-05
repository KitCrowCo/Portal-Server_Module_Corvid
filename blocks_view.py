"""blocks_view.py - context blocks (System prompt, Opening, On hand) with optional per-panel group filtering (`spec["groups"]`), clean 1-based integer ordering with Up/Down buttons, and in-place editing of both inline and saved pool blocks."""

C = None
KINDS = (("context", "context"), ("prompt", "prompt"), ("skill", "skill"))
PICK = (*KINDS, ("assembly", "assembly"))
GROUPS = ("system", "start", "known")

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_blocks_{n}": [fn] for n, fn in (("add", _h_add), ("set", _h_set), ("move", _h_move), ("remove", _h_remove), ("new", _h_new), ("text", _h_text), ("pool_save", _h_pool_save), ("topool", _h_topool), ("keep", _h_keep), ("fill", _h_fill))})

def LV() -> dict: return C.ENV["tools"]["aviary"].steps.LEVELS
def _title(lv: str) -> tuple: return tuple(x.strip() for x in LV().get(lv, lv).partition(":")[::2])

# --- Sets ---

def _ident(face: str) -> dict: return C._identity(C._conv_spec(C.AV.lib.get("face", face))) if C.AV.lib.has("face", face) else {}
def _list(face: str, t: dict, where: str) -> list: return list((_ident(face) if where == "own" else (t.get("inputs") or {})).get("blocks") or [])

def _migrated(user: str, t: dict) -> dict:
    if not str((t.get("inputs") or {}).get("system") or "").strip(): return t
    i = t["inputs"]
    t = {**t, "inputs": {**i, "system": "", "blocks": [{"text": str(i["system"]), "name": "Written for this conversation", "level": "system", "order": 1}, *(i.get("blocks") or [])]}}
    C._talk_save(user, t)
    return t

def for_turn(conv: dict, params: dict, inputs: dict) -> dict:
    if "blocks" not in params: return inputs
    i = C._identity(conv)
    older = [*([{"kind": "prompt", "id": inputs["prompt"]}] if inputs.get("prompt") and "prompt" not in params else []), *({"kind": "context", "id": c} for c in (inputs.get("contexts") or [] if "contexts" not in params else [])), *([{"text": str(inputs["system"]), "name": "Written instructions"}] if str(inputs.get("system") or "").strip() else [])]
    placed = [*({**b, "order": float(b.get("order") or 0) - 2000} for b in i.get("blocks") or []), *({**b, "level": "system", "order": n - 1000} for n, b in enumerate(older)), *(inputs.get("blocks") or [])]
    return {**{k: v for k, v in inputs.items() if not (k in ("prompt", "contexts") and k not in params)}, "blocks": placed, **({"system": ""} if "system" in params else {}), **({"fill": {**(i.get("fill") or {}), **(inputs.get("fill") or {})}} if "fill" in params else {})}

# --- Panel ---

async def p_blocks(c) -> str:
    """Panel spec: `only` ("own" | "use" | ""), `groups` (optional list e.g. ["known"] to show only relevant groups in a view)."""
    t, only, grps = _migrated(C._user(c.request), C._current(c.request, c.face, c.tab)), c.spec.get("only", ""), list(c.spec.get("groups") or [])
    return f"""<div id="{_did(only)}">{_body(c.face["id"], t, only, grps)}</div>"""

def _did(only: str) -> str: return f"cv-blocks{'-' + only if only else ''}"
def _opt(v: str, label: str, cur: str) -> str: return f"""<option value="{C._esc(v)}"{" selected" if v == cur else ""}>{C._esc(label)}</option>"""
def _sel(name: str, opts, cur: str, **act) -> str:
    on = f"""{C._act(**act)} hx-trigger="change" """ if act else ""
    return f"""<select name="{name}" class="module-select" {on}>{"".join(_opt(v, label, cur) for v, label in opts)}</select>"""

def _pool() -> str:
    lib, by = C.AV.lib, {}
    for k, _ in PICK:
        for o in lib.list(k): [by.setdefault(tg, []).append((f"""{k}:{o["id"]}""", f"""{k}: {o.get("name") or o["id"]}""")) for tg in (o.get("tags") or ["(no tag)"])]
    keys = sorted((x for x in by if x != "(no tag)"), key=str.lower) + (["(no tag)"] if "(no tag)" in by else [])
    return "".join(f"""<optgroup label="{C._esc(tg)}">{"".join(_opt(v, label, "") for v, label in sorted(by[tg], key=lambda x: x[1].lower()))}</optgroup>""" for tg in keys)

def _row(face: str, t: dict, where: str, i: int, pos: int, count: int, b: dict, who: str, only: str = "", grps_csv: str = "", allowed: list = None) -> str:
    lib, ids = C.AV.lib, dict(face=face, cid=t["id"], i=i, where=where, only=only, grps=grps_csv)
    group_list = allowed if allowed else (*GROUPS, *([b["level"]] if b.get("level") and b["level"] not in GROUPS else []))
    groups = [(g, _title(g)[0]) for g in group_list]
    if "text" in b:
        what = f"""<b>{C._esc(b.get("name") or "written here")}</b> <span class="cv-dim">(written here)</span><details><summary class="cv-dim">its text</summary><form id="cv-bt-{where}-{i}" onsubmit="return false"><textarea name="text" class="cm-input" rows="5" style="width:100%">{C._esc(b["text"])}</textarea><div class="row"><input name="name" class="grow module-select" value="{C._esc(b.get("name", ""))}" placeholder="name">{C._btn("Save", "blocks_text", include=f"#cv-bt-{where}-{i}", **ids)}{C._btn("Put it in the pool too", "blocks_topool", include=f"#cv-bt-{where}-{i}", title="Saved to the library as a context", **ids)}</div></form></details>"""
    else:
        kind = b.get("kind", "context")
        o = lib.get(kind, b["id"]) if lib.has(kind, b["id"]) else {}
        inner = f""" <span class="cv-dim">({len(o.get("blocks") or [])} blocks: {C._esc(", ".join(x.get("id") or x.get("name") or "written" for x in o.get("blocks") or []))})</span>""" if o and kind == "assembly" else ""
        tags = f""" <span class="cv-dim">{C._esc(" ".join("#" + x for x in o.get("tags") or []))}</span>""" if o.get("tags") else ""
        edit_pool = f"""<details><summary class="cv-dim">its text</summary><form id="cv-bp-{where}-{i}" onsubmit="return false"><textarea name="text" class="cm-input" rows="6" style="width:100%">{C._esc(o.get("text", ""))}</textarea><div class="row"><input name="name" class="grow module-select" value="{C._esc(o.get("name", ""))}" placeholder="name">{C._btn("Save to pool", "blocks_pool_save", include=f"#cv-bp-{where}-{i}", kind=kind, oid=b["id"], title="Saves a new version of this block in the pool (keeps earlier version)", **ids)}</div></form></details>""" if o and kind != "assembly" else ""
        what = f"""<b>{C._esc(o.get("name") or b["id"])}</b> <span class="cv-dim">{C._esc(kind)}</span>{tags}{inner}{edit_pool}""" + ("" if o else """ <span class="chip cv-bad">not in the pool: a turn stops until it is removed or made again</span>""")
    up = C._btn("&#x25B2;", "blocks_move", "ui-btn cv-small", dir="-1", title="Move up", **ids) if pos > 0 else ""
    dn = C._btn("&#x25BC;", "blocks_move", "ui-btn cv-small", dir="1", title="Move down", **ids) if pos < count - 1 else ""
    order_cell = f"""<div class="row" style="flex-wrap:nowrap;gap:.2rem"><span class="cv-dim">{pos + 1}</span>{up}{dn}</div>"""
    grp_cell = f"""<td>{_sel("level", groups, b.get("level", "system"), t="blocks_set", **ids)}</td>""" if len(groups) > 1 else ""
    return f"""<tr><td class="cv-dim">{C._esc(who)}</td><td>{what}</td><td>{order_cell}</td>{grp_cell}<td>{C._btn("&#x2715;", "blocks_remove", "ui-btn cv-small", title="Take it out of this set (a pool entry stays in the library)", **ids)}</td></tr>"""

def _sets(face: str, only: str) -> list:
    i = _ident(face)
    return [(w, who) for w, who in ((("own", f"""{i.get("name") or "its"}'s own"""),) if i else ()) + (("use", "this conversation"),) if not only or w == only]

def _ordered(bl: list, lv: str) -> list:
    return sorted(((n, b) for n, b in enumerate(bl) if b.get("level", "system") == lv), key=lambda x: (float(x[1].get("order") or 0), x[0]))

def _group(face: str, t: dict, lv: str, only: str = "", grps: list = None) -> str:
    i, sets, grps_csv = _ident(face), _sets(face, only), ",".join(grps or [])
    rows = ""
    for w, who in sets:
        items = _ordered(_list(face, t, w), lv)
        for pos, (n, b) in enumerate(items):
            rows += _row(face, t, w, n, pos, len(items), b, who, only, grps_csv, grps)
    to = f"""<input type="hidden" name="where" value="{only or "use"}">""" if only or not i else _sel("where", [("own", f"""its own (every use of {i.get("name") or "it"})"""), ("use", "this conversation only")], "own" if lv == "system" else "use")
    fid = f"{_did(only)}-{lv}"
    add = f"""<form id="{fid}-add" class="row" onsubmit="return false"><select name="pick" class="module-select grow">{_pool()}</select>{to}<input type="hidden" name="level" value="{lv}">{C._btn("Add", "blocks_add", face=face, cid=t["id"], only=only, grps=grps_csv, include=f"#{fid}-add")}</form>"""
    kinds = _sel("kind", KINDS, "context")
    new = f"""<details><summary class="cv-dim">Write one here</summary><form id="{fid}-new" onsubmit="return false"><div class="row"><input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)"><input name="tags" class="module-select" placeholder="tags, space between">{to}</div><textarea name="text" class="cm-input" rows="5" style="width:100%" placeholder="the text ({{{{Key}}}} for a value filled per use)"></textarea><div class="row"><label class="cv-dim"><input type="checkbox" name="pool" value="1"> also keep it in the pool as a</label>{kinds}<input type="hidden" name="level" value="{lv}"><span class="grow"></span>{C._btn("Add", "blocks_new", face=face, cid=t["id"], only=only, grps=grps_csv, include=f"#{fid}-new")}</div></form></details>"""
    title, about = _title(lv)
    grp_th = "<th>group</th>" if not grps or len(grps) > 1 else ""
    table = f"""<table class="cv-tbl"><tr><th></th><th>block</th><th>order</th>{grp_th}<th></th></tr>{rows}</table>""" if rows else C._dim("none")
    return f"""<div class="sec"><b>{C._esc(title)}</b>{C._dim(C._esc(about))}{table}{add}{new}</div>"""

def _body(face: str, t: dict, only: str = "", grps: list = None) -> str:
    i, grps = _ident(face), [g for g in (grps or []) if g]
    used = {b.get("level", "system") for w, _ in _sets(face, only) for b in _list(face, t, w)}
    levels = grps if grps else (*GROUPS, *(x for x in LV() if x not in GROUPS and x in used))
    who = "" if only == "use" else f""" {C._esc(i.get("name") or "Its")}'s own blocks are kept in the identity and placed first in every use of it{"" if only else "; this conversation's come after them"}.""" if i else ""
    head = C._dim(f"""Everything given to the model besides the conversation is a context block: from the pool (the library, by tag) or written here.{who}""")
    shown = [b for w, _ in _sets(face, only) for b in _list(face, t, w) if not grps or b.get("level", "system") in grps]
    keep = "" if only == "own" or grps else _keep_form(face, t, _list(face, t, "use"))
    return f"""{head}{"".join(_group(face, t, lv, only, grps) for lv in levels)}<div class="sec"><b>Arranging</b>{_fill_form(face, t, shown, only, grps)}{keep}</div>"""

def _keep_form(face: str, t: dict, have: list) -> str:
    if not have: return ""
    return f"""<details><summary class="cv-dim">Keep this conversation's blocks as an assembly (to use whole elsewhere)</summary><form id="cv-blocks-keep" class="row" onsubmit="return false"><input name="name" class="grow module-select" placeholder="name"><input name="about" class="grow module-select" placeholder="what it is for (one line)"><input name="tags" class="module-select" placeholder="tags">{C._btn("Keep", "blocks_keep", face=face, cid=t["id"], include="#cv-blocks-keep")}</form></details>"""

def _fill_form(face: str, t: dict, have: list, only: str = "", grps: list = None) -> str:
    lib, steps = C.AV.lib, C.ENV["tools"]["aviary"].steps
    vals = (_ident(face).get("fill") if only == "own" else (t.get("inputs") or {}).get("fill")) or {}
    try: placed = steps.expand(lib, have, {**(_ident(face).get("fill") or {}), **vals})
    except ValueError: placed = []
    text = lambda b: str(b["text"]) if "text" in b else str(lib.get(b.get("kind", "context"), b["id"]).get("text", "")) if lib.has(b.get("kind", "context"), b["id"]) else ""
    open_keys = sorted({k for b in placed for k in steps.FILL.findall(text(b)) if k not in (b.get("fill") or {})})
    lines = "\n".join(f"{k} = {v}" for k, v in vals.items())
    return f"""<details{" open" if open_keys else ""}><summary class="cv-dim">Values for {{{{keys}}}} in these blocks{": " + C._esc(", ".join(open_keys)) + " have none" if open_keys else ""}</summary><form id="{_did(only)}-fill" onsubmit="return false"><textarea name="fill" class="cm-input mono" rows="4" style="width:100%" placeholder="Name = Tessa">{C._esc(lines)}</textarea><div class="row"><span class="grow"></span>{C._btn("Set", "blocks_fill", face=face, cid=t["id"], only=only, grps=",".join(grps or []), include=f"#{_did(only)}-fill")}</div></form></details>"""

# --- Intents ---

def _renumber(bl: list, lv: str):
    for pos, (idx, _) in enumerate(_ordered(bl, lv), 1):
        bl[idx] = {**bl[idx], "order": pos}

def _save(request, payload, change) -> dict:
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

def _grps(payload: dict) -> list: return [x for x in str(payload.get("grps") or "").split(",") if x]

def _redraw(request, payload, imr, t: dict = None, said: str = "", bad: bool = False):
    only = payload.get("only", "")
    return imr.oob((C._note(said, bad) if said else "") + _body(payload["face"], t or C._talk(C._user(request), payload["cid"]), only, _grps(payload)), _did(only))

def _changed(request, payload, imr, change, said: str = ""):
    try: t = _save(request, payload, change)
    except PermissionError as e: return _redraw(request, payload, imr, None, str(e), True)
    return _redraw(request, payload, imr, t, said)

def _end(bl: list, lv: str) -> int: return max((int(round(float(b.get("order") or 0))) for b in bl if b.get("level", "system") == lv), default=0) + 1
def _tags(v) -> list: return [x.lstrip("#") for x in str(v or "").replace(",", " ").split() if x.strip("#")]
def _free(kind: str, name: str) -> str:
    base = C._elid(name.lower())
    return next(x for x in (base, *(f"{base}-{n}" for n in range(2, 1000))) if not C.AV.lib.has(kind, x))

async def _h_add(request, payload, imr):
    kind, _, oid = str(payload.get("pick", "")).partition(":")
    lv = payload.get("level", "system")
    def ch(bl):
        if oid: bl.append({"kind": kind, "id": oid, "level": lv, "order": _end(bl, lv)}); _renumber(bl, lv)
    return _changed(request, payload, imr, ch)

async def _h_set(request, payload, imr):
    i = int(payload["i"])
    def ch(bl):
        old_lv = bl[i].get("level", "system")
        new_lv = payload.get("level") or old_lv
        if new_lv != old_lv:
            bl[i] = {**bl[i], "level": new_lv, "order": _end(bl, new_lv)}
            _renumber(bl, old_lv); _renumber(bl, new_lv)
        elif str(payload.get("order", "")).strip():
            bl[i] = {**bl[i], "order": int(round(float(payload["order"])))}
            _renumber(bl, old_lv)
    return _changed(request, payload, imr, ch)

async def _h_move(request, payload, imr):
    i, step = int(payload["i"]), int(payload.get("dir") or 0)
    def ch(bl):
        lv = bl[i].get("level", "system")
        items = _ordered(bl, lv)
        pos = next((p for p, (idx, _) in enumerate(items) if idx == i), None)
        if pos is None or not (0 <= pos + step < len(items)): return
        idxs = [idx for idx, _ in items]
        idxs[pos], idxs[pos + step] = idxs[pos + step], idxs[pos]
        for new_order, idx in enumerate(idxs, 1): bl[idx] = {**bl[idx], "order": new_order}
    return _changed(request, payload, imr, ch)

async def _h_remove(request, payload, imr):
    i = int(payload["i"])
    def ch(bl):
        lv = bl[i].get("level", "system")
        bl.pop(i); _renumber(bl, lv)
    return _changed(request, payload, imr, ch)

async def _h_new(request, payload, imr):
    name, text, lv = str(payload.get("name", "")).strip(), str(payload.get("text", "")), payload.get("level", "system")
    if not text.strip(): return _redraw(request, payload, imr, None, "A block needs a text.", True)
    if not payload.get("pool"):
        def ch(bl): bl.append({"text": text, "name": name or "written here", "about": str(payload.get("about", "")).strip(), "level": lv, "order": _end(bl, lv)}); _renumber(bl, lv)
        return _changed(request, payload, imr, ch)
    if not name: return imr.oob(C._note("A block kept in the pool needs a name.", True), "cv-msg")
    kind = payload.get("kind", "context")
    oid = _free(kind, name)
    C.AV.lib.save(kind, {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "text": text, "tags": _tags(payload.get("tags"))})
    def ch(bl): bl.append({"kind": kind, "id": oid, "level": lv, "order": _end(bl, lv)}); _renumber(bl, lv)
    return _changed(request, payload, imr, ch, f"Kept {kind} {oid} in the pool and added it.")

async def _h_text(request, payload, imr):
    i = int(payload["i"])
    def ch(bl): bl[i] = {**bl[i], "text": str(payload.get("text", "")), **({"name": str(payload["name"]).strip()} if str(payload.get("name", "")).strip() else {})}
    return _changed(request, payload, imr, ch)

async def _h_pool_save(request, payload, imr):
    if not C._admin(request): return _redraw(request, payload, imr, None, "Only a portal admin edits pool blocks.", True)
    kind, oid = payload.get("kind", "context"), payload["oid"]
    if not C.AV.lib.has(kind, oid): return _redraw(request, payload, imr, None, f"{kind} {oid} is no longer in the pool.", True)
    old = C.AV.lib.get(kind, oid)
    C.AV.lib.save(kind, {**{k: v for k, v in old.items() if k not in ("modified", "by")}, "name": str(payload.get("name") or old.get("name") or oid).strip(), "text": str(payload.get("text", ""))}, by=C._user(request))
    return _redraw(request, payload, imr, None, f"Saved {kind} {oid} in the pool.")

async def _h_topool(request, payload, imr):
    i, name = int(payload["i"]), str(payload.get("name", "")).strip() or "written here"
    def ch(bl):
        oid = _free("context", name)
        C.AV.lib.save("context", {"id": oid, "name": name, "about": bl[i].get("about", ""), "text": str(payload.get("text") or bl[i]["text"]), "tags": []})
        bl[i] = {k: v for k, v in {**bl[i], "kind": "context", "id": oid}.items() if k not in ("text", "name", "about")}
    return _changed(request, payload, imr, ch, "Put in the pool as a context; here it names that one now.")

async def _h_keep(request, payload, imr):
    t, name = C._talk(C._user(request), payload["cid"]), str(payload.get("name", "")).strip()
    if not name: return _redraw(request, payload, imr, t, "An assembly needs a name.", True)
    oid = _free("assembly", name)
    C.AV.lib.save("assembly", {"id": oid, "name": name, "about": str(payload.get("about", "")).strip(), "blocks": list((t.get("inputs") or {}).get("blocks") or []), "fill": dict((t.get("inputs") or {}).get("fill") or {}), "tags": _tags(payload.get("tags"))})
    return _redraw(request, payload, imr, t, f"Kept as assembly {oid}: add it wherever blocks are chosen.")

async def _h_fill(request, payload, imr):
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
