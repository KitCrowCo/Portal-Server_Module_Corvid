"""learn_view.py - what an AI account's stream gives for learning: examples gathered from its stream (the messages before each of its answers, the answer, and the next turn of the person it answered as their reaction), kept day by day in <data>/learning/<account>/<YYYY-MM-DD>.jsonl, each with a place for a judge's score.
An example may be judged by the AI's own model (judge: a score from 0 to 1 by how the person took the answer), and the good ones written out as a training set in the chat form trainers read (export: <data>/learning/<account>/train/<day>.jsonl). Nothing leaves the portal and its own machines. Examples are only ever added; a day's file is removed only by hand.
The training itself is done by a machine with the lora_train program (Magpie modules/lora_train), which is given the whole of that machine while it works. It may take days: what was started is kept here (_train.json), and loop() has it go on whenever the machine was needed for something else, the conversation has been quiet again, or either side restarted. It ends in a new adapter file on that machine; a person adds it to the identity after trying it.
State per account in <data>/learning/<account>/_state.json: "last" (the id of the last answer gathered) and "keep" (how many messages before an answer each example carries)."""
import re, json, time, asyncio

C = None
TRAIN = {"on": False, "pid": "", "model": "", "rank": 16, "epochs": 3, "max_tokens": 2048, "rate": 0.0001, "floor": 0.6, "quiet_min": 30, "hold": False, "sent": False, "held": False, "now": False, "job": "", "last": {}, "note": ""}   # held: paused by hand; now: once without waiting for the quiet; failed_at: the step an earlier fault came at
JUDGING: dict = {}   # account -> how its judging stands
KEEP = 6   # messages before an answer an example carries, until the account's own number is set in the panel

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_learn_{n}": [fn] for n, fn in (("gather", _h_gather), ("keep", _h_keep), ("judge", _h_judge), ("train", _h_train), ("pause", _h_pause), ("on", _h_on))})

# --- Store ---
def _dir(acct: str): return C.DATA / "learning" / acct
def _state(acct: str) -> dict: return json.loads(f.read_text()) if (f := _dir(acct) / "_state.json").exists() else {}
def _save_state(acct: str, s: dict): _dir(acct).mkdir(parents=True, exist_ok=True); C.BI.write_json_atomic(_dir(acct) / "_state.json", s)
def _days(acct: str) -> list: return sorted((f for f in _dir(acct).glob("*.jsonl")), reverse=True) if _dir(acct).exists() else []
def _count(f) -> tuple: return (len(rows := [json.loads(x) for x in f.read_text().splitlines() if x.strip()]), sum(1 for r in rows if r.get("score") is not None))

def gather(acct: str) -> dict:
    """Adds an example for every answer of the account's stream since the last one gathered that already has a reaction (the person's next turn); an answer still waiting for one is left for next time. {"added", "days", "waiting"}."""
    f = C.BESIDE["collab_view"].path(f"stream-{acct}")
    if not f.exists(): return {"added": 0, "days": [], "waiting": 0, "note": f"no stream for {acct} yet"}
    msgs, st = json.loads(f.read_text())["messages"], _state(acct)
    keep, start = int(st.get("keep") or KEEP), next((i + 1 for i, m in enumerate(msgs) if m.get("id") == st.get("last")), 0)
    out, last, waiting = {}, st.get("last"), 0
    for i in range(start, len(msgs)):
        m = msgs[i]
        if m["role"] != "assistant" or not m.get("content"): continue
        react = next((x for x in msgs[i + 1:] if x["role"] == "user" and x.get("with") == m.get("with")), None)   # the reaction comes from the person it answered
        if not react: waiting += 1; break
        ctx = [{"role": x["role"], "content": x.get("content", ""), **({"with": x["with"]} if x.get("with") else {})} for x in msgs[max(0, i - keep):i] if x["role"] in ("user", "assistant")]
        out.setdefault((m.get("timestamp") or time.strftime("%Y-%m-%d"))[:10], []).append({"id": m["id"], "at": m.get("timestamp"), "with": m.get("with"), "project": m.get("project"), "model": m.get("model"), "context": ctx, "answer": m["content"], "reaction": react.get("content", ""), "score": None, "judged_by": None})
        last = m["id"]
    _dir(acct).mkdir(parents=True, exist_ok=True)
    for day, rows in out.items():
        with open(_dir(acct) / f"{day}.jsonl", "a", encoding="utf-8") as fh: fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    _save_state(acct, {**st, "last": last, "keep": keep, "gathered": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {"added": sum(len(r) for r in out.values()), "days": sorted(out), "waiting": waiting}

JUDGE = """Below are a few messages of a conversation, one ANSWER of an assistant in it, and the REACTION: what the person said next. Judge only by the reaction and the answer how good the answer was for that person.
Give one JSON object and nothing else: {"score": a number from 0.0 (wrong, unwanted, had to be corrected) through 0.5 (no sign either way) to 1.0 (just right, taken up or thanked for), "why": "a few words"}"""

async def judge(acct: str, pins: dict, owner: str, most: int = 40) -> dict:
    """Scores the latest examples that have none, at the lowest priority, one after another. {"judged", "left", "error"}."""
    done = left = 0
    for f in _days(acct):
        rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
        for x in rows:
            if x.get("score") is not None: continue
            if done >= most: left += 1; continue
            talk = "\n".join(f"""{m["role"]}: {m["content"][:1500]}""" for m in x["context"])
            rid = await C.AV.start("day_judge", {"messages": [{"role": "system", "content": JUDGE}, {"role": "user", "content": f"""{talk}\n\nANSWER:\n{x["answer"][:4000]}\n\nREACTION:\n{x["reaction"][:1500]}"""}]}, owner=owner, pins=pins, priority=-1)
            if await C.AV.director.wait(rid) != "done": return {"judged": done, "left": left + 1, "error": C.AV.director.runs[rid].meta.get("error", "the judge did not run")}
            got = re.search(r'"score"\s*:\s*([01](?:\.\d+)?|\.\d+)', str(C.AV.director.runs[rid].data.get("text") or ""))
            x.update(score=max(0.0, min(1.0, float(got[1]))) if got else 0.5, judged_by=next(iter((C.AV.director.runs[rid].meta.get("bound") or {}).values()), {}).get("asset", "") if got else "unreadable: taken as neither")
            done += 1
            _write(f, rows)
    return {"judged": done, "left": left, "error": ""}

def _write(f, rows: list):
    tmp = f.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(y, ensure_ascii=False) + "\n" for y in rows), encoding="utf-8")
    tmp.replace(f)

def export(acct: str, floor: float = 0.6) -> dict:
    """Writes the examples scored at least `floor` as one training set, a conversation a line: {"messages": [{"role", "content"}, ...]} ending with the answer. {"file", "count"}."""
    rows = [json.loads(x) for f in reversed(_days(acct)) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    good = [{"messages": [*({"role": m["role"], "content": m["content"]} for m in x["context"]), {"role": "assistant", "content": x["answer"]}]} for x in rows if x.get("score") is not None and x["score"] >= floor]
    f = _dir(acct) / "train" / f"""{time.strftime("%Y-%m-%d")}.jsonl"""
    f.parent.mkdir(parents=True, exist_ok=True)
    _write(f, good)
    return {"file": str(f), "count": len(good)}

# --- Training on a machine ---
def _train_file(acct: str): return _dir(acct) / "_train.json"
def train_of(acct: str) -> dict: return {**TRAIN, **(json.loads(f.read_text()) if (f := _train_file(acct)).exists() else {})}
def _keep_train(acct: str, **kw) -> dict:
    s = {**train_of(acct), **kw}
    _dir(acct).mkdir(parents=True, exist_ok=True)
    C.BI.write_json_atomic(_train_file(acct), s)
    return s

def _machines() -> list: return [(o["p"], {a["name"] for a in o["assets"] if "chat" in (a.get("capabilities") or [])}, o["assets"]) for o in C._offers_now() if any("lora_train" in (a.get("capabilities") or []) for a in o["assets"])]
def _main(acct: str) -> tuple:
    """(its conversation, the machine and model it speaks with, whose runs it makes)."""
    t = C.BESIDE["night_view"]._load(acct)
    return t, (C._pins(C._conv_spec(C.AV.lib.get("face", t["face"]), t=t), t).get("main") or {}) if t else {}, C.BESIDE["night_view"]._person(t) if t else ""

def quiet(acct: str, minutes: float) -> str:
    """"" when nothing is being said or done for this account, else what is."""
    t = C.BESIDE["night_view"]._load(acct)
    if C._working(t): return "an answer is being written"
    if acct in C.BESIDE["night_view"].RUNNING: return "its day is being closed"
    if any(r.meta.get("state") in C.LIVE and r.meta.get("notify_cid") == t["id"] for r in C.AV.director.runs.values()): return "work started from the conversation is still running"
    left = minutes - (time.time() - float(t.get("changed") or 0)) / 60
    return f"""the conversation has to be quiet for {max(1, round(left))} more min""" if left > 0 else ""

def begin(acct: str, by: str = "", **kw) -> str:
    """Notes a training to be done with the judged examples as they are now; loop() sends it. What it cannot do is raised as RuntimeError."""
    was = train_of(acct)
    if was["on"]: raise RuntimeError("a training is not finished yet: let it go on, or end it first")
    out, main = export(acct, float(kw.get("floor", was["floor"]))), _main(acct)[1]
    if out["count"] < 2: raise RuntimeError(f"""{out["count"]} judged example(s) at or above that score: gather and judge first""")
    pid, model = kw.get("pid") or was["pid"], main.get("asset") or ""
    if not (m := next((m for m in _machines() if m[0]["id"] == pid), None)): raise RuntimeError("no machine is chosen for it, or it does not offer training now")
    if model not in m[1]: raise RuntimeError(f"""{m[0].get("name") or pid} does not have {model or "a model for it"}: an adapter is trained on the model file it is for""")
    _keep_train(acct, **{**kw, "pid": pid}, model=model, on=True, sent=False, held=False, now=False, failed_at=0, job="", last={}, file=out["file"], count=out["count"], began=time.time(), by=by, note="")
    return f"""{out["count"]} example(s) for {model} on {m[0].get("name") or pid}"""

ONE = asyncio.Lock()   # one look at a time: the loop and an open panel both take them
async def advance(acct: str):
    async with ONE: await _advance(acct)

async def _advance(acct: str):
    """One look at a training that is to be done: sent when it may start, sent on when it paused and may go on, closed when it is over."""
    s = train_of(acct)
    if not s["on"] or s["held"]: return
    p = C.AV.lib.get("provider", s["pid"])
    phase = "gone"
    if s["job"]:
        try: phase = (j := await C.PROV.machine(p, "GET", f"""/jobs/{s["job"]}""", timeout=15.0)).get("phase", "")
        except C.PROV.ProviderError as e:
            if "no job" not in str(e): return _keep_train(acct, note=f"the machine cannot be asked now: {e}")
        if phase in ("queued", "loading"): return _keep_train(acct, note=f"""waiting on the machine: {j.get("why_queued") or phase}""")
    try: d = await C.PROV.machine(p, "GET", "/info/lora_train_state", timeout=15.0)
    except C.PROV.ProviderError as e: return _keep_train(acct, note=f"the machine cannot be asked now: {e}")
    if not s["sent"]: pass
    elif not (t := next((t for t in d["trainings"] if t["name"] == acct), None)): s = _keep_train(acct, sent=False)   # the machine no longer has it: sent again with its examples
    else:
        over = phase in ("done", "gone")
        s = _keep_train(acct, last={**t, **({"status": "paused"} if t["status"] == "running" and over else {})}, note="")
        if not over: return
        if t["status"] == "failed" and (t.get("step") or 0) > s.get("failed_at", 0): s = _keep_train(acct, failed_at=t["step"], note=f"""went on after a fault at step {t["step"]}: {t["error"]}""")   # it had come further than at the last one: worth going on from its checkpoint
        elif t["status"] in ("done", "failed"):
            _keep_train(acct, on=False, job="", note=f"""{t["result"]["lora"]} is made""" if t["status"] == "done" else "")
            t0, _, user = _main(acct)
            await C._push_changed(user, "tessa:learn")
            if t["status"] == "done": C._spawn(C.BESIDE["status_view"].warm_stream(user, t0["id"]))   # the machine is free again: its model is read in, so the next message starts at once
            return
    if not s["hold"] and not s["now"] and (why := quiet(acct, float(s["quiet_min"]))): return _keep_train(acct, note=" | ".join(x for x in (s["note"].split(" | waits: ")[0] if s["note"].startswith("went on") else "", f"waits: {why}") if x))
    body = {"name": acct, "priority": 0 if s["hold"] else -1, **({} if s["sent"] else {"model": s["model"], "anew": True, "examples": [json.loads(x) for x in open(s["file"], encoding="utf-8") if x.strip()], **{k: s[k] for k in ("rank", "epochs", "max_tokens", "rate")}})}
    try: _keep_train(acct, job=(await C.PROV.machine(p, "POST", "/run/lora_train?background=1", body, timeout=120.0))["job"], sent=True, now=False, note="sent to the machine")
    except C.PROV.ProviderError as e: _keep_train(acct, note=f"the machine did not take it: {e}")

async def loop():
    """Once a minute, every training that is to be done."""
    while True:
        await asyncio.sleep(60)
        for f in (C.DATA / "learning").glob("*/_train.json"):
            try: await advance(f.parent.name)
            except Exception as e: print(f"[learning] {f.parent.name}: {type(e).__name__}: {e}", flush=True)   # one account's broken settings do not stop the others'

def training_on(pid: str) -> str:
    """What to say on a machine that is training an adapter now, "" when it is not."""
    return next((f"""it is learning ({f.parent.name}'s adapter, step {s["last"].get("step") or 0} of {s["last"].get("of") or "?"}); {"it keeps the machine until it is done" if s["hold"] else "a message or Prepare pauses that by itself"}""" for f in (C.DATA / "learning").glob("*/_train.json") if (s := train_of(f.parent.name))["on"] and s["pid"] == pid and s["last"].get("status") == "running"), "") if (C.DATA / "learning").exists() else ""

# --- Panel ---
async def p_learning(c) -> str:
    acct = C.BESIDE["collab_view"]._acct(c.face["id"])
    return f"""<div id="cv-learn">{_body(c.request, acct)}</div>{C.BESIDE["compare_view"].panel(c.request, acct)}"""

def _took(sec: float) -> str: return f"{sec / 86400:.1f} days" if sec >= 172800 else f"{sec / 3600:.1f} h" if sec >= 5400 else f"{sec / 60:.0f} min"

def _train_html(request, acct: str) -> str:
    """The training: its settings and Start, or how the one under way stands; then the adapters made."""
    s, ms, adm = train_of(acct), _machines(), C._admin(request)
    if not ms and not s["on"]: return C._dim("No machine trains adapters yet: install Adapter training (LoRA) on the machine that has the model's file (Corvid > Settings > Machines > What each machine runs).")
    L, made = s["last"], ""
    name = next((m[0].get("name") or s["pid"] for m in ms if m[0]["id"] == s["pid"]), s["pid"])
    num = lambda k, label, tip="", w="4.5rem": f"""<label title="{C._esc(tip)}">{label} <input type="number" name="{k}" value="{s[k]:g}" step="any" min="0" class="module-select" style="width:{w}"></label>"""
    if s["on"]:
        run, pct = L.get("status") == "running", 100 * (L.get("step") or 0) / (L.get("of") or 1)
        left = f"""about {_took(L["left_s"])} of work left""" if L.get("left_s") else ""
        what = " | ".join(str(x) for x in (L.get("said"), f"""step {L["step"]} of {L["of"]}""" if L.get("step") else "", left, f"""{_took(L["worked_s"])} worked""" if L.get("worked_s") else "", f"""loss {L["loss"]}""" if L.get("loss") else "", f"""on unseen examples {L["before"]} before""" if L.get("before") else "", "" if L.get("gpu", True) else "on the processor, not the graphics chip") if x)
        body = f"""<div class="row"><b class="grow">{"Learning" if run else "Waiting"} on {C._esc(name)}: {C._esc(s["model"])}, {s.get("count")} example(s)</b>{C._btn("Pause and keep it", "learn_pause", acct=acct, end="") if run else C._btn("Go on now", "learn_on", acct=acct)}{C._btn("End it", "learn_pause", "ui-btn cv-danger", acct=acct, end="1", confirm="End this training? What it has learnt so far is not made into an adapter.")}</div><progress max="100" value="{pct:.1f}" style="width:100%"></progress>{C._dim(C._esc(what))}{C._note(C._esc(s["note"])) if s["note"] else ""}"""
    else:
        opts = "".join(f"""<option value="{C._esc(m[0]["id"])}"{" selected" if m[0]["id"] == s["pid"] else ""}>{C._esc(m[0].get("name") or m[0]["id"])}</option>""" for m in ms)
        body = f"""<form id="cv-train-f" onsubmit="return false"><div class="cv-night"><label>on <select name="pid" class="module-select">{opts}</select></label>{num("floor", "examples scored at least")}{num("epochs", "times through them")}{num("rank", "size (rank)", "How much the adapter can hold: 8 to 32 is usual")}{num("max_tokens", "tokens per example at most", "A longer one loses its oldest messages. More needs more memory and time", "5.5rem")}{num("rate", "learning rate", "", "6rem")}{num("quiet_min", "goes on after quiet for (min)", "How long nobody has written before the machine is taken again")}<label class="row" title="Nothing else runs on that machine until the training is done, answers included"><input type="checkbox" name="hold" value="1"{" checked" if s["hold"] else ""}> keep the machine until it is done</label></div><div class="row"><span class="grow"></span>{C._btn("Start learning", "learn_train", acct=acct, include="#cv-train-f")}</div></form>""" if adm else ""
        body += C._note(C._esc(f"""The last training failed: {L["error"]} """) + (C._btn("Go on from its last checkpoint", "learn_on", acct=acct) if adm else ""), True) if L.get("status") == "failed" else C._note(C._esc(s["note"])) if s["note"] else ""
        if L.get("status") == "done": made = C._dim(C._esc(f"""{L["result"]["lora"]} on {name}: loss on {L["result"]["held_out"]} examples it never saw {L["result"]["before"]} before, {L["result"]["after"]} after ({"better" if L["result"]["after"] < L["result"]["before"] else "NOT better: do not use it"}), from {L["result"]["examples"]} examples in {_took(L.get("worked_s") or 0)}. To try it beside the others: Compare versions, below. To use it: tick it under Who this AI User is > LoRAs. Untick it to go back."""))
    return f"""{C._dim("The whole machine is used while it learns, however long that takes. " + ("" if s["hold"] else "A message, Prepare, or any other work that is not background pauses it (a checkpoint is kept) and it goes on by itself. Background work given to that machine waits."))}{body}{made}"""

def _body(request, acct: str, note: str = "", bad: bool = False) -> str:
    st, days, adm, s = _state(acct), _days(acct), C._admin(request), train_of(acct)
    counts = [(f, *_count(f)) for f in days]
    rows = "".join(f"""<tr><td class="mono">{f.stem}</td><td>{n}</td><td>{j}</td></tr>""" for f, n, j in counts) or """<tr><td colspan="3" class="cv-dim">none gathered yet</td></tr>"""
    todo = sum(n - j for _, n, j in counts)
    ctl = f"""<form id="cv-learn-f" class="row" style="flex-wrap:wrap" onsubmit="return false">{C._btn("Gather from the stream now", "learn_gather", acct=acct)}{C._btn(f"Judge the {todo} new", "learn_judge", acct=acct) if todo and acct not in JUDGING else ""}<span class="cv-dim">{C._esc(JUDGING.get(acct, ""))}</span><span class="grow"></span><label>messages before each answer <input name="keep" type="number" min="0" step="1" class="module-select" style="width:4rem" value="{int(st.get("keep") or KEEP)}"></label>{C._btn("Set", "learn_keep", acct=acct, include="#cv-learn-f")}</form>""" if adm else ""
    again = f""" {C._act("learn_on", acct=acct, look="1")} hx-trigger="every 20s" """ if s["on"] else ""
    return f"""<div{again}>{C._dim(f"Examples for {C._esc(acct)}'s own adapter, from its stream: the messages before each answer, the answer, and the reaction of the person it answered (their next turn). Kept on this portal in learning/{C._esc(acct)}/, a file a day. Last gathered: {C._esc(st.get('gathered') or 'never')}.")}{C._note(note, bad) if note else ""}{ctl}<table class="cv-tbl"><tr><th>day</th><th>examples</th><th>judged</th></tr>{rows}</table><b>The adapter (LoRA)</b>{_train_html(request, acct)}</div>"""

# --- Intents ---
async def _h_gather(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin gathers learning examples.", True), "cv-msg")
    r = gather(payload["acct"])
    return imr.oob(_body(request, payload["acct"], r.get("note") or f"""{r["added"]} example(s) added{" (" + ", ".join(r["days"]) + ")" if r["days"] else ""}{"; the latest answer waits for a reaction" if r["waiting"] else ""}."""), "cv-learn")

async def _h_keep(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes this.", True), "cv-msg")
    _save_state(payload["acct"], {**_state(payload["acct"]), "keep": max(0, int(payload.get("keep") or KEEP))})
    return imr.oob(_body(request, payload["acct"], "Kept: examples gathered from now on carry that many messages."), "cv-learn")

async def _h_judge(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin has examples judged.", True), "cv-msg")
    acct, (_, main, user) = payload["acct"], _main(payload["acct"])
    async def go():
        JUDGING[acct] = "judging, the latest first: each is one short run of its own model"
        try: r = await judge(acct, {"main": main} if main else None, user, 10 ** 6)
        finally: JUDGING.pop(acct, None)
        if r["error"]: _keep_train(acct, note=f"""judging stopped after {r["judged"]}: {r["error"]}""")
        await C._push_changed(user, "tessa:learn")
    if acct not in JUDGING: C._spawn(go())
    JUDGING.setdefault(acct, "judging")
    return imr.oob(_body(request, acct), "cv-learn")

async def _h_train(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin starts a training.", True), "cv-msg")
    acct = payload["acct"]
    try: said, bad = f"""Set: {begin(acct, C._user(request), pid=payload["pid"], hold=str(payload.get("hold", "")) == "1", **{k: float(payload[k]) for k in ("floor", "epochs", "rate", "quiet_min")}, **{k: int(float(payload[k])) for k in ("rank", "max_tokens")})}.""", False
    except RuntimeError as e: said, bad = f"Not started: {e}.", True
    if not bad: await advance(acct)
    return imr.oob(_body(request, acct, C._esc(said), bad), "cv-learn")

async def _h_pause(request, payload, imr):
    """Pause (goes on when Go on is pressed, or by itself once it was quiet long enough), or the end of it."""
    if not C._admin(request): return imr.oob(C._note("Only a portal admin stops a training.", True), "cv-msg")
    acct, s = payload["acct"], train_of(payload["acct"])
    p, said = C.AV.lib.get("provider", s["pid"]), "Paused: a checkpoint is kept."
    try:
        got = await C.PROV.machine(p, "POST", "/act/lora_train_stop", {}, timeout=30.0)
        if not got.get("stopping") and s["job"]: await C.PROV.machine(p, "POST", f"""/jobs/{s["job"]}/cancel""", {}, timeout=30.0)   # not begun yet: it is taken out of the machine's queue
    except C.PROV.ProviderError as e: said = f"The machine could not be told: {e}"
    _keep_train(acct, on=not payload.get("end"), held=not payload.get("end"), job="", last={**s["last"], "status": "paused"}, note="paused by hand: Go on now takes it up again" if not payload.get("end") else "ended by hand")
    return imr.oob(_body(request, acct, C._esc(said)), "cv-learn")

async def _h_on(request, payload, imr):
    """Go on now, without waiting for the quiet; with look, only how it stands."""
    if not payload.get("look"):
        if not C._admin(request): return imr.oob(C._note("Only a portal admin does this.", True), "cv-msg")
        _keep_train(payload["acct"], on=True, held=False, now=True, failed_at=0)
    if train_of(payload["acct"])["on"]: await advance(payload["acct"])
    return imr.oob(_body(request, payload["acct"]), "cv-learn")
