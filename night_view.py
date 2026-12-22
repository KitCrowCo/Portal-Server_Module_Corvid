"""night_view.py - an AI account's day: where its stream's day begins, starting a new one by hand or every night by itself, and viewing or deleting archived past days' context.
The night (close_day), when switched on per account: once the conversation has been quiet for a while after the set hour, long jobs are waited for or paused; the AI writes a note for the morning; the day is added to its long-term memory if wanted; learning examples are gathered, judged and written out for training, and a training pipeline is run when one is named; the day is archived; the model's server is started afresh if wanted; the new day is read into Slot 1; paused jobs go on. Each step says what it did in the night's log, a step that fails is named there and the rest goes on. Nothing is deleted: every past day stays readable here, and Undo puts the last one back.
Nothing is deleted on Start a new day: it marks where a turn's recall begins (`day_after`, read by `collab_view.today`), gathers learning examples (`learn_view.gather`), and optionally saves a morning note context block (`<account>-morning-<date>`).
For development, admins can now view any archived past day's messages inline, delete a single past day, purge all past days (keeping today untouched), or clear the `earlier` cut buffer."""
import json, time, asyncio
from types import SimpleNamespace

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
            ("night_set", _h_night_set), ("night_now", _h_night_now),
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

# --- The night: the day closed by itself ---

NIGHT = {"auto": False, "at": "04:00", "until": "07:00", "quiet_min": 45, "jobs": "wait", "wait_min": 90, "note": True, "remember": False, "judge": False, "floor": 0.6, "train": "", "restart": False, "warm": True}
RUNNING: dict = {}   # account -> the step its night is at
ASK_NOTE = """[The day is being closed. This is not a message from the person.]
Write the note you will start tomorrow with. It is all you will have of today: the conversation itself is archived and only read again when someone opens it. Write it to yourself, in the first person, as short lines under these heads, leaving out a head with nothing to say:
- Open: what was asked or promised and is not done, with names, files and where it stands
- Decided: what was settled today, and why
- Learned: about the person, the work or the system, that you did not know this morning
- Watch: what may go wrong or needs checking first
Only what was really said or done today. No greeting, no closing."""

def _cfg_file(acct: str): return C.DATA / "night" / f"{acct}.json"
def night_cfg(acct: str) -> dict: return {**NIGHT, **(json.loads(f.read_text()) if (f := _cfg_file(acct)).exists() else {})}
def _save_night(acct: str, **kw):
    _cfg_file(acct).parent.mkdir(parents=True, exist_ok=True)
    C.BI.write_json_atomic(_cfg_file(acct), {**night_cfg(acct), **kw})

def _person(t: dict) -> str: return next((m["with"] for m in reversed(t["messages"]) if m.get("with")), "")   # whom the AI last talked with: whose work the night's runs are
async def _show(acct: str, user: str, whole: bool = False):
    """Puts the night's state (whole: the panel with its days too) into the panel wherever this person has it open."""
    seen = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(username=user, role="admin" if C.ENV["services"]["scope"]["admin"](user) else "user")))
    await C.WS.send_personal_message(f"""<div id="cv-day" hx-swap-oob="innerHTML">{_body(seen, acct)}</div>""" if whole else f"""<div id="cv-night-box" hx-swap-oob="innerHTML">{_night_html(seen, acct)}</div>""", user)

def _minutes(hhmm: str) -> int: return int(hhmm.split(":")[0]) * 60 + int(hhmm.split(":")[1])

def due(acct: str, now: float = None) -> bool:
    """Whether its night begins now: switched on, inside its hours, not done this night, something said since the last one, and nobody has written for a while."""
    cfg, t, lt = night_cfg(acct), _load(acct), time.localtime(now)
    at, a, b = lt.tm_hour * 60 + lt.tm_min, _minutes(cfg["at"]), _minutes(cfg["until"])
    if not cfg["auto"] or acct in RUNNING or not t or not (a <= at < b if a < b else at >= a or at < b): return False
    if (now or time.time()) - float(cfg.get("last") or 0) < 12 * 3600 or not C.BESIDE["collab_view"].today(t) or C._working(t): return False
    return (now or time.time()) - float(t.get("changed") or 0) >= cfg["quiet_min"] * 60

async def close_day(acct: str, by: str = "night") -> list:
    """The night's steps, each with what it did: [{"step", "ok", "said", "s"}]. The log of the last ten nights is kept with the settings."""
    cfg, log, held = night_cfg(acct), [], []
    t = _load(acct)
    user, cid = _person(t), t["id"]
    face = C.AV.lib.get("face", t["face"])
    spec = C._conv_spec(face, t=t)
    ST, pins = C.BESIDE["status_view"], C._pins(spec, t)
    main = {"main": pins["main"]} if pins.get("main") else None
    async def step(name: str, work):
        RUNNING[acct], t0 = name, time.time()
        await _show(acct, user)
        try: ok, said = True, await work()
        except Exception as e: ok, said = False, str(e) if type(e) is RuntimeError else f"{type(e).__name__}: {e}"
        log.append({"step": name, "ok": ok, "said": str(said), "s": round(time.time() - t0, 1)})
        return ok

    async def jobs():
        """Runs started from this conversation: given wait_min to finish, then (or at once) stopped between two steps, their work kept, and taken up again in the morning."""
        mine = lambda: [r for r in C.AV.director.runs.values() if r.meta.get("state") in C.LIVE and r.meta.get("notify_cid") == cid and r.plan.get("id") != "executive_tick"]
        end = time.time() + (cfg["wait_min"] * 60 if cfg["jobs"] == "wait" else 0)
        while mine() and time.time() < end: await asyncio.sleep(10)
        for r in mine():
            C.AV.director.stop(r.id)
            held.append(r.id)
        for rid in held:
            for _ in range(180):
                if C.AV.director.runs[rid].meta["state"] not in C.LIVE: break
                await asyncio.sleep(5)
            else: C.AV.director.stop(rid, now=True)
        held[:] = [r for r in held if C.AV.director.runs[r].meta["state"] != "done"]   # its last step was under way: it is finished, not paused
        return f"{len(held)} paused: {', '.join(held)}" if held else "nothing is left running"

    async def write_note():
        ins, (system, msgs) = ST._stream_inputs(spec, _load(acct), user), ST._arranged_stream_prefix(spec, _load(acct), user)
        rid = await C.AV.start("day_note", {"messages": [{"role": "system", "content": system}, *msgs, {"role": "user", "content": ASK_NOTE}], "num_ctx": int(ins.get("num_ctx") or 32768), "kv_pool": ins.get("kv_pool") or ""}, owner=user, pins=main, priority=0)
        if await C.AV.director.wait(rid) != "done": raise RuntimeError(C.AV.director.runs[rid].meta.get("error") or "no note was written")
        note["text"] = str(C.AV.director.runs[rid].data.get("text") or "").strip()
        return f"""{len(note["text"])} characters"""

    async def remember():
        """The day as it was said, with the note before it, into the identity's own knowledge group: read there with recall or knowledge_ask on any later day."""
        if not (group := C.COLLAB.own(_load(acct))["memory"]): raise RuntimeError("its identity has no long-term memory that a machine offers (Who this AI User is > long-term memory)")
        said = "\n\n".join(f"""[{str(m.get("timestamp") or "")[:16].replace("T", " ")}] {m.get("user_name") or m.get("persona_name") or m["role"]}: {m["content"]}""" for m in C.BESIDE["collab_view"].today(_load(acct)) if m.get("content"))
        rid = await C.AV.start("knowledge_add_text", {"title": f"""{acct} {time.strftime("%Y-%m-%d %H%M")}""", "text": f"{note['text']}\n\n{said}".strip()}, owner=user, pins={"library": {"asset": group}}, priority=-1)
        if await C.AV.director.wait(rid) != "done": raise RuntimeError(C.AV.director.runs[rid].meta.get("error") or "it was not taken in")
        return f"{len(said)} characters handed to {group}, which reads them in its own time"

    async def learn():
        LV = C.BESIDE["learn_view"]
        got = LV.gather(acct)
        j = await LV.judge(acct, main, user) if cfg["judge"] else {}
        if j.get("error"): raise RuntimeError(f"""{got["added"]} gathered, {j["judged"]} judged, then: {j["error"]}""")
        out = LV.export(acct, float(cfg["floor"])) if cfg["judge"] else {}
        return f"""{got["added"]} example(s) gathered""" + (f""", {j["judged"]} judged ({j["left"]} left for the next night), {out["count"]} good ones in {out["file"]}""" if cfg["judge"] else "")

    async def train():
        """The named pipeline is given the training set and the model it is for; the adapter it gives ("lora": a file name) is said here, and a person adds it to the identity after trying it."""
        if cfg["train"] == "@machine": return f"""{C.BESIDE["learn_view"].begin(acct, by, floor=float(cfg["floor"]))}: it begins when the conversation has been quiet, and goes on for as long as it takes (Learning shows it)"""
        out = C.BESIDE["learn_view"].export(acct, float(cfg["floor"]))
        if not out["count"]: return "no judged examples to train on"
        rid = await C.AV.start(cfg["train"], {"examples": out["file"], "model": (pins.get("main") or {}).get("asset", ""), "account": acct}, owner=user, priority=-1, may=C._may_for(user))
        if await C.AV.director.wait(rid) != "done": raise RuntimeError(C.AV.director.runs[rid].meta.get("error") or "the training did not finish")
        return f"""adapter {C.AV.director.runs[rid].data.get("lora") or "(the pipeline named none)"} from {out["count"]} example(s): try it, then add it under Who it is > LoRAs"""

    async def archive():
        r = new_day(acct, note["text"], cfg.get("level") or LEVEL, by)
        if r["note"]: raise RuntimeError(r["note"])
        ST.invalidate_stream_kv(cid, reason="new day started")
        return f"""{r["before"]} message(s) archived{", the note is in place" if note["text"] else ""}"""

    async def restart():
        res = ST.LIVE_RESIDENCY.get(cid) or {}
        if not (pid := res.get("main_pid") or (pins.get("main") or {}).get("provider")): return "it is not known which machine answered last"
        p, asset = C.AV.lib.get("provider", pid), res.get("main_asset") or pins["main"].get("asset")
        if p.get("speaks"): return f"""{p.get("name") or p["id"]} is not a machine whose services can be stopped from here"""
        names = [s["name"] for s in (await C.PROV.machine(p, "GET", "/services", timeout=15.0)).get("services") or [] if s.get("model") == asset and s.get("status") == "up"]
        for n in names: await C.PROV.machine(p, "POST", f"/services/{C.quote(n)}/stop", {}, timeout=120.0)
        return f"""{", ".join(names) or "nothing"} stopped on {p.get("name") or p["id"]}"""

    async def go_on():
        for rid in held: await C.AV.go(rid)
        return f"{len(held)} going on"

    note = {"text": ""}
    try:
        await step("long jobs", jobs)
        if cfg["note"]: await step("morning note", write_note)
        if cfg["remember"]: await step("long-term memory", remember)
        await step("learning examples", learn)
        if cfg["train"]: await step("training", train)
        if cfg["note"] and not note["text"]: log.append({"step": "archive", "ok": False, "said": "the day was left open: without its note it would be gone from the AI's mind", "s": 0})
        elif await step("archive", archive):
            if cfg["restart"]: await step("fresh model server", restart)
            if cfg["warm"]: await step("new day read ahead", lambda: ST.warm_stream(user, cid))
    finally:
        if held: await step("paused jobs", go_on)
        RUNNING.pop(acct, None)
        _save_night(acct, last=time.time(), log=[{"at": time.strftime("%Y-%m-%d %H:%M"), "by": by, "steps": log}, *(night_cfg(acct).get("log") or [])][:10])
        await _show(acct, user, whole=True)
        await C._push_changed(user, "tessa:day", "tessa:status")
    return log

async def night(acct: str, by: str = "night"):
    """close_day, with a night that could not even begin (no model set, a face gone) written in the log as well."""
    try: await close_day(acct, by)
    except Exception as e:
        _save_night(acct, last=time.time(), log=[{"at": time.strftime("%Y-%m-%d %H:%M"), "by": by, "steps": [{"step": "beginning", "ok": False, "said": f"{type(e).__name__}: {e}", "s": 0}]}, *(night_cfg(acct).get("log") or [])][:10])
        raise
    finally: RUNNING.pop(acct, None)

async def loop():
    """Looks once a minute whether an account's night is due."""
    while True:
        await asyncio.sleep(60)
        for f in (C.DATA / "night").glob("*.json"):
            try:
                if due(f.stem): C._spawn(night(f.stem))
            except Exception as e: print(f"[night] {f.stem}: {type(e).__name__}: {e}", flush=True)   # one account's broken settings do not stop the others' nights

def _night_html(request, acct: str) -> str:
    """The night's settings and what the last nights did."""
    cfg, adm = night_cfg(acct), C._admin(request)
    tick = lambda k, label, tip="": f"""<label class="row" title="{C._esc(tip)}"><input type="checkbox" name="{k}" value="1"{" checked" if cfg[k] else ""}> {label}</label>"""
    num = lambda k, label, typ="number", tip="", w="4.5rem": f"""<label title="{C._esc(tip)}">{label} <input type="{typ}" name="{k}" value="{C._esc(cfg[k])}" class="module-select" style="width:{w}"{' step="any" min="0"' if typ == "number" else ""}></label>"""
    trainers = "".join(f"""<option value="{C._esc(p["id"])}"{" selected" if p["id"] == cfg["train"] else ""}>{C._esc(p.get("name") or p["id"])}</option>""" for p in C.AV.lib.list("pipeline") if "examples" in (p.get("params") or {}))
    jobs = "".join(f"""<option value="{v}"{" selected" if v == cfg["jobs"] else ""}>{l}</option>""" for v, l in (("wait", "wait for them, then pause what is left"), ("pause", "pause them at once")))
    form = f"""<form id="cv-night-f" onsubmit="return false"><div class="cv-night">{tick("auto", "<b>Close the day by itself</b>")}{num("at", "from", "time", w="6.5rem")}{num("until", "until", "time", "Not started any more after this hour", "6.5rem")}{num("quiet_min", "once quiet for (min)", tip="How long nobody has written")}
        <label>long jobs <select name="jobs" class="module-select">{jobs}</select></label>{num("wait_min", "wait at most (min)")}
        {tick("note", "it writes a note for the morning", "Placed in its context for the new day. Without a note the day is left open")}{tick("remember", "the day goes into its long-term memory", "The whole conversation of the day, with the note, added to the knowledge group its identity names. The group's model reads it, which takes a while on small machines")}{tick("judge", "it judges its learning examples and writes the good ones out", "One short run of its own model per example, at the lowest priority")}{num("floor", "good from (0-1)")}
        <label title="A machine with Adapter training, or a pipeline that takes the examples file (parameter examples) and gives the adapter's file name (lora). The adapter is never put on by itself">train with <select name="train" class="module-select"><option value="">nothing (examples only)</option><option value="@machine"{" selected" if cfg["train"] == "@machine" else ""}>the machine set under Learning</option>{trainers}</select></label>
        {tick("restart", "start its model server afresh")}{tick("warm", "read the new day ahead")}</div><div class="row">{C._btn("Save", "day_night_set", acct=acct, include="#cv-night-f")}<span class="grow"></span>{C._btn("Close the day now", "day_night_now", acct=acct, confirm="Close this day now, with the steps set here? The conversation is archived (View shows it, Undo brings it back).")}</div></form>""" if adm else C._dim("Only a portal admin sets the night.")
    logs = "".join(f"""<details{" open" if n == 0 else ""}><summary>{C._esc(x["at"])} ({C._esc(x["by"])}){"" if all(s["ok"] for s in x["steps"]) else ' <span class="cv-bad">not all went well</span>'}</summary>{"".join(f'<div class="cv-dim"><b class="{"cv-ok" if s["ok"] else "cv-bad"}">{C._esc(s["step"])}</b> {s["s"]} s: {C._esc(s["said"])}</div>' for s in x["steps"])}</details>""" for n, x in enumerate(cfg.get("log") or []))
    now = f"""<div class="cv-mid">Its night is under way: {C._esc(RUNNING[acct])} ...</div>""" if acct in RUNNING else ""
    return f"""<details class="sec" id="cv-night-{C._elid(acct)}"{" open" if now else ""}><summary><b>The night</b> <span class="cv-dim">{f"closes the day by itself from {C._esc(cfg['at'])}" if cfg["auto"] else "off: a day is closed by hand"}</span></summary>{now}{form}{logs or C._dim("no night yet")}</details>"""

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
    return f"""{C._dim(head)}{C._note(note, bad) if note else ""}{ctl}<div id="cv-night-box">{_night_html(request, acct)}</div><table class="cv-tbl"><tr><th>new day at</th><th>messages</th><th>morning note</th><th>by</th><th>actions</th></tr>{rows}</table>{viewing}{C._dim(store_hint)}"""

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

async def _h_night_set(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin sets the night.", True), "cv-msg")
    acct, on = payload["acct"], lambda k: str(payload.get(k, "")) == "1"
    _save_night(acct, **{k: on(k) for k in ("auto", "note", "remember", "judge", "restart", "warm")}, at=payload.get("at") or NIGHT["at"], until=payload.get("until") or NIGHT["until"], quiet_min=float(payload.get("quiet_min") or 0), wait_min=float(payload.get("wait_min") or 0), floor=float(payload.get("floor") or 0), jobs=payload.get("jobs", "wait"), train=payload.get("train", ""))
    return imr.oob(_body(request, acct, "Saved. " + ("The next night closes the day by itself." if on("auto") else "A day is closed by hand.")), "cv-day")

async def _h_night_now(request, payload, imr):
    acct = payload["acct"]
    if not C._admin(request): return imr.oob(C._note("Only a portal admin closes a day.", True), "cv-msg")
    if acct in RUNNING or not C.BESIDE["collab_view"].today(_load(acct)): return imr.oob(_body(request, acct, "It is under way already." if acct in RUNNING else "Nothing has been said since the day began.", True), "cv-day")
    RUNNING[acct] = "starting"
    C._spawn(night(acct, C._user(request)))
    return imr.oob(_body(request, acct, "Closing the day: its steps show below as they go."), "cv-day")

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
