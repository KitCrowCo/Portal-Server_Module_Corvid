"""night_view.py - an AI account's day: where its stream's day begins, starting a new one, and viewing or deleting archived past days' context (pre-LoRA / knowledge development).
Nothing is deleted on Start a new day: it marks where a turn's recall begins (`day_after`, read by `collab_view.today`), gathers learning examples (`learn_view.gather`), and optionally saves a morning note context block (`<account>-morning-<date>`).
For development, admins can now view any archived past day's messages inline, delete a single past day, purge all past days (keeping today untouched), or clear the `earlier` cut buffer."""
import json, time

C = None
LEVEL = "system"   # where a morning note is placed until another level is picked in the panel

def init(c):
    global C
    C = c
    C.IM.scripts.update({
        f"corvid_day_{n}": [fn] for n, fn in (
            ("new", _h_new), ("undo", _h_undo),
            ("view", _h_view), ("del", _h_del),
            ("purge", _h_purge), ("clear_earlier", _h_clear_earlier),
        )
    })

# --- Stream ---

def _path(acct: str): return C.BESIDE["collab_view"].path(f"stream-{acct}")
def _load(acct: str) -> dict: return json.loads(f.read_text(encoding="utf-8")) if (f := _path(acct)).exists() else {}
def _save(acct: str, t: dict): C.BI.write_json_atomic(_path(acct), t)
def _morning_id(acct: str, day: str) -> str: return f"{acct}-morning-{day}"

def _place_morning(t: dict, oid: str, level: str) -> dict:
    """The stream's blocks with the morning note oid in place of any earlier one (blocks marked "morning"), at the start of its level."""
    ins = t.setdefault("inputs", {})
    ins["blocks"] = [{"kind": "context", "id": oid, "level": level, "order": -1, "morning": True}, *(b for b in ins.get("blocks") or [] if not b.get("morning"))]
    return t

def _day_slices(t: dict) -> list:
    """Returns [(day_idx, day_dict, start_msg_idx, end_msg_idx_exclusive, msgs_slice)] for every archived day before `day_after`."""
    msgs, days = list(t.get("messages") or []), list(t.get("days") or [])
    id_to_i = {m.get("id"): i for i, m in enumerate(msgs) if m.get("id")}
    out, prev_end = [], 0
    for idx, d in enumerate(days):
        after_id = d.get("after")
        end = (id_to_i[after_id] + 1) if after_id in id_to_i else prev_end
        if end < prev_end: end = prev_end
        out.append((idx, d, prev_end, end, msgs[prev_end:end]))
        prev_end = end
    return out

def new_day(acct: str, note: str = "", level: str = LEVEL, by: str = "") -> dict:
    """Begins a new day for acct's stream: gathers learning examples, marks the day, places the morning note (if any)."""
    t = _load(acct)
    if not t: return {"note": f"no stream for {acct} yet"}
    if not C.BESIDE["collab_view"].today(t): return {"note": "nothing has been said since the day began: the day is unchanged"}
    try: g = C.BESIDE["learn_view"].gather(acct)
    except Exception as e: g = {"note": f"learning examples were not gathered ({type(e).__name__}: {e}); the day was started anyway"}
    day, at = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%dT%H:%M:%S")
    t = _load(acct)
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

def delete_day(acct: str, day_idx: int) -> str:
    """Deletes one archived past day's messages and day entry, keeping today's active stream and other days intact."""
    t = _load(acct)
    if not t: return "no stream found"
    slices = _day_slices(t)
    hit = next((x for x in slices if x[0] == day_idx), None)
    if not hit: return "past day not found"
    idx, d, a, b, sub = hit
    msgs = list(t.get("messages") or [])
    new_msgs = msgs[:a] + msgs[b:]
    days = list(t.get("days") or [])
    new_days = [x for i, x in enumerate(days) if i != idx]
    new_day_after = new_days[-1]["after"] if new_days else None
    upd = {**t, "messages": new_msgs, "days": new_days}
    if new_day_after: upd["day_after"] = new_day_after
    else: upd.pop("day_after", None)
    _save(acct, upd)
    return f"""Deleted past day {d.get("at", "")} ({len(sub)} message(s) removed; today's stream untouched)."""

def purge_past_days(acct: str) -> str:
    """Permanently deletes ALL archived messages before `day_after` and clears past day entries, keeping today's messages untouched."""
    t = _load(acct)
    if not t: return "no stream found"
    kept = C.BESIDE["collab_view"].today(t)
    removed = len(t.get("messages") or []) - len(kept)
    cleaned = {k: v for k, v in t.items() if k not in ("day_after", "days")}
    cleaned["messages"] = kept
    _save(acct, cleaned)
    return f"Deleted {removed} archived message(s) from all past days (today's {len(kept)} message(s) kept)."

def clear_earlier(acct: str) -> str:
    """Clears the `earlier` buffer of previously deleted/cut messages stored inside stream-<acct>.json."""
    t = _load(acct)
    if not t: return "no stream found"
    n = len(t.get("earlier") or [])
    cleaned = {k: v for k, v in t.items() if k != "earlier"}
    _save(acct, cleaned)
    return f"Cleared {n} archived cut/deleted batch(es) from `earlier`."

# --- Panel ---

async def p_day(c) -> str:
    return f"""<div id="cv-day">{_body(c.request, C.BESIDE["collab_view"]._acct(c.face["id"]))}</div>"""

def _transcript_html(title: str, msgs: list, acct: str) -> str:
    if not msgs:
        return f"""<div class="list-row"><div class="row"><b class="grow">{C._esc(title)}</b>{C._btn("Close", "day_view", "ui-btn cv-small", acct=acct, close="1")}</div>{C._dim("No messages in this slice.")}</div>"""
    lines = []
    for m in msgs:
        ts = str(m.get("timestamp") or "")[:19].replace("T", " ")
        role = m.get("user_name") or m.get("persona_name") or m.get("role") or "?"
        body = str(m.get("model_content") or m.get("content") or "")
        lines.append(f"[{ts}] {role}:\n{body}")
    full_txt = "\n\n---\n\n".join(lines)
    tok_est = max(1, len(full_txt) // 4)
    return f"""<div class="list-row" style="margin-top:.35rem"><div class="row" style="gap:.3rem;margin-bottom:.25rem"><b class="grow">{C._esc(title)} ({len(msgs)} msgs, ~{tok_est} tok)</b>{C._btn("Close", "day_view", "ui-btn cv-small", acct=acct, close="1")}</div><textarea class="cm-input mono" rows="12" style="width:100%;font-size:.72rem;white-space:pre-wrap;overflow:auto" readonly>{C._esc(full_txt)}</textarea></div>"""

def _body(request, acct: str, note: str = "", bad: bool = False, viewing: str = "") -> str:
    t = _load(acct)
    if not t: return C._dim(f"No stream for {C._esc(acct)} yet.")
    is_adm = C._admin(request)
    slices = _day_slices(t)
    now_n = len(C.BESIDE["collab_view"].today(t))
    arch_n = max(0, len(t.get("messages") or []) - now_n)
    earlier_n = len(t.get("earlier") or [])

    rows = ""
    for idx, d, a, b, sub in reversed(slices[-20:]):
        tok_est = sum(len(str(m.get("content") or "")) for m in sub) // 4
        acts = C._btn("View", "day_view", "ui-btn cv-small", acct=acct, idx=str(idx))
        if is_adm:
            acts += C._btn("Delete", "day_del", "ui-btn cv-small cv-danger", acct=acct, idx=str(idx), confirm=f"""Permanently delete past day {d.get("at", "")} ({len(sub)} message(s))?""")
        rows += f"""<tr><td class="mono">{C._esc(d.get("at") or "")}</td><td>{len(sub)} (~{tok_est}t)</td><td class="mono">{C._esc(d.get("morning") or "-")}</td><td>{C._esc(d.get("by") or "")}</td><td><div class="row" style="gap:.2rem">{acts}</div></td></tr>"""
    rows = rows or """<tr><td colspan="5" class="cv-dim">no past days archived yet: a turn sees the current stream</td></tr>"""

    lvs = "".join(f"""<option value="{C._esc(k)}"{" selected" if k == LEVEL else ""}>{C._esc(k)}</option>""" for k in C.ENV["tools"]["aviary"].steps.LEVELS)
    purge_btn = C._btn(f"Delete all past days ({arch_n})", "day_purge", "ui-btn cv-small cv-danger", acct=acct, confirm=f"Permanently delete all {arch_n} archived past-day message(s)? Today's {now_n} message(s) stay untouched.") if (is_adm and (arch_n > 0 or slices)) else ""
    view_all_btn = C._btn(f"View all archived ({arch_n})", "day_view", "ui-btn cv-small", acct=acct, idx="all") if arch_n > 0 else ""
    earlier_btn = C._btn(f"Clear cut/deleted buffer ({earlier_n})", "day_clear_earlier", "ui-btn cv-small", acct=acct, confirm=f"Remove {earlier_n} old deleted/cut message batch(es) from stream file?") if (is_adm and earlier_n > 0) else ""
    ctl = f"""<form id="cv-day-f" onsubmit="return false"><textarea name="note" rows="3" class="module-select" style="width:100%" placeholder="morning note (optional): what the day before leaves for today. Saved to the library and placed in the stream's blocks in place of the last one"></textarea><div class="row" style="flex-wrap:wrap;gap:.3rem;margin-top:.25rem"><label>placed at <select name="level" class="module-select">{lvs}</select></label><span class="grow"></span>{C._btn("Start a new day", "day_new", acct=acct, include="#cv-day-f", confirm="Start a new day? Learning examples are gathered first; nothing is deleted.")}{C._btn("Undo last", "day_undo", "ui-btn cv-small", acct=acct) if slices else ""}{view_all_btn}{purge_btn}{earlier_btn}</div></form>""" if is_adm else ""
    head = f"""Today: {now_n} message(s) | Archived past days: {arch_n} message(s) across {len(slices)} day split(s) | Total in stream file: {len(t.get("messages") or [])}."""
    store_hint = f"""Storage paths: stream messages in data/corvid/streams/stream-{acct}.json; pre-LoRA JSONL examples in data/corvid/learning/{acct}/; morning context blocks in Settings > Library > Contexts ({acct}-morning-*)."""
    return f"""{C._dim(head)}{C._note(note, bad) if note else ""}{ctl}<table class="cv-tbl"><tr><th>new day at</th><th>messages</th><th>morning note</th><th>by</th><th>actions</th></tr>{rows}</table>{viewing}{C._dim(store_hint)}"""

# --- Intents ---

async def _h_new(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin starts a new day.", True), "cv-msg")
    r = new_day(payload["acct"], str(payload.get("note") or ""), payload.get("level") or LEVEL, C._user(request))
    g = r.get("gathered") or {}
    learned = g.get("note") or f"""{g.get("added", 0)} example(s) added"""
    said = r["note"] or f"""A new day: {r["before"]} message(s) are now archived. Learning: {learned}."""
    if not r["note"]:
        C.BESIDE["status_view"].invalidate_stream_kv(f"""stream-{payload["acct"]}""", reason="new day started")
    C._changed(imr, "tessa:status", "tessa:day")
    return imr.oob(_body(request, payload["acct"], said, bool(r["note"])), "cv-day")

async def _h_undo(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin undoes a new day.", True), "cv-msg")
    said = undo(payload["acct"])
    C.BESIDE["status_view"].invalidate_stream_kv(f"""stream-{payload["acct"]}""", reason="new day undone")
    C._changed(imr, "tessa:status", "tessa:day")
    return imr.oob(_body(request, payload["acct"], said), "cv-day")

async def _h_view(request, payload, imr):
    acct = payload["acct"]
    if payload.get("close"):
        return imr.oob(_body(request, acct), "cv-day")
    t = _load(acct)
    idx_s = str(payload.get("idx") or "all")
    if idx_s == "all":
        today_n = len(C.BESIDE["collab_view"].today(t))
        msgs = list(t.get("messages") or [])[:max(0, len(t.get("messages") or []) - today_n)]
        vh = _transcript_html("All archived past-day messages", msgs, acct)
    else:
        hit = next((x for x in _day_slices(t) if str(x[0]) == idx_s), None)
        vh = _transcript_html(f"""Archived day ending {hit[1].get("at", "")}""", hit[4], acct) if hit else C._note("Past day not found.", True)
    return imr.oob(_body(request, acct, viewing=vh), "cv-day")

async def _h_del(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin deletes past days.", True), "cv-msg")
    said = delete_day(payload["acct"], int(payload["idx"]))
    C._changed(imr, "tessa:day")
    return imr.oob(_body(request, payload["acct"], said), "cv-day")

async def _h_purge(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin deletes past days.", True), "cv-msg")
    said = purge_past_days(payload["acct"])
    C._changed(imr, "tessa:day")
    return imr.oob(_body(request, payload["acct"], said), "cv-day")

async def _h_clear_earlier(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin clears archived cut buffers.", True), "cv-msg")
    said = clear_earlier(payload["acct"])
    return imr.oob(_body(request, payload["acct"], said), "cv-day")
