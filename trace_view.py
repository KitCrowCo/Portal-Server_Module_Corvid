"""trace_view.py - agent round trace (run_trace, p_trace) AND compact Collab background tasks + executive status indicator (p_collab_tasks).
Part of Corvid, loaded beside corvid.py (_beside); C is the live view of corvid's globals."""
import json, time

C = None

_HIDDEN_HISTORY: dict = {}   # cid -> cutoff timestamp (Clear history hides finished tasks created before cutoff)

def init(c):
    global C
    C = c
    C.IM.scripts.update({"corvid_collab_clear_history": [_h_clear_history], "corvid_collab_purge_history": [_h_purge_history]})

async def _h_clear_history(request, payload, imr):
    cid = str(payload.get("cid") or "")
    if cid: _HIDDEN_HISTORY[cid] = time.time()
    C._changed(imr, "tessa:tasks")
    return imr.oob(C._note("Cleared finished task history from this view."), "cv-msg")

async def _h_purge_history(request, payload, imr):
    cid, user, n = str(payload.get("cid") or ""), C._user(request), 0
    for r in list(C.AV.director.runs.values()):
        if r.meta.get("state") not in C.LIVE and r.meta.get("started_by") and (r.meta.get("notify_cid") == cid or (C._admin(request) and r.meta.get("owner") == user)) and r.plan.get("id") != "executive_tick":
            try: C.AV.director.remove(r.id); n += 1
            except Exception: pass
    if cid: _HIDDEN_HISTORY.pop(cid, None)
    C._changed(imr, "tessa:tasks", "runs")
    return imr.oob(C._note(f"Deleted {n} finished task run(s) from disk."), "cv-msg")

# --- Reading ---

def _notes(r, *what) -> list:
    f = r.dir / "journal.jsonl"
    return [e for e in map(json.loads, f.read_text().splitlines()) if e["what"] in what] if f.exists() else []

def _placed(e: dict) -> str:
    who = (C.AV.lib.get("provider", e["provider"]) if C.AV.lib.has("provider", e["provider"]) else {}).get("name") or e["provider"]
    need = f""" (needs about {e["need_gb"]} GB)""" if e.get("need_gb") else ""
    warn = f""" <span class="cv-mid" title="{C._esc(e.get("will", ""))}">- sent although its plan says it does not fit</span>""" if e.get("fits") == "try" else ""
    return f"""{C._esc(e["role"])}: {C._esc(e["asset"])} on {C._esc(who)}{need}{" - waits for the machine" if e.get("fits") == "wait" else ""}{warn}"""

def _n(u: dict, *keys) -> int: return int(next((u[k] for k in keys if u.get(k) is not None), 0) or 0)

def about(r) -> str:
    placed = [e for k in _tree(r) for e in _notes(k, "placed")]
    work = [e for k in _tree(r) for e in _notes(k, "work")]
    fit = [e for k in _tree(r) for e in _notes(k, "fit")]
    seen = {}
    for e in placed: seen[(e["role"], e["provider"], e["asset"])] = e
    where = " | ".join(_placed(e) for e in seen.values())
    last, ins, outs = (work[-1].get("usage") or {}) if work else {}, sum(_n(e.get("usage") or {}, "prompt_n", "prompt_tokens", "prompt_eval_count") for e in work), sum(_n(e.get("usage") or {}, "gen_n", "completion_tokens", "eval_count") for e in work)
    win = int(r.data.get("num_ctx") or 0) or (fit[-1].get("window") if fit else 0)
    tokens = f"""last request: {_n(last, "prompt_n", "prompt_tokens", "prompt_eval_count")} tokens in{f" of a {win} window" if win else ""}, {_n(last, "gen_n", "completion_tokens", "eval_count")} out | {len(work)} request(s): {ins} in, {outs} out""" if work else ""
    trimmed = f"""fitted to the window {len(fit)} time(s), the latest keeping {fit[-1].get("messages")} messages""" if fit else ""
    return "".join(C._dim(x) for x in (where, tokens, trimmed) if x)

def _entries(r) -> list:
    f = r.dir / "journal.jsonl"
    return [{**e, "run": r.id} for e in map(json.loads, f.read_text().splitlines()) if e["what"] in ("round", "check")] if f.exists() else []

def _kids(r) -> list: return sorted((k for k in C.AV.director.runs.values() if k.meta.get("parent") == r.id), key=lambda k: k.meta["created"])
def _tree(r) -> list: return [r] + [x for k in _kids(r) for x in _tree(k)]
def _ok(result: str) -> bool: return not result.startswith("error")
def _tokens(u: dict) -> str: return f"""{u.get("prompt_n", "?")} in, {u.get("gen_n", "?")} out""" if u else "no token count reported"
def _label(r, top) -> str: return "this turn" if r is top else r.id.split("~", 1)[-1]
def _id(*parts) -> str: return C._elid("tr-" + "-".join(str(p) for p in parts))

# --- Drawing ---

def _call(c: dict) -> str:
    args = json.dumps(c["arguments"], ensure_ascii=False, indent=1)
    return f"""<details class="sec"><summary><span class="chip {"cv-ok" if _ok(c["result"]) else "cv-bad"}">{C._esc(c["name"] or "unreadable call")}</span> <span class="cv-dim mono">{C._esc(" ".join(args.split())[:140])}</span></summary><div class="quote-block mono cv-log pre-wrap">{C._esc(args)}</div><div class="quote-block mono cv-log pre-wrap">{C._esc(c["result"]) or "(no result recorded)"}</div></details>"""

def _round(e: dict) -> str:
    if e["what"] == "check": return C._note(f"""Goal check {"passed" if e["passed"] else "failed"}{": " + e["feedback"] if e.get("feedback") else ""}""", not e["passed"])
    bad = sum(not _ok(c["result"]) for c in e["calls"])
    calls = f"""{len(e["calls"])} call{"" if len(e["calls"]) == 1 else "s"}""" + (f" ({bad} failed)" if bad else "") if e["calls"] else "no tool call"
    think = f"""<details class="sec"><summary class="cv-dim">Reasoning ({len(e["thinking"])} chars)</summary><div class="quote-block cv-log pre-wrap">{C._esc(e["thinking"])}</div></details>""" if e["thinking"] else ""
    said = f"""<div class="quote-block pre-wrap">{C._esc(e["text"])}</div>""" if e["text"].strip() else ""
    return f"""<details class="sec" id="{_id(e.get("run", ""), e["step"], e["n"])}"><summary>Round {e["n"] + 1} <span class="cv-dim">{C._esc(e["step"])} - {calls} - {e["seconds"]:.1f} s - {_tokens(e["usage"])}</span></summary>{think}{said}{"".join(_call(c) for c in e["calls"])}</details>"""

def run_trace(r, top=None) -> str:
    top = top or r
    kids = "".join(f"""<div class="cv-form"><div class="row"><b class="grow mono">{C._esc(_label(k, top))}</b><span class="chip {C._STATE.get(k.meta["state"], "")}">{C._esc(k.meta["state"])}</span></div>{run_trace(k, top) or C._dim("no agent rounds")}</div>""" for k in _kids(r))
    return "".join(_round(e) for e in _entries(r)) + kids

def progress(r) -> str:
    every = [(k, e) for k in _tree(r) for e in _entries(k) if e["what"] == "round"]
    state = f"""<span class="chip {C._STATE.get(r.meta["state"], "")}">{C._esc(r.meta["state"])}</span>"""
    if not every: return f"""<div class="row">{state}<span class="grow cv-dim">no agent round yet</span></div>{writing(r)}"""
    k, e = max(every, key=lambda ke: ke[1]["t"])
    last = e["calls"][-1] if e["calls"] else None
    tool = f"""{last["name"]} {"ok" if _ok(last["result"]) else "failed"}""" if last else "no tool call"
    return f"""<div class="row">{state}<span class="grow cv-dim">{C._esc(_label(k, r))}: round {e["n"] + 1}, {C._esc(tool)} - {len(every)} rounds in all, the latest {int(time.time() - e["t"])} s ago</span></div>{writing(r)}"""

QUIET_S = 180   # a round that has not moved for this long is shown as such

def doing(r) -> str:
    """One line on the round under way: which one, what the machine does with it, for how long, and whether it still moves."""
    out = []
    for k in _tree(r):
        for w in k.now.values():
            quiet, what = time.time() - w["moved"], {"thinking": "reasoning", "text": "writing"}.get(w["kind"], w["kind"])
            out.append(f"""<span class="{"cv-mid" if quiet > QUIET_S else "cv-dim"}">{C._esc(f"{_label(k, r)}: " if k is not r else "")}round {(_rounds_of(k) or 0) + 1}: {C._esc(what)}{C._esc(f" ({w['say']})" if w["say"] else f", {w['n']:,} pieces" if w["n"] else "")}, {C.BESIDE["status_view"]._fmt_runtime(time.time() - w["t"])}{f" - nothing new for {quiet / 60:.0f} min" if quiet > QUIET_S else ""}</span>""")
    return "<br>".join(out)

def writing(r) -> str:
    """What a run is writing at this moment, reasoning included: a round is in the journal only once it has ended."""
    return (f"""<div>{d}</div>""" if (d := doing(r)) else "") + "".join(f"""<details id="{_id("now", k.id + sid)}" open><summary class="cv-dim">{C._esc(_label(k, r))}: {"reasoning" if w["kind"] == "thinking" else "written"} for {time.time() - w["t"]:.0f} s, {w["n"]:,} pieces</summary><div class="quote-block pre-wrap cv-now-text">{C._esc(w["text"][-1500:])}</div></details>""" for k in _tree(r) for sid, w in k.now.items() if w["text"])

def steps(r) -> str:
    chip = lambda k, v: f"""<span class="chip {C._STATE.get(v, "")}" title="{C._esc(v)}">{C._esc(k)}</span>"""
    return f"""<div class="row" style="gap:.2rem">{"".join(chip(k, v) for k, v in C._step_states(r).items())}</div>"""

def tasks(r) -> str:
    kid = lambda k: f"""<details class="list-row" id="{_id("task", k.id)}" {"open" if k.meta["state"] in C.LIVE else ""}><summary class="row"><b class="mono grow">{C._esc(_label(k, r))}</b><span class="chip {C._STATE.get(k.meta["state"], "")}">{C._esc(k.meta["state"])}</span>{C._btn("Open", "run_view", "ui-btn cv-small", id=k.id)}</summary>{C._dim(C._esc(str(k.data.get("task") or "")[:300]))}{steps(k)}{progress(k)}</details>"""
    return f"""<b>Steps</b>{steps(r)}{("<b>Tasks it handed on</b>" + "".join(kid(k) for k in _kids(r))) if _kids(r) else ""}"""

# --- Panels ---

async def p_trace(c) -> str:
    t = C._current(c.request, c.face, c.tab)
    r = C.AV.director.runs.get(t["pending"]) if t["pending"] else None
    if not r: return f"""<div {C.BESIDE["status_view"]._again(c, 15)}>{C._dim("Nothing has run in this conversation yet.")}</div>"""
    return f"""<div {C.BESIDE["status_view"]._again(c, 2 if r.meta["state"] in C.LIVE else 15)}>{progress(r)}{about(r)}{C._note(r.meta["error"], True) if r.meta.get("error") else ""}{tasks(r)}<details id="{_id("rounds", r.id)}" open><summary><b>Rounds</b></summary>{run_trace(r) or C._dim("This turn made no agent rounds.")}</details><div class="row">{C._btn("Open the run", "run_view", "ui-btn cv-small", id=r.id)}{C._btn("Change ...", "run_edit", "ui-btn cv-small", face=c.face["id"], id=r.id) if r.meta["state"] not in C.LIVE else ""}</div></div>"""

def _rounds_of(r):
    wf = r.dir / "agent" / "work.json"
    if not wf.exists(): return None
    try: return json.loads(wf.read_text()).get("round")
    except Exception: return None

async def p_collab_tasks(c) -> str:
    """Separates Currently Running background tasks from collapsible, clearable Task History + executive loop status."""
    t, user = C._current(c.request, c.face, c.tab), C._user(c.request)
    cid = t["id"]
    cutoff = float(_HIDDEN_HISTORY.get(cid) or 0.0)
    mine = sorted((r for r in C.AV.director.runs.values() if r.meta.get("started_by") and (r.meta.get("notify_cid") == cid or (C._admin(c.request) and r.meta.get("owner") == user)) and r.plan.get("id") != "executive_tick"), key=lambda r: r.meta.get("created", 0), reverse=True)
    live = [r for r in mine if r.meta.get("state") in C.LIVE]
    recent = [r for r in mine if r.meta.get("state") not in C.LIVE and float(r.meta.get("created") or 0) > cutoff][:15]

    def _stream_thinking(r) -> str:
        """Latest thinking/reasoning snippet from this specific stream's journal (kept separate from primary chat)."""
        es = [e for e in _entries(r) if e.get("thinking")]
        if not es: return ""
        txt = es[-1]["thinking"][-2500:]
        return f"""<details id="{_id("sthink", r.id)}"><summary class="cv-dim">Stream reasoning (round {es[-1]["n"] + 1}, {len(es[-1]["thinking"])} chars)</summary><div class="quote-block cv-log pre-wrap">{C._esc(txt)}</div></details>"""

    def row(r):
        st, age = r.meta.get("state", ""), round(time.time() - float(r.meta.get("created") or time.time()))
        rnd = _rounds_of(r)
        slot_s = f"""s{r.meta["branch_slot"]}""" if r.meta.get("branch_slot") is not None else ""
        lbl = r.meta.get("label") or r.meta.get("tool") or r.plan.get("name") or r.id
        meta = " | ".join(x for x in (slot_s, f"{age}s", f"r{rnd}" if rnd is not None else "") if x)
        stop_btn = C._btn("Stop", "run_stop", "ui-btn cv-small cv-danger", face=c.face["id"], id=r.id, now="1") if st in C.LIVE else ""
        now = f"""<div>{doing(r)}</div>""" if st in C.LIVE and r.now else ""
        return f"""<div class="list-row"><div class="row"><b class="grow">{C._esc(lbl[:60])}</b><span class="chip {C._STATE.get(st, "")}">{C._esc(st)}</span><span class="cv-dim">{meta}</span>{C._btn("Open", "run_view", "ui-btn cv-small", id=r.id)}{stop_btn}</div>{now}{f'<div class="cv-bad">{C._esc(str(r.meta["error"])[:180])}</div>' if r.meta.get("error") else ""}{_stream_thinking(r)}</div>"""

    exec_line = ""
    if hasattr(C.AV, "executive"):
        ex = C.AV.executive
        cfg = ex.config()
        note = ex.note()
        exec_line = C._dim(f"""Executive loop (Slot 0): {"on" if cfg.get("enabled", True) else "off"} | cycle {cfg.get("cycle_s") or "auto"}s | ticks {ex._cycle_count}""" + (f""" | note: {C._esc(note[:120])}""" if note and not note.startswith("(first") else ""))

    live_head = f"""<span class="chip {"cv-mid" if live else "cv-ok"}">{len(live)} running</span>"""
    live_body = "".join(row(r) for r in live) or C._dim("No active background tasks.")
    live_box = f"""<details id="cv-collab-live"{" open" if live else ""}><summary class="row">{live_head}<span class="grow cv-dim">{" - " + C._esc(", ".join((r.meta.get("label") or r.meta.get("tool") or r.id)[:28] for r in live[:3])) if live else " - idle"}</span></summary>{exec_line}{live_body}</details>"""

    clear_btn = C._btn("Hide", "collab_clear_history", "ui-btn cv-small", face=c.face["id"], cid=cid, title="Hide finished tasks from this list (keeps run folders)") if recent else ""
    del_btn = C._btn("Delete finished", "collab_purge_history", "ui-btn cv-small cv-danger", face=c.face["id"], cid=cid, confirm="Permanently delete all finished task run folders for this stream from disk?") if recent else ""
    hist_box = f"""<details id="cv-collab-hist" style="margin-top:.3rem"><summary class="row"><span class="cv-dim grow">History ({len(recent)})</span>{clear_btn}{del_btn}</summary>{"".join(row(r) for r in recent) or C._dim("History is empty.")}</details>"""
    return f"""<div {C.BESIDE["status_view"]._again(c, 3 if live else 15)}>{live_box}{hist_box}</div>"""

