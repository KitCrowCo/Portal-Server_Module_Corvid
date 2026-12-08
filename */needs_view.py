"""needs_view.py - what each pipeline needs and what would do it now (decision D-01): placement over everything available is the start; a default or a limit only narrows it.
For every pipeline in the library, each of its roles (the name the pipeline gives one need): the capabilities it needs, what placement would take right now and why (fits as things stand, already running, measured or estimated speed), what else could, and the default or limit set for it, if any.
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""

C = None
NOW_S = 15.0     # a need's placement, for showing, is placed again in the background once this old

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_needs_again": [_h_again], "corvid_need_edit": [_h_edit]})

# --- Placement asked, as it would be for a run started now ---

async def now(pl_id: str, role: str, need: dict, owner: str, profiles: list) -> dict:
    """What placement gives this role, for showing: {"provider", "asset", "will", "running", "speed", "chosen_from", "passed", "default"} or {"error", "default"}, or {"pending": True} before it was ever placed; with "age" and "asking". It is the last placement, kept (Aviary's seen), placed again in the background once older than NOW_S, so no page waits on a machine. A run places for itself, as things stand when it starts. default: the candidates a profile sets for the role ([] = none: placed)."""
    cands = C._cands(role, profiles)
    async def place():
        try: return {**await C.ROLES.place(C.AV.lib, role, need, cands, None, {}, owner), "default": cands}
        except ValueError as e: return {"error": str(e), "default": cands}
    r = C.AV.seen.get(f"""place:{pl_id}:{role}:{owner}:{",".join(profiles)}""", place, NOW_S)
    return {**(r["value"] or {"pending": True, "default": cands}), "age": C.SEEN.age(r), "asking": r["asking"]}

def line(got: dict, key: str = "") -> str:
    """One placement in words: what, where, and why that one."""
    if got.get("pending"): return """<span class="chip">being placed ...</span>"""
    if got.get("error"): return f"""<span class="cv-bad">nothing can do it now</span> <span class="cv-dim">{C._esc(got.get("age", ""))}</span>{C._long(got["error"], label="why", did=f"cv-need-why-{key}" if key else "")}"""   # why, in full, folded under it; with an id, it stays open across redraws
    p = C.AV.lib.get("provider", got["provider"]) if C.AV.lib.has("provider", got["provider"]) else {"name": got["provider"]}
    why = ", ".join(x for x in ("already running" if got.get("running") else "", f"""{got["speed"]:.1f} t/s measured or estimated""" if got.get("speed") else "", f"""{got["fit_count"]} fit, of {len(got.get("chosen_from") or [])} able""" if got.get("chosen_from") else "", "set as the default" if got.get("default") else "placed: no default") if x)
    return f"""<b class="mono">{C._esc(got["asset"])}</b> on {C._esc(p.get("name") or got["provider"])} <span class="cv-dim">({C._esc(why)})</span>{f'<div class="cv-dim">{C._esc(got["will"])}</div>' if got.get("will") else ""}{f'<div class="cv-dim">placed {C._esc(got["age"])}</div>' if got.get("age") not in (None, "now") else ""}"""   # will: what the machine says it would do for it now (load it, make way, wait), from its own plan

def default_text(got: dict) -> str:
    d = got.get("default") or []
    return "; ".join((x.get("asset") or ("any of " + ("everything" if x.get("pool") == "*" else "the pool " + x.get("pool", "?")))) + (" when " + x["when"] if x.get("when") else "") for x in d) if d else "-"

def default_state(got: dict) -> tuple:
    """(chip class, word, why) for a need's default: red - none set; yellow - set, but not ready now (not offered, its machine not reached, it would have to load or wait, or a later line was used); green - set, and what placement takes now is it, ready."""
    if not got.get("default"): return "cv-bad", "no default", "Nothing is set: each run places it over everything that can do it."
    if got.get("pending"): return "", "being checked", ""
    if got.get("error"): return "cv-mid", "set, not ready", got["error"]
    if got.get("passed"): return "cv-mid", "set, not ready", "; ".join(f"""{x["asset"] or "a line"}: {x["why"]}""" for x in got["passed"])
    if got.get("fits") == "yes" or got.get("running"): return "cv-ok", "ready", got.get("will") or "it fits as things stand"
    return "cv-mid", "set, not ready", got.get("will") or str(got.get("fits", ""))

def default_chip(got: dict, key: str = "") -> str:
    k, w, why = default_state(got)
    return f"""<span class="chip {k}" title="{C._esc(why)}">{w}</span>{C._long(why, label="why", did=f"cv-need-dwhy-{key}" if key else "") if k == "cv-mid" else ""}"""   # not ready: why, in full, folded under the chip

# --- Panel ---

SECTIONS = ["Built in", "Yours, in place of a built-in", "Yours"]   # built-in system pipelines first, then overrides, then custom
SECTION_ABOUT = {"Built in": "shipped with Aviary and the modules (system defaults)", "Yours, in place of a built-in": "a copy in your data folder with a built-in's id: it is used instead of the built-in, which may have changed since; Use the built-in brings it back (yours is kept as an earlier version)", "Yours": "custom pipelines made on this portal (your data folder)"}

def _section(pl: dict) -> str:
    if C.AV.lib.origin("pipeline", pl["id"]) != "mine": return SECTIONS[0]
    return SECTIONS[1] if any((root / "pipeline" / f"""{pl["id"]}.json""").exists() for root in C.AV.lib.shipped) else SECTIONS[2]

async def p_needs(c) -> str:
    """Every pipeline's needs and what would do each now, grouped as the library groups pipelines."""
    owner, profiles = C._user(c.request), c.spec.get("profiles") or [c.spec.get("profile", "default")]
    pls = sorted(C.AV.lib.list("pipeline"), key=lambda p: (SECTIONS.index(_section(p)), p.get("group", ""), p.get("name") or p["id"]))
    if not pls: return C._no_pipelines()
    rows = [(pl, r, need) for pl in pls for r, need in (pl.get("roles") or {}).items()]
    got = [await now(pl["id"], r, need, owner, profiles) for pl, r, need in rows]
    def row(pl, r, need, g, first):
        back = C._btn("Use the built-in", "lib_remove", "ui-btn cv-small", face=c.face["id"], kind="pipeline", id=pl["id"], confirm="Use the built-in version again? Yours is kept as an earlier version (Library) and can be brought back.") if first and _section(pl) == SECTIONS[1] and C._admin(c.request) else ""
        name = f"""<td rowspan="{len(pl["roles"])}"><b>{C._esc(pl.get("name") or pl["id"])}</b><br><span class="cv-dim mono">{C._esc(pl["id"])}</span>{back}</td>""" if first else ""
        key = f"""{pl["id"]}-{r}"""
        change = C._btn("Change", "need_edit", "ui-btn cv-small", face=c.face["id"], role=r, profile=profiles[0], title="Set or clear what this need uses first (a model, a pool, or nothing: placed). The default belongs to the need's name, so every pipeline naming it uses it.") if C._admin(c.request) else ""
        return f"""<tr>{name}<td><b>{C._esc(r)}</b><br><span class="cv-dim">{C._esc(need.get("about", ""))}</span></td><td class="mono">{C._esc(", ".join(need.get("needs") or []) or "-")}</td><td>{line(g, key)}</td><td>{default_chip(g, key)} <span class="cv-dim">{C._esc(default_text(g))}</span> {change}</td></tr>"""
    seen, body, group, section = set(), "", None, None
    for (pl, r, need), g in zip(rows, got):
        if _section(pl) != section:
            section, group = _section(pl), None
            body += f"""<tr><td colspan="5" style="padding:0.75rem 0.5rem 0.45rem;border-top:0.18rem solid var(--accent);border-bottom:var(--border-thick) solid var(--border);background:var(--bg_panel);font-size:1.05rem"><b>{C._esc(section)}</b> <span class="cv-dim">{C._esc(SECTION_ABOUT[section])}</span></td></tr>"""
        if pl.get("group", "") != group:
            group = pl.get("group", "")
            body += f"""<tr><th colspan="5">{C._esc(group or "other")}</th></tr>"""
        body += row(pl, r, need, g, pl["id"] not in seen)
        seen.add(pl["id"])
    head = """<tr><th>pipeline</th><th>need (its name there)</th><th>capabilities</th><th>would use now, and why</th><th title="optional: Change sets what the need uses first">default (optional)</th></tr>"""
    top = f"""<div class="row">{C._btn("Ask again", "needs_again", face=c.face["id"], title="Placement is asked again for every need (otherwise at most every 15 s)")}<span class="grow"></span></div><div id="cv-need-edit"></div>"""
    again = C.BESIDE["status_view"]._again(c, 5) if any(g.get("pending") for g in got) else ""   # only while a need has no answer yet does the panel draw itself again (a need being asked again keeps showing its last answer, so the panel stays still to read); open "why" parts keep their state through it
    return f"""<div {again}>{top}{C._dim("Nothing here has to be set. When work starts, each need is placed over everything that can do it, as things stand then: what fits, one already running first, then the faster as measured. A default or limit only narrows that. This is what placement would answer now, for you.")}{C._unreached(await C._offers())}<div class="scroll-pane"><table class="cv-tbl">{head}{body}</table></div></div>"""

async def _h_edit(request, payload, imr):
    """One need's defaults as a form above the table, saved with the profile's other needs left as they are (shelf.py bindings_save)."""
    if payload.get("close"): return imr.oob("", "cv-need-edit")
    if not C._admin(request): return imr.oob(C._note("Only a portal admin sets defaults.", True), "cv-need-edit")
    r, need = payload["role"], C._all_roles()[payload["role"]]
    form = C.SHELF.role_form(r, need, await C._offers(), payload["profile"])
    return imr.oob(f"""<form id="cv-need-f" class="cv-form" onsubmit="return false">{C._dim("Lines in order of preference: the first whose case holds and which fits is used. No line: placed over everything that can do it. Choose (none) on a line to remove it.")}{form}<div class="row"><span class="grow"></span>{C._btn("Cancel", "need_edit", close="1")}{C._btn("Save", "bindings_save", face=payload["face"], profile=payload["profile"], include="#cv-need-f")}</div></form>""", "cv-need-edit")

async def _h_again(request, payload, imr):
    C.PROV.forget()
    C._recheck()   # what every machine offers, and every placement ("place:"), asked again now
    C._changed(imr, "needs", "bindings")
    return imr.oob(C._note("Checking placement again..."), "cv-msg")

