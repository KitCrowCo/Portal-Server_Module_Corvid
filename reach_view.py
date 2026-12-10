"""reach_view.py - what each AI account may reach (Aviary's reach.py), and what each AI member (library kind agent) may reach of its account's.
Supports priority_max (-1 background, 0 normal, 1 interactive) and most=0 (uncapped) without falsy-coalescing 0."""

C = None
PRIO_OPTS = (("-1", "background (-1: yields to interactive household users)"), ("0", "normal (0)"), ("1", "interactive (1)"))

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_reach_pick": [_h_pick], "corvid_reach_save": [_h_save], "corvid_member_pick": [_h_member_pick], "corvid_member_save": [_h_member_save]})

def R(): return C.ENV["tools"]["aviary"].reach

def _accounts() -> list:
    return sorted({R().PRIMARY, *(i["account"] for i in C.AV.lib.list("identity") if i.get("account")), *(n for n, a in C.ENV["services"]["scope"]["accounts"]().items() if a.get("kind") == "ai")})

async def p_reach(c) -> str:
    if c.spec.get("of") == "agents": return f"""<div id="cv-member">{_member_body(c.request, c.face["id"], "")}</div>"""
    return f"""<div id="cv-reach">{_body(c.request, c.face["id"], _fixed(c.face) or R().PRIMARY)}</div>"""

def _fixed(face: dict) -> str:
    i = C._identity(next((sp for lay in (face.get("views") or [face]) for region in ("main", "right", "left") for sp in lay.get(region, []) if sp["panel"] in ("conversation", "stream")), {}))
    return (i.get("account") or R().PRIMARY) if i else ""

def _parts(one) -> str:
    r = R()
    return "".join(f"""<div class="sec"><b>{C._esc(title)}</b>{C._dim(C._esc(about))}{"".join(one(cat, spec) for cat, spec in r.CATEGORIES.items() if spec["part"] == part)}</div>""" for part, (title, about) in r.PARTS.items())

def _limit_field(pre: str, k: str, val) -> str:
    if k == "priority_max":
        opts = "".join(f"""<option value="{v}"{" selected" if str(val) == v else ""}>{C._esc(lbl)}</option>""" for v, lbl in PRIO_OPTS)
        return f"""<label class="row">priority ceiling <select name="{pre}_{k}" class="module-select">{opts}</select></label>"""
    hint = " <span class='cv-dim'>(0 = uncapped)</span>" if k == "most" else ""
    return f"""<label class="row">{C._esc(k)} <input type="number" min="0" name="{pre}_{k}" value="{val}" class="module-select">{hint}</label>"""

def _section(cat: str, spec: dict, s: dict, eff: dict, all_: list) -> str:
    have, pre = eff.get(spec["cfg"]), f"c_{cat}"
    flip = """onchange="this.closest('details').querySelectorAll('input[type=checkbox]').forEach(c => c.checked = this.value == 'open')" """
    how = f"""<label class="row"><select name="{pre}_how" class="module-select" {flip}><option value="open"{" selected" if s["how"] == "open" else ""}>open: everything, and what is added later (untick to leave out)</option><option value="closed"{" selected" if s["how"] == "closed" else ""}>closed: only what is ticked (what is added later stays out)</option></select></label>"""
    if all_:
        ticked, groups = set(have or []), {}
        proj_native = (cat == "tools" and bool(eff.get("projects")))
        for i, label, g in all_:
            is_native_proj = proj_native and i.startswith("project_")
            if is_native_proj:
                groups.setdefault(g, []).append(f"""<div class="row cv-dim"><span class="chip cv-ok">via Projects</span> {C._esc(label)} <span class="mono">{C._esc(i)}</span></div>""")
            else:
                groups.setdefault(g, []).append(f"""<label class="row"><input type="checkbox" name="{pre}_in" value="{C._esc(i)}"{" checked" if i in ticked else ""}> {C._esc(label)} <span class="cv-dim mono">{C._esc(i)}</span></label>""")
        def _grp_html(g, rows):
            if proj_native and all(x[0].startswith("project_") for x in all_ if x[2] == g):
                return f"""<details><summary><span class="chip cv-ok">native</span> {C._esc(g)} ({len(rows)} provided via Projects reach below)</summary>{C._dim("Provided natively under this account's own user mask when Projects is open (duplicate standalone pipelines are suppressed automatically).")}{"".join(rows)}</details>"""
            whole = f"""<input type="checkbox" title="all of this group" onclick="this.closest('details').querySelectorAll('input[name={pre}_in]').forEach(c => c.checked = this.checked)"{" checked" if all(x[0] in ticked for x in all_ if x[2] == g) else ""}>"""
            return f"""<details{" open" if len(groups) == 1 else ""}><summary>{whole} {C._esc(g or "all")} ({sum(1 for x in all_ if x[2] == g and x[0] in ticked)} of {len(rows)})</summary>{"".join(rows)}</details>"""
        body = "".join(_grp_html(g, rows) for g, rows in sorted(groups.items()))
    elif cat in R().LIMITS:
        body = "".join(_limit_field(pre, k, s.get(k) if s.get(k) is not None else v) for k, v in R().LIMITS[cat].items())
    elif cat == "projects":
        body = f"""<label class="row">only these (slugs, when closed) <input name="{pre}_only" value="{C._esc(", ".join(s.get("only") or []))}" class="grow module-select"></label>"""
    else: body = ""
    proj_native = (cat == "tools" and bool(eff.get("projects")))
    shown_all = [x for x in all_ if not (proj_native and x[0].startswith("project_"))] if all_ else []
    n = f"""{sum(1 for x in shown_all if x[0] in (have or []))} of {len(shown_all)}""" if all_ else "yes" if have else "no"
    return f"""<details class="sec"><summary><b>{C._esc(spec["label"])}</b> <span class="chip {"cv-ok" if have else "cv-bad"}">{n}</span> <span class="cv-dim">{s["how"]}</span></summary>{C._dim(C._esc(spec["about"]))}{how}{body}</details>"""

def _body(request, face: str, acct: str) -> str:
    av, r = C.AV, R()
    rec, eff = r.record(av, acct), r.effective(av, acct)
    pick = "".join(f"""<option value="{C._esc(a)}"{" selected" if a == acct else ""}>{C._esc(a)}{" (the portal's AI account)" if a == r.PRIMARY else ""}</option>""" for a in _accounts())
    secs = _parts(lambda cat, spec: _section(cat, spec, r.setting(rec, cat), eff, r.items(av, cat)))
    saved = C._dim("Not saved yet: shown as it starts.") if not (av.data / "reach" / f"{acct}.json").is_file() else ""
    save = C._btn("Save", "reach_save", face=face, acct=acct, include="#cv-reach-f") if C._admin(request) else C._dim("Only a portal admin changes what AI may reach.")
    who = f"""<b class="mono">{C._esc(acct)}</b><span class="cv-dim"> (its account: changed in Who it is)</span>""" if _fixed(C.AV.lib.get("face", face)) else f"""<select name="acct" class="module-select" {C._act("reach_pick", face=face)} hx-trigger="change">{pick}</select>"""
    ident_match = next((i for i in av.lib.list("identity") if (i.get("account") or r.PRIMARY) == acct), {})
    rfill = C.STEPS.reach_fill(av, acct, ident_match) if hasattr(C, "STEPS") and hasattr(C.STEPS, "reach_fill") else {}
    fill_rows = "".join(f"""<tr><td class="mono">{{{{{C._esc(k)}}}}}</td><td class="cv-dim pre-wrap">{C._esc(v)}</td></tr>""" for k, v in rfill.items() if k != "reach_summary")
    fill_box = f"""<details class="sec"><summary><b>Template keys ({{{{Key}}}}) auto-filled for {C._esc(acct)}</b></summary>{C._dim("Use these placeholders inside System Prompt / Architecture blocks so one shared template adapts automatically to each identity's Reach. Explicit block/identity fill values override these defaults.")}<table class="cv-tbl" style="width:100%"><tr><th>Placeholder</th><th>Current Value</th></tr>{fill_rows}</table></details>""" if fill_rows else ""
    return f"""<form id="cv-reach-f" onsubmit="return false"><div class="row">{who}<span class="grow"></span>{save}</div>{C._dim("Each part is open (everything of it, including what is added later, less what you untick) or closed (only what you tick). Narrowing happens after this.")}{saved}{secs}{fill_box}</form>"""

ADVANCED = (("rounds", "Most rounds", 40, "one round is one answer with the tool uses it asks for"), ("num_ctx", "Context window (tokens)", 32768, "how much it holds at once"), ("reply_tokens", "Longest reply (tokens, 0: the machine's own)", 0, ""))

def _member_body(request, face: str, aid: str) -> str:
    av, r = C.AV, R()
    pr = av.lib.get("agent", aid) if aid and av.lib.has("agent", aid) else {"id": "", "reach": {"*": "closed"}}
    acct = pr.get("account") or r.PRIMARY
    have, mask = r.effective(av, acct), pr.get("reach")
    eff = r.masked(av, have, mask) if mask is not None else r.grants_as_reach(pr)
    pick = "".join(f"""<option value="{C._esc(m["id"])}"{" selected" if m["id"] == aid else ""}>{C._esc(m.get("name") or m["id"])}</option>""" for m in av.lib.list("agent"))
    accts = "".join(f"""<option value="{C._esc(a)}"{" selected" if a == acct else ""}>{C._esc(a)}</option>""" for a in _accounts())
    secs = _parts(lambda cat, spec: _section(cat, spec, r.setting(mask or {"*": "closed"}, cat), eff, [x for x in r.items(av, cat) if x[0] in (have.get(spec["cfg"]) or [])]))
    old = C._note("This member still has its older grant fields and no mask: saving here gives it a mask.") if aid and mask is None else ""
    adv = "".join(f"""<label class="row">{C._esc(label)} <input type="number" min="0" name="a_{k}" value="{C._esc(pr.get(k, d))}" class="module-select"><span class="cv-dim">{C._esc(hint)}</span></label>""" for k, label, d, hint in ADVANCED)
    who = f"""<label class="row">Name <input name="name" value="{C._esc(pr.get("name", ""))}" class="grow module-select" placeholder="e.g. Poser"></label><label class="row">What it is for <input name="about" value="{C._esc(pr.get("about", ""))}" class="grow module-select"></label><label class="row">Works for (people, comma separated; * everyone) <input name="users" value="{C._esc(", ".join(pr.get("users") or []))}" class="grow module-select"></label><label class="row">Under the account <select name="account" class="module-select">{accts}</select><span class="cv-dim">it never reaches more than this account</span></label><label>Standing instructions<textarea name="system" class="cm-input" rows="4" style="width:100%">{C._esc(pr.get("system", ""))}</textarea></label>"""
    save = C._btn("Save", "member_save", face=face, aid=aid, include="#cv-member-f") if C._admin(request) else C._dim("Only a portal admin changes AI members.")
    return f"""<form id="cv-member-f" onsubmit="return false"><div class="row"><select name="aid" class="module-select" {C._act("member_pick", face=face)} hx-trigger="change"><option value=""{" selected" if not aid else ""}>(a new member)</option>{pick}</select><span class="grow"></span>{save}</div>{old}<details class="sec" open><summary><b>Who it is</b></summary>{who}</details>{secs}<details class="sec"><summary><b>Advanced</b></summary>{adv}</details></form>"""

def _int_or(val, default):
    return int(val) if val not in (None, "") else default

def _reach_from(payload: dict, all_of, numbers: bool = True) -> dict:
    r, rec = R(), {}
    ticked = lambda cat: set(v if isinstance(v := payload.get(f"c_{cat}_in", []), list) else [v])
    for cat in r.CATEGORIES:
        how, all_ = payload.get(f"c_{cat}_how", "closed"), all_of(cat)
        s = {"how": how}
        if all_:
            skip_proj = (cat == "tools" and (payload.get("c_projects_how") == "open" or bool(str(payload.get("c_projects_only", "")).strip())))
            s["except" if how == "open" else "only"] = sorted(i for i, _, _ in all_ if not (skip_proj and i.startswith("project_")) and ((i not in ticked(cat)) == (how == "open")))
        if cat in r.LIMITS and numbers: s.update({k: _int_or(payload.get(f"c_{cat}_{k}"), v) for k, v in r.LIMITS[cat].items()})
        if cat == "projects" and how == "closed": s["only"] = [x.strip() for x in str(payload.get(f"c_{cat}_only", "")).split(",") if x.strip()]
        rec[cat] = s
    return rec

async def _h_pick(request, payload, imr): return imr.oob(_body(request, payload["face"], payload["acct"]), "cv-reach")

async def _h_save(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes what AI may reach.", True), "cv-msg")
    av, r, acct = C.AV, R(), payload["acct"]
    r.save(av, acct, {"*": r.record(av, acct).get("*", "closed"), **_reach_from(payload, lambda cat: r.items(av, cat))})
    C._changed(imr, "tessa:core_kv", "tessa:status")
    return imr.oob(C._note(f"Saved what {acct} may reach. Core KV hash updated; turns and tasks from now on use the new scope.") + _body(request, payload["face"], acct), "cv-reach")

async def _h_member_pick(request, payload, imr): return imr.oob(_member_body(request, payload["face"], payload.get("aid", "")), "cv-member")

async def _h_member_save(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes AI members.", True), "cv-msg")
    av, r = C.AV, R()
    aid = payload.get("aid") or C._elid(str(payload.get("name") or "").strip().lower())
    if not aid: return imr.oob(C._note("A new member needs a name.", True) + _member_body(request, payload["face"], ""), "cv-member")
    if not payload.get("aid") and av.lib.has("agent", aid): return imr.oob(C._note(f"There is already a member {aid}: pick it to change it, or give this one another name.", True) + _member_body(request, payload["face"], ""), "cv-member")
    pr, have = av.lib.get("agent", aid) if av.lib.has("agent", aid) else {"id": aid}, r.effective(av, payload.get("account") or r.PRIMARY)
    pr.update({k: str(payload.get(k, "")).strip() for k in ("name", "about", "system", "account")}, users=[x.strip() for x in str(payload.get("users", "")).split(",") if x.strip()], reach={"*": "closed", **_reach_from(payload, lambda cat: [x for x in r.items(av, cat) if x[0] in (have.get(r.CATEGORIES[cat]["cfg"]) or [])])}, **{k: _int_or(payload.get(f"a_{k}"), d) for k, _, d, _ in ADVANCED})
    av.lib.save("agent", pr)
    return imr.oob(C._note(f"Saved {pr.get('name') or aid}. Its next runs use this.") + _member_body(request, payload["face"], aid), "cv-member")

