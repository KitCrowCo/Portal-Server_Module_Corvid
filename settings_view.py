"""settings_view.py - setting sets: a window drawn from data (library kind "settings"), not a hand-made menu. A set states its purpose and its areas, each with the fundamentals first, then tuning and advanced; items say where their value lives, where their choices come from and what they depend on. The code here is general:
- the purpose and permission check (check): only the set's own items, only into the stores a set may write, each value inside its type, range and offered choices; a non-admin cannot write a value that is not offered nor an item marked admin;
- catalogues: where choices come from, each entry with facets (filters), variants (a second level) and what choosing it means now;
- building blocks: pick, choice, toggle, number, text, per_language;
- interfaces: the cascading window, and As JSON (export, paste to apply: the same check).
Panel spec: {"panel": "settings", "set": <settings id>}. Design: claude/SETTINGS_APPROACH.md."""

import json, re
from types import SimpleNamespace

C = None
STORES = ("speech", "pin", "input", "pipeline", "window", "identity")   # what a set may write: this conversation's speech settings, its role pins, its own input values, its pipeline; this person's window settings for it; the identity it answers as (an admin only) - nothing else is reachable through a set
NOVALUE = ("panel", "note")   # items that show something and hold no value of their own
LEVELS = (("items", ""), ("tuning", "Tuning"), ("advanced", "Advanced"))
FILTERS: dict = {}   # (user, conversation, item key) -> {facet: value}: the filters a person stacked on a list, kept while the portal runs

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_settings_{n}": [fn] for n, fn in (("set", _h_set), ("filter", _h_filter), ("json", _h_json))})

def M(): return C.BESIDE["media"]

# --- Values: where an item's value lives ---
def _get(ctx, at: str):
    store, _, k = at.partition(".")
    if store == "speech": return M().speech(ctx.conv, ctx.t).get(k)
    if store == "pin": return C._cand_v(p) if (p := (ctx.t.get("pins") or {}).get(k)) else ""
    if store == "input":
        default_v = False if (k == "think" and C.COLLAB.is_stream(ctx.t["id"])) else (_param(ctx, k) or {}).get("default", "")
        return (ctx.t.get("inputs") or {}).get(k, default_v)
    if store == "window": return C.COLLAB.window(ctx.t, ctx.user).get(k)
    if store == "identity": return C._identity(ctx.conv).get(k)
    return C._pipe(ctx.conv, ctx.t)

def _put(t: dict, at: str, v, user: str = "") -> dict:
    """The conversation with one value written where the item says; an empty value removes the conversation's own (the face's or the default holds again). An identity's value is written to the library instead (_put_identity)."""
    store, _, k = at.partition(".")
    empty = v in ("", None, {}, [])
    if store == "speech": return {**t, "speech": {x: y for x, y in {**(t.get("speech") or {}), k: v}.items() if not (x == k and empty)}}
    if store == "pin": return {**t, "pins": {x: y for x, y in {**(t.get("pins") or {}), **({} if empty else {k: C._cand(v)})}.items() if not (x == k and empty)}}
    if store == "input": return {**t, "inputs": {x: y for x, y in {**(t.get("inputs") or {}), k: v}.items() if not (x == k and empty)}}
    if store == "window": return {**t, "window": {**(t.get("window") or {}), user: {x: y for x, y in {**(t.get("window") or {}).get(user, {}), k: v}.items() if not (x == k and empty)}}}
    return {**{x: y for x, y in t.items() if x != "pipeline"}, **({} if empty else {"pipeline": v})}

def _put_identity(ctx, k: str, v, by: str):
    """One field of the identity the conversation answers as, saved as a new version of it in the library (the earlier stays as a version)."""
    i = C._identity(ctx.conv)
    if not i: raise ValueError("this conversation answers as no identity")
    C.AV.lib.save("identity", {**{x: y for x, y in i.items() if x not in ("modified", "by")}, k: v}, by=by)

def _param(ctx, k: str) -> dict: return ((C.AV.lib.get("pipeline", C._pipe(ctx.conv, ctx.t)) if C.AV.lib.has("pipeline", C._pipe(ctx.conv, ctx.t)) else {}).get("params") or {}).get(k)

def _res(ctx, it: dict) -> dict:
    """An item as drawn: one marked "from_param" takes its label, kind, choices and hint from the conversation pipeline's own parameter (one definition, not two); what the item itself says stands above."""
    if not it.get("from_param") or not (p := _param(ctx, it["at"].partition(".")[2])): return it
    ty = "choice" if p.get("pick_from") else "toggle" if p.get("type") == "boolean" else "number" if p.get("type") in ("integer", "number") else "text"
    return {"label": p.get("label") or it["key"], "about": p.get("hint", ""), "type": ty, **({"options": p["pick_from"]} if p.get("pick_from") else {}), **({"step": 1, "min": 0} if p.get("type") == "integer" else {}), **{k: p[k] for k in ("min", "max") if k in p}, **it}

def _items(s: dict) -> list: return [it for a in [*(s.get("areas") or []), {"items": s.get("extras") or []}] for lv, _ in LEVELS for it in a.get(lv) or []]
def _on(it: dict, vals: dict) -> bool: return all(vals.get(k) in (w if isinstance(w, list) else [w]) for k, w in (it.get("when") or {}).items())   # shown and applied only while what it depends on says so

# --- Catalogues: where choices come from ---
ENGINE_OF = {"clone": "F5-TTS", "qwen3": "Qwen3-TTS", "kokoro": "Kokoro", "espeak": "eSpeak", "": "Piper"}
KOKORO_LANG = {"a": "en-US", "b": "en-GB", "e": "es", "f": "fr", "h": "hi", "i": "it", "j": "ja", "p": "pt-BR", "z": "zh"}

def _voice_facts(vid: str) -> dict:
    """What a voice id says of itself: its engine, base name, made here or shipped, and (where its naming tells) sex and language."""
    pre, _, name = vid.partition(":") if ":" in vid else ("", "", vid)
    m = re.match(r"^([a-z])([fm])_", name) if pre == "kokoro" else None
    lang = KOKORO_LANG.get(m.group(1), "") if m else (re.match(r"^([a-z]{2,3}(?:_[A-Z]{2})?)-", name).group(1).replace("_", "-") if pre == "" and re.match(r"^[a-z]{2,3}(?:_[A-Z]{2})?-", name) else name if pre == "espeak" else "")
    return {"engine": ENGINE_OF.get(pre, pre), "base": name, "kind": "made here" if pre in ("clone", "qwen3") else "shipped", "sex": {"f": "female", "m": "male"}.get(m.group(2), "") if m else "", "language": lang}

async def cat_voices(ctx, it) -> list:
    """Voices by how they sound: one entry per name, its variants the engines that make it (Sylus: F5-TTS, Qwen3-TTS), each on the machines that hold it - which machine speaks is decided when it speaks, unless pinned under Tuning."""
    by, order = {}, ctx.set.get("variant_order") or []
    for r in M().voice_rows(ctx.request): by.setdefault(_voice_facts(r["id"])["base"].lower(), {}).setdefault(r["id"], []).append(r)
    rank = lambda vid: order.index(vid.split(":", 1)[0] if ":" in vid else "piper") if (vid.split(":", 1)[0] if ":" in vid else "piper") in order else len(order)
    out = []
    for base, ids in by.items():
        vs = sorted(ids, key=rank)
        f = [_voice_facts(v) for v in vs]
        out.append({"value": vs[0], "label": f[0]["base"], "facets": {"engine": [x["engine"] for x in f], "machine": sorted({r["where"].split(" - ")[0] for v in vs for r in ids[v]}), "kind": [x["kind"] for x in f], "sex": sorted({x["sex"] or "not said" for x in f}), "language": sorted({x["language"] or "not said" for x in f})},
                    "variants": [{"value": v, "label": x["engine"], "says": "on " + ", ".join(f"""{r["where"].split(" - ")[0]} ({r["fresh"]})""" for r in ids[v])} for v, x in zip(vs, f)]})
    return sorted(out, key=lambda e: e["label"].lower())

async def cat_voice_places(ctx, it) -> list:
    v = ctx.vals.get("voice") or ""
    return [{"value": f"""{r["pid"]}|{r["asset"]}""", "label": r["where"], "says": r["fresh"]} for r in M().voice_rows(ctx.request) if r["id"] == v]

def _role_cat(ctx, needs: list, pools: bool = True, all_offers: bool = False) -> list:
    offs = C._offers_now() if (all_offers and C._admin(ctx.request)) else C._mine(ctx.request, C._offers_now())
    return [{"value": v, "label": label} for v, label in C._choices(offs, {"needs": needs}, "", pools)[1:]]

async def cat_recognizers(ctx, it) -> list: return _role_cat(ctx, ["speech_to_text"])
async def cat_models(ctx, it) -> list:
    pl = C.AV.lib.get("pipeline", C._pipe(ctx.conv, ctx.t))
    is_ident = str(it.get("at") or "").startswith("identity.")
    return _role_cat(ctx, ((pl.get("roles") or {}).get(it.get("role", "main")) or {}).get("needs") or ["chat"], all_offers=is_ident)
async def cat_pipelines(ctx, it) -> list: return [{"value": p, "label": C.AV.lib.get("pipeline", p).get("name") or p, "says": C.AV.lib.get("pipeline", p).get("about", "")[:160]} for p in ctx.conv.get("pipelines") or [ctx.conv["pipeline"]] if C.AV.lib.has("pipeline", p)]
async def cat_languages(ctx, it) -> list:
    got = (await M()._heard_info(ctx.face, ctx.user, ctx.conv["hear"], "ears", "stt_languages", C._pins(ctx.conv, ctx.t))).get("languages", []) if ctx.conv.get("hear") else []
    return [{"value": x, "label": f"""{M().LANG_NAMES.get(x, x)} ({x})"""} for x in got or list(M().LANG_NAMES)]
async def cat_wake_words(ctx, it) -> list:
    got = M()._wake_words_offered()
    on = lambda n: sorted({(C.AV.lib.get("provider", pid) if C.AV.lib.has("provider", pid) else {}).get("name") or pid for pid, w in got if w == n})
    return [{"value": n, "label": f"""{M()._spoken(n)} ({n})""", "facets": {"machine": on(n)}, "says": "on " + ", ".join(on(n))} for n in sorted({w for _, w in got})]
async def cat_wake_recognizers(ctx, it) -> list: return [{"value": v, "label": label} for v, label in M()._recognizers("")[1:]]
async def cat_attend(ctx, it) -> list: return [{"value": p["id"], "label": p.get("name") or p["id"]} for p in C.AV.lib.list("pipeline") if any("decide" in (r.get("needs") or []) for r in (p.get("roles") or {}).values())]
async def cat_accounts(ctx, it) -> list: return [{"value": a, "label": a} for a in C.BESIDE["reach_view"]._accounts()]

def _offered(cap: str) -> list: return sorted({x["name"] for o in C._offers_now() for x in o["assets"] if cap in (x.get("capabilities") or [])}, key=str.lower)
async def cat_knowledge(ctx, it) -> list: return [{"value": n, "label": n} for n in _offered("knowledge_query")]
async def cat_loras(ctx, it) -> list: return [{"value": n, "label": n} for n in _offered("lora")]
async def cat_eyes(ctx, it) -> list: return _role_cat(ctx, ["vision"])
async def cat_decide(ctx, it) -> list: return _role_cat(ctx, ["decide"])
async def cat_users(ctx, it) -> list:
    sc = C.ENV["services"]["scope"]
    return [{"value": a, "label": a, "says": "the engine's own AI user" if a == C.BESIDE["reach_view"].R().PRIMARY else ""} for a in sorted(sc["accounts"]()) if "/" not in a and not sc["admin"](a)]   # an AI acts through an account of its own, never a primary user's
async def cat_modes(ctx, it) -> list: return [{"value": m["id"], "label": m.get("name") or m["id"], "says": m.get("about", "")[:200]} for m in C.AV.lib.list("mode")]

async def cat_avatar_providers(ctx, it) -> list: return C.AVATAR.cat_providers()
async def cat_avatar_presets(ctx, it) -> list: return C.AVATAR.cat_presets(ctx.t, ctx.user)
async def cat_avatar_palettes(ctx, it) -> list: return C.AVATAR.cat_palettes(ctx.t, ctx.user)
async def cat_avatar_models(ctx, it) -> list: return C.AVATAR.cat_models(ctx.t, ctx.user)
async def cat_avatar_llm(ctx, it) -> list:
    seen, out = set(), []
    for e in [*_role_cat(ctx, ["decide"]), *_role_cat(ctx, ["chat"])]:
        if e["value"] not in seen:
            seen.add(e["value"]); out.append(e)
    return out

CATALOGUES = {"knowledge": cat_knowledge, "loras": cat_loras, "eyes": cat_eyes, "decide": cat_decide, "users": cat_users, "modes": cat_modes, "voices": cat_voices, "voice_places": cat_voice_places, "recognizers": cat_recognizers, "models": cat_models, "pipelines": cat_pipelines, "languages": cat_languages, "wake_words": cat_wake_words, "wake_recognizers": cat_wake_recognizers, "attend": cat_attend, "accounts": cat_accounts, "avatar_providers": cat_avatar_providers, "avatar_presets": cat_avatar_presets, "avatar_palettes": cat_avatar_palettes, "avatar_models": cat_avatar_models, "avatar_llm": cat_avatar_llm}

def _ids(entries: list) -> set: return {x["value"] for e in entries for x in [e, *(e.get("variants") or [])]}

# --- Check: purpose and permission ---
async def check(ctx, key: str, raw, admin: bool) -> tuple:
    """(value, warning) for one item of the set, or raises ValueError with why. Only the set's own items, written where the item says; each value inside its type and range; a pick inside what its catalogue offers, unless an admin writes it as written (said, not silent)."""
    it = next((_res(ctx, x) for x in _items(ctx.set) if x["key"] == key), None)
    if not it or it.get("type") in NOVALUE: raise ValueError(f"{key} is not a setting of {ctx.set.get('name') or 'this set'}")
    if it["at"].partition(".")[0] not in STORES: raise ValueError(f"""{key} writes to {it["at"]}, which no setting set may""")
    if (it.get("admin") or it["at"].startswith("identity.")) and not admin: raise ValueError(f"""{it["label"]} is set by an admin""")
    ty = it.get("type", "text")
    if ty == "toggle": return (raw if isinstance(raw, bool) else str(raw).lower() in ("1", "true", "on", "yes")), ""
    if ty == "number":
        if raw in ("", None): return None, ""
        n = float(raw)
        if (lo := it.get("min")) is not None and n < lo or (hi := it.get("max")) is not None and n > hi: raise ValueError(f"""{it["label"]}: {n:g} is outside {it.get("min")}-{it.get("max")}""")
        return (int(n) if it.get("step") == 1 else n), ""
    if ty == "choice":
        if str(raw) not in {str(v) for v, _ in it.get("options") or []}: raise ValueError(f"""{it["label"]}: {raw!r} is not one of its choices""")
        return raw, ""
    if ty == "per_language":
        if not isinstance(raw, dict) or any(not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", str(k)) for k in raw): raise ValueError(f"""{it["label"]}: a map of language codes to voices""")
        have = _ids(await CATALOGUES[it["source"]](ctx, it))
        if (off := [v for v in raw.values() if v and v not in have]) and not admin: raise ValueError(f"""{it["label"]}: not offered now: {", ".join(off)}""")
        return {k: v for k, v in raw.items() if v}, (f"""not offered now (kept as written): {", ".join(off)}""" if off else "")
    if ty == "pick":
        if raw in ("", None): return "", ""
        if str(raw) in _ids(await CATALOGUES[it["source"]](ctx, it)): return str(raw), ""
        if admin and it.get("free", True): return str(raw), f"""{raw} is not offered by any machine now: kept as written; it is used once a machine offers it, and until then {it.get("empty") or "the default"} holds"""
        raise ValueError(f"""{it["label"]}: {raw!r} is not offered now""")
    if ty == "lines": return [x.strip() for x in (raw if isinstance(raw, list) else str(raw or "").splitlines()) if str(x).strip()], ""
    if len(str(raw)) > (20000 if ty == "long" else 4000): raise ValueError(f"""{it["label"]}: too long""")
    return str(raw), ""

# --- Panel ---
async def _ctx(request, face: dict, t: dict, sid: str, tab: dict = None) -> SimpleNamespace:
    conv = C._conv_spec(face)
    s = C.AV.lib.get("settings", sid) if C.AV.lib.has("settings", sid) else {}
    ctx = SimpleNamespace(request=request, user=C._user(request), face=face, conv=conv, t=t, set=s, sid=sid, tab=tab or {}, vals={})
    ctx.vals = {it["key"]: _get(ctx, it["at"]) for it in _items(s) if it.get("type") not in NOVALUE}
    return ctx

async def p_settings(c) -> str:
    t, sid = C._current(c.request, c.face, c.tab), c.spec.get("set", "")
    return f"""<div id="{_did(c.face["id"], sid)}">{await _body(await _ctx(c.request, c.face, t, sid, c.tab))}</div>"""

def _did(face: str, sid: str) -> str: return f"""cv-settings-{face}-{re.sub(r"[^A-Za-z0-9_-]", "_", sid)}"""
def _acts(ctx, **kw) -> dict: return dict(face=ctx.face["id"], cid=ctx.t["id"], set=ctx.sid, **kw)   # what every action of a set carries

def _send(ctx, key: str, name: str = "value") -> str: return f"""{C._act("settings_set", **_acts(ctx), key=key)} hx-trigger="change" name="{name}" """

async def _pick(ctx, it: dict) -> str:
    """A choice from a catalogue: stackable filters by facet, the entry, its variant (a second level), and what choosing it means now; an admin may write a value as written."""
    entries, cur = await CATALOGUES[it["source"]](ctx, it), str(ctx.vals.get(it["key"]) or "")
    mine = next((e for e in entries if cur in _ids([e])), None)
    f = FILTERS.get((ctx.user, ctx.t["id"], it["key"]), {})
    shown = [e for e in entries if e is mine or all(v in (e.get("facets") or {}).get(k, []) for k, v in f.items() if v)]   # the chosen entry stays shown whatever the filters
    flt = "".join(f"""<select class="module-select" {C._act("settings_filter", **_acts(ctx), key=it["key"], facet=k)} hx-trigger="change" name="value">{C._options([("", f"any {k}"), *((v, v) for v in sorted({v for e in entries for v in (e.get("facets") or {}).get(k, [])}, key=str.lower))], f.get(k, ""))}</select>""" for k in it.get("facets") or [] if len({v for e in entries for v in (e.get("facets") or {}).get(k, [])}) > 1)
    top = [("", it.get("empty") or "(the default)"), *((cur if e is mine else e["value"], e["label"]) for e in shown), *([(cur, f"{cur} (not offered now)")] if cur and not mine else [])]   # the chosen entry carries the chosen variant, so it shows as chosen; another entry is its first variant (variant_order)
    sel = f"""<select class="module-select" {_send(ctx, it["key"])}>{C._options(top, cur)}</select>"""
    var = f"""<label class="cv-dim">made by <select class="module-select" {_send(ctx, it["key"])}>{C._options([(v["value"], v["label"]) for v in mine["variants"]], cur)}</select></label>""" if it.get("variants") and mine and len(mine.get("variants") or []) > 1 else ""
    says = next((v.get("says", "") for v in (mine or {}).get("variants") or [] if v["value"] == cur), (mine or {}).get("says", ""))
    note = C._dim(C._esc(says)) if says else C._dim(f"""Not offered by any machine now: {C._esc(it.get("empty") or "the default")} holds until one does.""") if cur and not mine else C._dim(f"""{len(shown)} of {len(entries)} shown""") if f and any(f.values()) else ""
    free = f"""<details><summary class="cv-dim">write a value</summary><input class="module-select" {_send(ctx, it["key"])} placeholder="any value: said before it is used"></details>""" if C._admin(ctx.request) and it.get("free", True) else ""
    empty = "" if entries else C._dim(C._esc(it.get("none") or "Nothing offers this now."))
    return f"""<div class="row" style="flex-wrap:wrap">{flt}</div><div class="row" style="flex-wrap:wrap">{sel}{var}</div>{note}{empty}{free}"""

async def _per_language(ctx, it: dict) -> str:
    have, entries = dict(ctx.vals.get(it["key"]) or {}), await CATALOGUES[it["source"]](ctx, it)
    opts = [("", "(its voice)"), *((x["value"], f"""{e["label"]} - {x["label"]}""") for e in entries for x in (e.get("variants") or [e]))]
    rows = "".join(f"""<label class="row">{C._esc(M().LANG_NAMES.get(k, k))} ({C._esc(k)}) <select class="module-select" {C._act("settings_set", **_acts(ctx), key=it["key"], lang=k)} hx-trigger="change" name="value">{C._options(opts + ([(v, v + " (not offered now)")] if v not in {o[0] for o in opts} else []), v)}</select></label>""" for k, v in have.items())
    add = f"""<form id="{_did(ctx.face["id"], ctx.sid)}-{it["key"]}-new" class="row" onsubmit="return false"><input name="lang" class="module-select" placeholder="language code (ko, de, fil)" style="width:12em"><select name="value" class="module-select">{C._options(opts[1:], "")}</select>{C._btn("Add", "settings_set", **_acts(ctx), key=it["key"], include=f"#{_did(ctx.face['id'], ctx.sid)}-{it['key']}-new")}</form>"""
    return rows + add

async def _item(ctx, it: dict) -> str:
    it = _res(ctx, it)
    ty, v = it.get("type", "text"), ctx.vals.get(it["key"])
    if ty == "note": return f"""<div class="cv-set-item"><b>{C._esc(it.get("label", ""))}</b>{C._dim(C._esc(it.get("about", "")))}</div>"""
    if ty == "panel": return f"""<div class="cv-set-item">{f"<b>{C._esc(it['label'])}</b>" if it.get("label") else ""}{C._dim(C._esc(it.get("about", "")))}{await C.PANELS[it["panel"]](SimpleNamespace(request=ctx.request, face=ctx.face, tab=ctx.tab, spec={**(it.get("spec") or {}), "panel": it["panel"]}, key=""))}</div>"""   # another panel drawn in place (the identity's own blocks, its reach): its own controls, its own redraws
    if ty == "pick": body = await _pick(ctx, it)
    elif ty == "long": body = f"""<textarea class="cm-input" rows="{it.get("rows", 4)}" style="width:100%" {_send(ctx, it["key"])}>{C._esc(v or "")}</textarea>"""
    elif ty == "lines": body = f"""<textarea class="cm-input mono" rows="3" style="width:100%" {_send(ctx, it["key"])} placeholder="one a line">{C._esc(chr(10).join(v or []))}</textarea>"""
    elif ty == "per_language": body = await _per_language(ctx, it)
    elif ty == "toggle": body = f"""<input type="checkbox" value="1"{" checked" if v else ""} {_send(ctx, it["key"])}>"""   # unticked sends no value: off
    elif ty == "choice": body = f"""<select class="module-select" {_send(ctx, it["key"])}>{C._options([(str(o), l) for o, l in it.get("options") or []], str(v if v is not None else ""))}</select>"""
    elif ty == "number": body = f"""<input type="number" class="module-select" style="width:7em" value="{C._esc("" if v is None else v)}"{f' min="{it["min"]}"' if it.get("min") is not None else ""}{f' max="{it["max"]}"' if it.get("max") is not None else ""} step="{it.get("step", "any")}" {_send(ctx, it["key"])}>"""
    else: body = f"""<input class="module-select grow" value="{C._esc(v or "")}" {_send(ctx, it["key"])}>"""
    inline = ty in ("toggle", "choice", "number", "text")
    return f"""<div class="cv-set-item"><label class="row"><b>{C._esc(it["label"])}</b>{body if inline else ""}</label>{C._dim(C._esc(it.get("about", "")))}{"" if inline else body}</div>"""

async def _area(ctx, a: dict) -> str:
    parts = []
    for lv, title in LEVELS:
        got = "".join([await _item(ctx, it) for it in a.get(lv) or [] if _on(it, ctx.vals)])
        if got: parts.append(got if not title else f"""<details><summary class="cv-dim">{title}</summary>{got}</details>""")
    return f"""<div class="sec"><b>{C._esc(a.get("title", ""))}</b>{C._dim(C._esc(a.get("about", "")))}{"".join(parts)}</div>""" if parts else ""

async def _body(ctx, said: str = "") -> str:
    if not ctx.set: return C._dim("No setting set named for this panel (its \"set\").")
    areas = "".join([await _area(ctx, a) for a in ctx.set.get("areas") or []])
    extras = await _area(ctx, {"title": "Extras", "items": ctx.set.get("extras") or []})
    shown = json.dumps({it["key"]: ctx.vals.get(it["key"]) for it in _items(ctx.set) if it.get("type") not in NOVALUE}, indent=1, ensure_ascii=False)
    io = f"""<details><summary class="cv-dim">As JSON: every value of this set (copy to keep or give to an AI; paste to apply)</summary><form id="{_did(ctx.face["id"], ctx.sid)}-json" onsubmit="return false"><textarea name="json" class="cm-input mono" rows="10" style="width:100%">{C._esc(shown)}</textarea><div class="row"><span class="grow"></span>{C._btn("Apply", "settings_json", **_acts(ctx), include=f"#{_did(ctx.face['id'], ctx.sid)}-json", title="Each value is checked as if chosen above; what is refused is said, the rest applied")}</div></form></details>"""
    return f"""{C._note(said) if said else ""}{C._dim(C._esc(ctx.set.get("about", "")))}{areas}{extras}{io}"""

# --- Intents ---
async def _redraw(request, payload, imr, said: str = "", bad: bool = False):
    face = C.AV.lib.get("face", payload["face"])
    ctx = await _ctx(request, face, C._talk(C._user(request), payload["cid"]), payload.get("set", ""))
    return imr.oob((C._note(said, True) if bad else "") + await _body(ctx, "" if bad else said), _did(payload["face"], payload.get("set", "")))

async def _apply(request, payload, pairs: list) -> tuple:
    """Checks and writes several (key, value) pairs: returns (said, refused)."""
    user, face = C._user(request), C.AV.lib.get("face", payload["face"])
    t = C._talk(user, payload["cid"])
    ctx, said, refused = await _ctx(request, face, t, payload.get("set", "")), [], []
    for key, raw in pairs:
        try: v, warn = await check(ctx, key, raw, C._admin(request))
        except (ValueError, TypeError) as e:
            refused.append(str(e))
            continue
        it = next(x for x in _items(ctx.set) if x["key"] == key)
        if it["at"].startswith("identity."): _put_identity(ctx, it["at"].partition(".")[2], v, user)
        else: t = _put(t, it["at"], v, user)
        ctx.t, ctx.vals[key] = t, v
        if warn: said.append(warn)
    C._talk_save(user, t)
    return said, refused

async def _h_set(request, payload, imr):
    key, raw = payload["key"], payload.get("value", "")
    if payload.get("lang"):   # one language of a per-language map: the map with that entry changed (empty: removed)
        ctx = await _ctx(request, C.AV.lib.get("face", payload["face"]), C._talk(C._user(request), payload["cid"]), payload.get("set", ""))
        raw = {k: v for k, v in {**dict(ctx.vals.get(key) or {}), str(payload["lang"]).strip().lower(): raw}.items() if v}
    said, refused = await _apply(request, payload, [(key, raw)])
    if not refused:
        if hasattr(C, "AVATAR"): C.AVATAR.on_settings_changed(C._user(request), payload["cid"], key)
        C._changed(imr, "tessa:core_kv", "tessa:status", "avatar")
    return await _redraw(request, payload, imr, "; ".join(refused or said), bool(refused))

async def _h_filter(request, payload, imr):
    FILTERS.setdefault((C._user(request), payload["cid"], payload["key"]), {})[payload["facet"]] = payload.get("value", "")
    return await _redraw(request, payload, imr)

async def _h_json(request, payload, imr):
    try: got = json.loads(payload.get("json") or "{}")
    except json.JSONDecodeError as e: return await _redraw(request, payload, imr, f"Not JSON: {e}", True)
    if not isinstance(got, dict): return await _redraw(request, payload, imr, "Expected one object of key: value.", True)
    said, refused = await _apply(request, payload, list(got.items()))
    C._changed(imr, "tessa:core_kv", "tessa:status")
    return await _redraw(request, payload, imr, " ".join(x for x in ("Applied." if not refused else f"""Applied except: {"; ".join(refused)}""", "; ".join(said)) if x), bool(refused))

