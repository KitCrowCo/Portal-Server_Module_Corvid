"""notes_view.py - Huginn: an AI that reads a person's notes in Muninn and proposes what to do with them (which thread a note belongs to, its next step, how much a step matters, what could leave a pad, an updated thread card, which old notes no longer matter).
Muninn itself holds no AI: this side asks a model through the engine and comes to the notes through Muninn's door for helpers (tools/muninn/huginn.py) under the name "huginn", like anyone else who was asked to help. It sees and does what the person opened (Muninn > Helpers); what it proposes waits in Muninn (Today, the pad, the thread, Reduce) for their yes or no.
A person opens it for their own notes. The settings are data/_tools/muninn/huginn.json; the charter, what was read already and the log lie with the person's notes (huginn_charter.md, huginn_state.json, huginn_log.jsonl)."""
import re, json, asyncio
from pathlib import Path
from datetime import datetime, timedelta

C = None
CFG_PATH = Path("./data/_tools/muninn/huginn.json")
_DEFAULTS = {"enabled": False, "pin": "", "num_ctx": 16384, "temperature": 0.2, "interval_min": 30, "max_pad_chars": 12000, "max_proposals": 4, "quiet_min": 10, "max_cards": 3, "max_card_chars": 8000, "moot_days": 30}
_RUNNING = set()

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_notes_{n}": [fn] for n, fn in (("save", _h_save), ("me", _h_me), ("charter", _h_charter), ("run", _h_run))})

def _mn(): return (C.ENV.get("tools") or {}).get("muninn")
def _door(user: str): return _mn().huginn.Door(user, _mn().huginn.PASSES)
def _may(door, *acts) -> bool: return any(door.grant["acts"].get(a, "off") != "off" for a in acts)

def _try(door, act: str, **kw) -> int:
    """1 when the door took it. What the model asked outside the scope, or without sense, is left out and noted."""
    try: door.act(act, **kw)
    except (PermissionError, ValueError) as e: log(door.owner, "left_out", act=act, why=str(e)); return 0
    return 1

CHARTER = """# Huginn charter
(Read by the assistant at the start of every pass. Edit it to change what it does.)

- What waits for my answer and what takes effect at once is set in Muninn > Helpers.
- Captures: suggest the thread a capture belongs to, and the next step it implies when it clearly implies one (with its date when it has one).
- Next steps with a date or a pin: say how much each matters (high / some / low) and why, in one line. My own ratings win.
- Pads are my scratch space. Move a block to a thread when it is a self-contained item (a task, an idea, a draft, a decision) that belongs with that thread.
- Move a block to the wiki when it is permanent information (setup and how-to, reference, records, story material).
- Delete only exact duplicates, or text marked done or obsolete. When unsure, leave it.
- Reduce only long blocks that repeat themselves; keep every fact, name, number and date.
- Thread cards: fold new captures into the card; keep everything still true; never invent.
- A proposal I declined stays declined unless my reply says otherwise. Read my replies before proposing.
- At most a few proposals per pad per pass, the clearest first.
- Notes are temporary. Point out old notes that no longer matter; never ones that hold permanent information.
- Everything stays on this server.
"""

# --- Config, charter, state, log ---

def config() -> dict: return {**_DEFAULTS, **(json.loads(CFG_PATH.read_text(encoding="utf-8")) if CFG_PATH.exists() else {})}
def save_config(**kw):
    CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CFG_PATH.write_text(json.dumps({**config(), **kw}, indent=1), encoding="utf-8")
def charter(user: str) -> str: return (_mn()._udir(user) / "huginn_charter.md").read_text(encoding="utf-8") if (_mn()._udir(user) / "huginn_charter.md").exists() else CHARTER
def save_charter(user: str, text: str): (_mn()._udir(user) / "huginn_charter.md").write_text(text, encoding="utf-8")
def _state(user: str) -> dict: return {"pads": {}, "triaged": [], "cards": {}, "judged": [], "mooted": [], "places": [], **(json.loads((_mn()._udir(user) / "huginn_state.json").read_text(encoding="utf-8")) if (_mn()._udir(user) / "huginn_state.json").exists() else {})}
def _state_put(user: str, st: dict): (_mn()._udir(user) / "huginn_state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
def _state_patch(user: str, key: str, fn): st = _state(user); st[key] = fn(st[key]); _state_put(user, st)
def log(user: str, event: str, **kw): _mn()._append(_mn()._udir(user) / "huginn_log.jsonl", {"t": _mn()._now(), "event": event, **kw})
def recent_log(user: str, n: int = 30) -> list: return _mn()._jsonl(_mn()._udir(user) / "huginn_log.jsonl")[-n:][::-1]
def running(user: str) -> bool: return user in _RUNNING

def _pin_options() -> list:
    av = C.AV
    opts = [("", "(auto: whatever is free)")]
    for p in av.lib.list("pool"): opts.append((f"""~pool|{p["id"]}""", f"""pool: {p.get("name") or p["id"]}"""))
    for prov in av.lib.list("provider"):
        row = av.seen.rows.get(f"""{prov["id"]}:assets""") or {}
        for a in row.get("value") or []:
            if "chat" in (a.get("capabilities") or []):
                opts.append((f"""{prov["id"]}|{a["name"]}""", f"""{a["name"]} on {prov.get("name") or prov["id"]}"""))
    return opts

def _parse_pin(val: str) -> dict:
    val = str(val or "").strip()
    if not val: return {}
    left, _, right = val.partition("|")
    if left == "~pool" and right: return {"main": {"pool": right}}
    if right: return {"main": {"provider": left, "asset": right}}
    return {"main": {"asset": val}}

def fields():
    F = C.BI.SettingField
    return C.BI.SettingsGroup("huginn", "Huginn", [
        F("enabled", "Run passes on a schedule", "checkbox", default=False),
        F("pin", "Model or pool", "combo", default="", options=_pin_options, hint="Empty: whatever is free. Or pick or type machine|model, or ~pool|pool."),
        F("num_ctx", "Context window floor (tokens)", "number", default=16384, step=1, min=2048),
        F("temperature", "Temperature", "number", default=0.2, min=0.0, max=2.0),
        F("interval_min", "Every (minutes)", "number", default=30, step=1, min=5),
        F("quiet_min", "Pad / thread quiet before review (minutes)", "number", default=10, step=1, advanced=True, hint="Not reviewed while you are still typing in it."),
        F("max_proposals", "Proposals per pad per pass", "number", default=4, step=1, advanced=True),
        F("max_pad_chars", "Longest pad text sent (chars)", "number", default=12000, step=1, advanced=True),
        F("max_cards", "Card updates per pass", "number", default=3, step=1, advanced=True),
        F("max_card_chars", "Longest card + captures sent (chars)", "number", default=8000, step=1, advanced=True),
        F("moot_days", "Point out notes that no longer matter, once older than (days; 0 = off)", "number", default=30, step=1, min=0, advanced=True),
    ], json_path=str(CFG_PATH))

# --- Model calls ---

async def _llm(system: str, prompt: str, owner: str = "") -> str:
    cfg = config()
    rid = await C.AV.start("chat_turn", {"messages": [{"role": "user", "content": prompt}], "system": system, "think": False, "num_ctx": int(cfg["num_ctx"]), "temperature": float(cfg["temperature"]), "reach": "none"}, owner=owner, pins=_parse_pin(cfg["pin"]), priority=-1)
    state, run = await C.AV.director.wait(rid), C.AV.director.runs[rid]
    if state != "done": raise RuntimeError(f"""{state}: {run.meta.get("error", "")}""")
    return str(run.data.get("text") or "")

def _json_list(text: str) -> list:
    m = re.search(r"\[.*\]", text, re.S)
    try: v = json.loads(m.group(0)) if m else []
    except json.JSONDecodeError: return []
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

def _json_obj(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try: v = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError: return {}
    return v if isinstance(v, dict) else {}

def _threads_text(door) -> str: return "\n".join(f"""- {t["slug"]}: {t["title"]}""" for t in door.threads()) or "(none yet)"

# --- Triage ---

_TRIAGE_SYS = "You sort a person's quick notes: which of their threads (topics) a note belongs to, and what next step it implies. You answer with a JSON list only, no other text."
def _triage_line(e: dict) -> str: return f"""[{e["id"]}] ({e["t"][:10]}; threads: {", ".join(e["threads"]) or "none"}; {"has a next step" if e["next"] else "no next step"}) {e["text"][:400]}"""

async def triage(door) -> int:
    if not _may(door, "thread", "next"): return 0
    user = door.owner
    st, asked = _state(user), {s["entry"] for s in _mn().suggestions(user, "")}
    notes = [e for e in door.entries() if e.get("author", "user") == "user" and not e.get("plain") and not e["commands"] and e["id"] not in asked and e["id"] not in st["triaged"] and not (e["threads"] and e["next"])][:20]
    if not notes: return 0
    reply = await _llm(_TRIAGE_SYS, f"""{charter(user)}\n\nToday is {datetime.now().strftime("%Y-%m-%d (%A)")}.\n\nThreads (slug: title):\n{_threads_text(door)}\n\nNotes:\n{chr(10).join(_triage_line(e) for e in notes)}\n\nReturn a JSON list: {{"entry": "<id>", "thread": "<slug or empty>", "next": "<next step or empty>", "reason": "<few words>"}}.""", owner=user)
    by_id, made = {e["id"]: e for e in notes}, 0
    for r in _json_list(reply):
        e = by_id.get(r.get("entry"))
        if not e: continue
        thread = str(r.get("thread") or "").strip() if not e["threads"] else ""
        nxt = str(r.get("next") or "").strip()[:200] if not e["next"] else ""
        if thread and _may(door, "thread"): made += _try(door, "thread", entry=e["id"], thread=thread, reason=r.get("reason"))
        if len(nxt) > 2 and _may(door, "next"): made += _try(door, "next", entry=e["id"], text=nxt, reason=r.get("reason"))
    st["triaged"] = (st["triaged"] + sorted(by_id))[-2000:]
    _state_put(user, st)
    log(user, "triage", notes=len(notes), suggestions=made, raw=reply[:2000] if not made else "")
    return made

# --- Signals ---

_SIGNAL_SYS = "You judge how much a person's next steps matter, so the important ones are shown first and the rest stay quiet. You answer with a JSON list only, no other text."

def _due_signals(door) -> list:
    st, sig, d0 = _state(door.owner), door.signals(), datetime.now().date()
    out = [(e, i, n, _mn().due(e, i, n)) for e, i, n in door.open_next() if not _mn().is_parked(e, i) and _mn().skey(e, i) not in sig and _mn().skey(e, i) not in st["judged"]]
    return [x for x in out if x[1] in x[0]["pinned"] or (x[3] and (x[3] - d0).days <= 14)][:15]

def _corrections(door) -> str:
    texts = {_mn().skey(e, i): n for e in door.entries() for i, n in enumerate(e["next"])}
    rows = [f"""- "{texts[k][:120]}" -> {r["level"]}{": " + r["why"] if r["why"] else ""}""" for k, r in door.signals().items() if r["author"] == "user" and k in texts][-15:]
    return "\n".join(rows) or "(none yet)"

async def judge_signals(door) -> int:
    if not _may(door, "matters"): return 0
    user, items = door.owner, _due_signals(door)
    if not items: return 0
    rows = "\n".join(f"""[{_mn().skey(e, i)}] (due {d.isoformat() if d else "no date - pinned"}; thread {", ".join(e["threads"]) or "none"}) {n}""" for e, i, n, d in items)
    reply = await _llm(_SIGNAL_SYS, f"""{charter(user)}\n\nToday is {datetime.now().strftime("%Y-%m-%d (%A)")}.\n\nEarlier ratings:\n{_corrections(door)}\n\nNext steps:\n{rows}\n\nReturn JSON list: {{"key": "<key>", "level": "high"|"some"|"low", "why": "<one line>", "actionable": true|false}}.""", owner=user)
    keys, made = {_mn().skey(e, i) for e, i, n, d in items}, 0
    for r in _json_list(reply):
        if r.get("key") in keys and r.get("level") in _mn().LEVELS:
            made += _try(door, "matters", entry=r["key"].split(":")[0], index=r["key"].split(":")[1], level=r["level"], why=str(r.get("why", "")), actionable=r["actionable"] if isinstance(r.get("actionable"), bool) else None)
    _state_patch(user, "judged", lambda v: (v + sorted(keys))[-2000:])
    log(user, "signals", items=len(items), judged=made, raw=reply[:2000] if not made else "")
    return made

# --- Pads ---

_PAD_SYS = "You help a person reduce a scratch pad without losing anything they need. You propose changes to blocks of the pad; you never rewrite the whole pad. You answer with a JSON list only, no other text."

def _history_text(notes: list) -> str:
    rows = [f"""- note from {r["author"]}: {r["text"]}""" if r["kind"] == "note" else f"""- earlier proposal ({r["action"]}{" to " + r["target"] if r.get("target") else ""}) - {r["status"]}{": " + r["reply"] if r.get("reply") else ""}\n  block: {r["block"][:300]!r}""" for r in notes]
    return "\n".join(rows[-30:]) or "(none)"

def save_places(user: str, pages: list):
    if _state(user)["places"] != pages: _state_patch(user, "places", lambda v: pages)
def _places_text(user: str) -> str: return "\n".join(_state(user)["places"][:400]) or "(no pages yet)"

def _valid(p: dict, text: str, notes: list, wiki: bool = False) -> bool:
    block, act, target = str(p.get("block", "")), p.get("action"), str(p.get("target", "")).strip()
    if act == "wiki" and not (wiki and target.endswith(".md") and ".." not in target.split("/") and not target.startswith("/")): return False
    if act not in ("move", "delete", "reduce", "wiki") or len(block.strip()) < 3 or text.count(block) != 1: return False
    if any(r["kind"] == "proposal" and r["block"] == block and r["status"] in ("pending", "declined") for r in notes): return False
    if act == "move" and not target: return False
    return not (act == "reduce" and not (0 < len(str(p.get("replacement", "")).strip()) < len(block)))

async def review_pad(door, m: dict) -> int:
    user = door.owner
    cfg, text, notes, wiki = config(), _mn().pad_text(user, m["id"]), _mn().pad_notes(user, m["id"]), "wiki" in (C.ENV.get("services") or {})
    if not text.strip(): return 0
    places = f"""\n\nWiki pages (path):\n{_places_text(user)}""" if wiki else ""
    reply = await _llm(_PAD_SYS, f"""{charter(user)}\n\nThreads:\n{_threads_text(door)}{places}\n\nHistory:\n{_history_text(notes)}\n\nPad "{m["title"]}":\n<<<\n{text[:int(cfg["max_pad_chars"])]}\n>>>\nReturn a JSON list of at most {cfg["max_proposals"]} proposals: {{"action": "move"|"delete"|"reduce"{'|"wiki"' if wiki else ""}, "block": "<exact substring>", "target": "<slug or wiki path>", "replacement": "<shorter text>", "reason": "<few words>"}}.""", owner=user)
    made = 0
    for p in _json_list(reply):
        if made < int(cfg["max_proposals"]) and _valid(p, text, notes, wiki):
            made += _try(door, "pad", pad=m["id"], action=p["action"], block=p["block"], target=p.get("target"), replacement=p.get("replacement"), reason=p.get("reason"))
    log(user, "pad_review", pad=m["id"], title=m["title"], proposals=made, raw=reply[:2000] if not made else "")
    return made

def _due_pads(door) -> list:
    if not _may(door, "pad"): return []
    user = door.owner
    st, quiet = _state(user), int(config()["quiet_min"]) * 60
    return sorted((m for m in door.pads() if st["pads"].get(m["id"]) != m["version"] and (datetime.now() - datetime.fromisoformat(m["updated"])).total_seconds() > quiet and not any(r.get("status") == "pending" for r in _mn().pad_notes(user, m["id"]))), key=lambda m: m["status"] != "open")

# --- Thread cards ---

_CARD_SYS = "You keep a short card for one of a person's threads: where it stands, decisions, what was tried, the next small step. You answer with a JSON object only, no other text."

def _due_cards(door) -> list:
    if not _may(door, "card"): return []
    user = door.owner
    st, quiet, waiting = _state(user), int(config()["quiet_min"]) * 60, {r["slug"] for r in _mn().card_props(user)}
    out = []
    for t in door.threads():
        base = max(_mn().page(user, t["slug"])["meta"].get("updated", ""), st["cards"].get(t["slug"], ""))
        if t["last_capture"] > base and t["slug"] not in waiting and (datetime.now() - datetime.fromisoformat(t["last_capture"])).total_seconds() > quiet: out.append(t)
    return out[:int(config()["max_cards"])]

def _card_history(user: str, s: str) -> str: return "\n".join(f"""- {r["t"][:10]} {r["status"]}{": " + r["reply"] if r.get("reply") else ""}""" for r in _mn().card_props(user, s, "")[-8:]) or "(none)"

async def refresh_card(door, t: dict) -> int:
    user, cfg, p = door.owner, config(), door.page(t["slug"])
    since = p["meta"].get("updated", "")
    new = [e for e in reversed(door.entries(t["slug"])) if e["t"] > since]
    caps = "\n".join(f"""- {e["t"][:10]} ({e.get("author", "user")}): {e["text"]}""" for e in new)[-int(cfg["max_card_chars"]):]
    nexts = "\n".join(f"- {n}" for e, i, n in door.open_next(t["slug"])) or "(none)"
    reply = await _llm(_CARD_SYS, f"""{charter(user)}\n\nThread "{p["title"]}" (#{t["slug"]}). Current card:\n<<<\n{p["body"].strip()[:int(cfg["max_card_chars"])] or "(empty)"}\n>>>\n\nNew captures:\n{caps}\n\nOpen next steps:\n{nexts}\n\nEarlier proposals:\n{_card_history(user, t["slug"])}\n\nReturn {{"body": "<updated markdown>", "reason": "<few words>"}} or {{}}.""", owner=user)
    r, made = _json_obj(reply), 0
    body, cur = str(r.get("body", "")).strip(), p["body"].strip()
    if body and body != cur and not (len(cur) > 400 and len(body) < len(cur) // 2):
        made = _try(door, "card", thread=t["slug"], body=body, reason=r.get("reason"), sources=[e["id"] for e in new])
    _state_patch(user, "cards", lambda v: {**v, t["slug"]: t["last_capture"]})
    log(user, "card_review", thread=t["slug"], proposals=made, raw=reply[:2000] if not made and r else "")
    return made

# --- Moot notes ---

_MOOT_SYS = "You help a person let go of old notes. Point out notes that no longer matter, and say why in a few words. JSON list only."

def _moot_candidates(door) -> list:
    user = door.owner
    days, st = int(config()["moot_days"]), _state(user)
    if not days or not _may(door, "moot"): return []
    asked, cut = {m["entry"] for m in _mn().moots(user, "")} | set(st["mooted"]), (datetime.now() - timedelta(days=days)).isoformat()
    return [e for e in reversed(door.entries()) if e["t"] < cut and e.get("author", "user") == "user" and not e.get("plain") and not e["absorbed"] and e["id"] not in asked and len(e["done"]) == len(e["next"])][:25]

def _kept_text(door) -> str:
    texts = {e["id"]: e["text"] for e in door.entries()}
    return "\n".join(f"""- kept: "{texts[m["entry"]][:100]}"{" - " + m["reply"] if m.get("reply") else ""}""" for m in _mn().moots(door.owner, "kept")[-10:] if m["entry"] in texts) or "(none yet)"

async def propose_moot(door) -> int:
    user, cands = door.owner, _moot_candidates(door)
    if not cands: return 0
    lines = "\n".join(f"""[{e["id"]}] ({e["t"][:10]}; threads: {", ".join(e["threads"]) or "none"}) {e["text"][:300]}""" for e in cands)
    reply = await _llm(_MOOT_SYS, f"""{charter(user)}\n\nToday is {datetime.now().strftime("%Y-%m-%d (%A)")}.\n\nKept before:\n{_kept_text(door)}\n\nOld notes:\n{lines}\n\nReturn JSON list: {{"entry": "<id>", "why": "<few words>"}}.""", owner=user)
    by, made = {e["id"]: e for e in cands}, 0
    for r in _json_list(reply):
        if r.get("entry") in by and str(r.get("why", "")).strip(): made += _try(door, "moot", entry=r["entry"], reason=r["why"])
    _state_patch(user, "mooted", lambda v: (v + sorted(by))[-3000:])
    log(user, "moot", notes=len(cands), proposed=made, raw=reply[:2000] if not made else "")
    return made

# --- Passes ---

async def run(user: str) -> dict:
    if user in _RUNNING: return {"skipped": "already running"}
    _RUNNING.add(user)
    out = {"suggestions": 0, "signals": 0, "proposals": 0, "pads": 0, "cards": 0, "moot": 0}
    try:
        door = _door(user)
        door.look()
        log(user, "pass_start", target=config().get("pin") or "auto")
        out["suggestions"] = await triage(door)
        out["signals"] = await judge_signals(door)
        for m in _due_pads(door):
            out["proposals"] += await review_pad(door, m); out["pads"] += 1
            _state_patch(user, "pads", lambda v: {**v, m["id"]: _mn().pad(user, m["id"])["version"]})
        for t in _due_cards(door): out["cards"] += await refresh_card(door, t)
        out["moot"] = await propose_moot(door)
        log(user, "pass_done", **out)
    except Exception as e:
        log(user, "pass_error", error=f"{type(e).__name__}: {e}"[:500]); print(f"[huginn] {user}: {e}", flush=True)
    finally: _RUNNING.discard(user)
    return out

async def loop():
    """A pass over the notes of every person who opened them to it, every interval_min, while the schedule is on."""
    while True:
        cfg = config()
        if cfg["enabled"] and _mn():
            for user in _mn().huginn.helps(_mn().huginn.PASSES): await run(user)
        await asyncio.sleep(max(5, int(cfg["interval_min"])) * 60)

# --- Panel ---

async def p_notes(c) -> str:
    if not _mn(): return C._dim("Muninn is not on this portal.")
    user, cfg, admin = C._user(c.request), config(), C._admin(c.request)
    if "wiki" in C.ENV["services"]: save_places(user, C.ENV["services"]["wiki"]["pages"](c.request))   # the pages this person may write to, as places it may suggest
    me = _mn().huginn.PASSES in _mn().huginn.helpers(user)
    log_h = "".join(f"""<div class="list-row cv-dim">{C._esc(r["t"][5:16].replace("T", " "))} <b>{C._esc(r["event"])}</b> {C._esc(", ".join(f"{k}={v}" for k, v in r.items() if k not in ("t", "event", "raw")))}{f'<pre class="quote-block">{C._esc(r["raw"])}</pre>' if r.get("raw") else ""}</div>""" for r in recent_log(user))
    sets = f"""<details class="sec"{"" if cfg["enabled"] else " open"}><summary><b>Settings</b> <span class="cv-dim">schedule {"on" if cfg["enabled"] else "off"}</span></summary><form id="cv-notes-f" class="settings-compact" onsubmit="return false">{fields().render(cfg, name_prefix="hg_")}<div class="row"><span class="grow"></span>{C._btn("Save", "notes_save", include="#cv-notes-f")}</div></form></details>""" if admin else C._dim(f"""The schedule is {"on" if cfg["enabled"] else "off"} (set by a portal admin).""")
    return f"""{C._dim("Sees and does what you opened for it, and proposes the rest: Muninn &gt; Helpers &gt; huginn. Proposals wait in Muninn for your answer." if me else "Closed: it does not see your notes. Open it here (all threads and pads, proposals only); narrow it afterwards in Muninn &gt; Helpers.")}<div class="row">{C._btn("Stop working on my notes" if me else "Work on my notes", "notes_me", on=0 if me else 1)}{C._btn("Run a pass now", "notes_run") if me else ""}{'<span class="cv-mid">a pass is running</span>' if running(user) else ""}</div>{sets}
               <details class="sec"><summary><b>Charter</b> <span class="cv-dim">read at every pass: edit it to change what it does</span></summary><form id="cv-notes-c" onsubmit="return false"><textarea name="text" class="cm-input" rows="12">{C._esc(charter(user))}</textarea><div class="row"><span class="grow"></span>{C._btn("Save", "notes_charter", include="#cv-notes-c")}</div></form></details>
               <details class="sec"><summary><b>Log</b></summary>{log_h or C._dim("no pass yet")}</details>"""

def _said(imr, text: str, bad: bool = False):
    C._changed(imr, "notes")
    return imr.oob(C._note(text, bad), "cv-msg")

async def _h_save(request, payload, imr):
    if not C._admin(request): return _said(imr, "Only a portal admin sets this.", True)
    try: save_config(**fields().parse(payload, name_prefix="hg_"))
    except C.BI.SettingsError as e: return imr.oob(C._note(str(e), True), "cv-msg")
    return _said(imr, "Saved.")

async def _h_me(request, payload, imr):
    user, on, H = C._user(request), str(payload["on"]) == "1", _mn().huginn
    if on: H.grant(user, H.PASSES, scope="all", loose=True, pads=True)
    else: H.stop(user, H.PASSES)
    return _said(imr, "It works on your notes from the next pass on." if on else "It leaves your notes alone.")

async def _h_charter(request, payload, imr):
    save_charter(C._user(request), payload["text"].replace("\r\n", "\n"))
    return _said(imr, "Charter saved.")

async def _h_run(request, payload, imr):
    user = C._user(request)
    async def go():
        await run(user)
        await C._push_changed(user, "notes")
    C._spawn(go())
    return _said(imr, "A pass has started.")
