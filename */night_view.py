"""night_view.py - an AI account's day: where its stream's day begins, and starting a new one. Nothing is deleted: a new day only marks where a turn's recall begins (the stream's "day_after", read by collab_view.today); everything said before stays in the stream, shown and kept, and the last new day can be undone.
A new day: learning examples are gathered first (learn_view.gather), then the marker is set, then an optional morning note is saved to the library as a context of its own (<account>-morning-<date>) and placed in the stream's blocks in place of the previous morning note (which stays in the library). The days are listed in the stream file ("days"), newest last.
Started by hand (the panel), by the corvid service stream_new_day (a schedule, the night pipeline), or not at all. Distilling the day into memory (knowledge insert) and the adapter's training belong to the night pipeline that will call this (issues I-208, I-210)."""
import json, time

C = None
LEVEL = "system"   # where a morning note is placed until another level is picked in the panel

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_day_{n}": [fn] for n, fn in (("new", _h_new), ("undo", _h_undo), ("reset", _h_reset))})

# --- Stream ---
def _path(acct: str): return C.BESIDE["collab_view"].path(f"stream-{acct}")
def _load(acct: str) -> dict: return json.loads(f.read_text()) if (f := _path(acct)).exists() else {}
def _save(acct: str, t: dict): C.BI.write_json_atomic(_path(acct), t)
def _morning_id(acct: str, day: str) -> str: return f"{acct}-morning-{day}"

def _place_morning(t: dict, oid: str, level: str) -> dict:
    """The stream's blocks with the morning note oid in place of any earlier one (blocks marked "morning"), at the start of its level."""
    ins = t.setdefault("inputs", {})
    ins["blocks"] = [{"kind": "context", "id": oid, "level": level, "order": -1, "morning": True}, *(b for b in ins.get("blocks") or [] if not b.get("morning"))]
    return t

def new_day(acct: str, note: str = "", level: str = LEVEL, by: str = "") -> dict:
    """Begins a new day for acct's stream: gathers learning examples, marks the day, places the morning note (if any). {"note", "gathered", "before"}; the stream unchanged when it has nothing since the last new day."""
    t = _load(acct)
    if not t: return {"note": f"no stream for {acct} yet"}
    if not C.BESIDE["collab_view"].today(t): return {"note": "nothing has been said since the day began: the day is unchanged"}
    try: g = C.BESIDE["learn_view"].gather(acct)
    except Exception as e: g = {"note": f"learning examples were not gathered ({type(e).__name__}: {e}); the day was started anyway"}   # learning is left out with a note, the day still turns
    day, at = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%dT%H:%M:%S")
    t = _load(acct)   # read again: gathering took time and a turn may have added to the stream
    entry = {"at": at, "after": t["messages"][-1]["id"], "was": t.get("day_after"), "count": len(C.BESIDE["collab_view"].today(t)), "by": by, "blocks_was": (t.get("inputs") or {}).get("blocks")}
    if note.strip():
        C.AV.lib.save("context", {"id": (oid := _morning_id(acct, day)), "name": f"{acct}: morning {day}", "about": "what the day before left for this morning", "text": note.strip()})
        t, entry["morning"] = _place_morning(t, oid, level), oid
    _save(acct, {**t, "day_after": entry["after"], "days": [*(t.get("days") or []), entry]})
    return {"note": "", "gathered": g, "before": entry["count"]}

def undo(acct: str) -> str:
    """Puts back the day before the last new day: its marker and its blocks. The morning note stays in the library."""
    t = _load(acct)
    if not (days := t.get("days")): return "no new day to undo"
    last = days[-1]
    t = {**t, "day_after": last.get("was"), "days": days[:-1]}
    if "blocks_was" in last: t.setdefault("inputs", {})["blocks"] = last["blocks_was"] or []
    _save(acct, t)
    return f"""The day begun {last["at"]} is undone: a turn is given what was said since {days[-2]["at"] if len(days) > 1 else "the stream began"} again."""

# --- Panel ---
async def p_day(c) -> str: return f"""<div id="cv-day">{_body(c.request, C.BESIDE["collab_view"]._acct(c.face["id"]))}</div>"""

def _body(request, acct: str, note: str = "", bad: bool = False) -> str:
    t = _load(acct)
    if not t: return C._dim(f"No stream for {C._esc(acct)} yet.")
    days, now = t.get("days") or [], len(C.BESIDE["collab_view"].today(t))
    rows = "".join(f"""<tr><td class="mono">{C._esc(d["at"])}</td><td>{d.get("count", "")}</td><td class="mono">{C._esc(d.get("morning") or "")}</td><td>{C._esc(d.get("by") or "")}</td></tr>""" for d in reversed(days[-10:])) or """<tr><td colspan="4" class="cv-dim">no new day yet: a turn is given the whole stream (up to the identity's recall)</td></tr>"""
    lvs = "".join(f"""<option value="{C._esc(k)}"{" selected" if k == LEVEL else ""}>{C._esc(k)}</option>""" for k in C.ENV["tools"]["aviary"].steps.LEVELS)
    ctl = f"""<form id="cv-day-f" onsubmit="return false"><textarea name="note" rows="4" class="module-select" style="width:100%" placeholder="morning note (optional): what the day before leaves for today. Saved to the library and placed in the stream's blocks in place of the last one"></textarea><div class="row"><label>placed at <select name="level" class="module-select">{lvs}</select></label><span class="grow"></span>{C._btn("Start a new day", "day_new", acct=acct, include="#cv-day-f", confirm="Start a new day? Learning examples are gathered first; nothing is deleted.")}{C._btn("Undo the last new day", "day_undo", acct=acct) if days else ""}{C._btn("Reset stream (delete all)", "day_reset", "ui-btn cv-danger", acct=acct, confirm="Permanently delete ALL messages and day markers in this stream? This cannot be undone.") if t.get("messages") else ""}</div></form>""" if C._admin(request) else ""
    head = f"""Since the day began: {now} of {len(t["messages"])} messages in the stream. A turn is given only these (and of these, the latest as many as the stream panel's recall_last says, when it says); the rest stay in the stream."""
    return f"""{C._dim(head)}{C._note(note, bad) if note else ""}{ctl}<table class="cv-tbl"><tr><th>new day at</th><th>messages the day before</th><th>morning note</th><th>by</th></tr>{rows}</table>{C._dim("Start a new day when no answer is being written: a turn under way saves the stream as it read it, and the new day would be lost (start it again). Not built yet: the night step that distils the day into memory and trains the adapter before calling this (service corvid.stream_new_day).")}"""

# --- Intents ---
async def _h_new(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin starts a new day.", True), "cv-msg")
    r = new_day(payload["acct"], str(payload.get("note") or ""), payload.get("level") or LEVEL, C._user(request))
    g = r.get("gathered") or {}
    learned = g.get("note") or f"""{g.get("added", 0)} example(s) added"""
    said = r["note"] or f"""A new day: {r["before"]} message(s) are now the day before. Learning: {learned}."""
    C._changed(imr, "tessa:core_kv", "tessa:status")
    return imr.oob(_body(request, payload["acct"], said, bool(r["note"])), "cv-day")

async def _h_undo(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin undoes a new day.", True), "cv-msg")
    C._changed(imr, "tessa:core_kv", "tessa:status")
    return imr.oob(_body(request, payload["acct"], undo(payload["acct"])), "cv-day")

async def _h_reset(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin resets a stream.", True), "cv-msg")
    acct = payload["acct"]
    t = _load(acct)
    n = len(t.get("messages") or [])
    cleaned = {k: v for k, v in t.items() if k not in ("day_after", "days")}
    cleaned["messages"] = []
    _save(acct, cleaned)
    if cleaned.get("id"): await C._shown_everywhere(cleaned, C._user(request))
    C._changed(imr, "tessa:core_kv", "tessa:status")
    return imr.oob(_body(request, acct, f"Stream reset: deleted {n} message(s)."), "cv-day")

