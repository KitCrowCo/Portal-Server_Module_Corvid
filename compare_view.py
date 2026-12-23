"""compare_view.py - versions of an AI account's own adapter side by side: the same messages answered by each version, shown without their names, and a person says which answer they like best. The votes are counted per version.
A comparison is a file, <data>/learning/<account>/compare/<time>.json: {"versions": [adapter files, "" for none], "items": [{"context", "said", "day", "seen", "answers": {version: text}, "order": [versions as shown], "pick": version | "same" | None}], "status", "note"}. Nothing here puts a version on: that stays with the identity (LoRAs).
Another adapter means loading the model again on its machine, so a comparison goes version by version, at the lowest priority, waits while the conversation is in use, and has the conversation read in again at the end."""
import json, time, random, asyncio

C = None
RUNNING: dict = {}   # account -> what its comparison does now
NONE = "without an adapter"

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_compare_{n}": [fn] for n, fn in (("start", _h_start), ("stop", _h_stop), ("pick", _h_pick), ("go", _h_go), ("look", _h_look))})

# --- Store ---
def _dir(acct: str): return C.BESIDE["learn_view"]._dir(acct) / "compare"
def _files(acct: str) -> list: return sorted(_dir(acct).glob("*.json"), reverse=True)
def _load(f) -> dict: return json.loads(f.read_text(encoding="utf-8"))
def _keep(f, d: dict): f.parent.mkdir(parents=True, exist_ok=True); C.BI.write_json_atomic(f, d)
def _name(v: str) -> str: return v.removesuffix(".gguf") or NONE

def tally(acct: str) -> dict:
    """{version: [liked best, compared]} over every comparison, counted where a person chose."""
    out = {}
    for f in _files(acct):
        for x in _load(f)["items"]:
            if x["pick"] is None: continue
            for v in x["order"]: out.setdefault(v, [0, 0])[1] += 1
            if x["pick"] != "same": out[x["pick"]][0] += 1
    return out

def _versions(acct: str) -> list:
    """The adapters on the machine its model runs on ("" first: none)."""
    main = C.BESIDE["learn_view"]._main(acct)[1]
    return ["", *sorted({a["name"] for o in C._offers_now() if not main.get("provider") or o["p"]["id"] == main["provider"] for a in o["assets"] if "lora" in (a.get("capabilities") or [])}, reverse=True)]

def _examples(acct: str, n: int) -> list:
    """The latest n messages that got an answer, newest first; seen: from a day a training set was written on or before, so it may have been learnt from."""
    L = C.BESIDE["learn_view"]
    last, out = max((f.stem for f in (L._dir(acct) / "train").glob("*.jsonl")), default=""), []
    for f in L._days(acct):
        for x in reversed([json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]):
            if len(out) < n and x["context"] and x["context"][-1]["role"] == "user": out.append({"context": x["context"], "said": x["context"][-1]["content"], "day": f.stem, "seen": f.stem <= last})
    return out

# --- Running ---
async def _run(acct: str, f):
    L, S, rid = C.BESIDE["learn_view"], C.BESIDE["status_view"], ""
    t, main, user = L._main(acct)
    try:
        spec = C._conv_spec(C.AV.lib.get("face", t["face"]), t=t)
        system, ctx = S._core_system_text(spec, t, user), int(S._stream_inputs(spec, t, user).get("num_ctx") or 0)
        d = _load(f)
        now = C.COLLAB.own(t)["loras"]
        for v in sorted(d["versions"], key=lambda v: ([v] if v else []) == now):   # the one in use last: it is loaded when the conversation goes on
            for i, x in enumerate(d["items"]):
                if v in x["answers"]: continue
                while why := L.quiet(acct, 2.0):
                    RUNNING[acct] = f"waits: {why}"
                    await asyncio.sleep(20)
                RUNNING[acct] = f"""{sum(len(y["answers"]) for y in d["items"])} of {len(d["items"]) * len(d["versions"])} answers written"""
                rid = await C.AV.start("chat_turn", {"messages": [{"role": m["role"], "content": m["content"]} for m in x["context"]], "system": system, "loras": [v or "none"], "reach": "none", **({"num_ctx": ctx} if ctx else {})}, owner=user, pins={"main": main}, priority=-1)
                if await C.AV.director.wait(rid) != "done": raise RuntimeError(C.AV.director.runs[rid].meta.get("error") or "the answer was stopped")
                d = _load(f)   # votes may have come in meanwhile
                d["items"][i]["answers"][v] = str(C.AV.director.runs[rid].data.get("text") or "")
                _keep(f, d)
        _keep(f, {**_load(f), "status": "done", "note": ""})
    except asyncio.CancelledError:
        if rid: C.AV.director.stop(rid, now=True)
        _keep(f, {**_load(f), "status": "stopped", "note": "stopped by hand"})
    except Exception as e: _keep(f, {**_load(f), "status": "stopped", "note": f"{type(e).__name__}: {e}"[:400]})
    finally:
        RUNNING.pop(acct, None)
        TASKS.pop(acct, None)
    await C._push_changed(user, "tessa:compare")
    C._spawn(_back(acct, user, t["id"]))

async def _back(acct: str, user: str, cid: str):
    """Its own version again and the conversation read in, unless the comparison goes on meanwhile."""
    await asyncio.sleep(5)
    if acct in RUNNING: return
    try: await C.BESIDE["status_view"].warm_stream(user, cid)
    except Exception as e: print(f"[compare] {acct}: the conversation was not read in again ({e}): Prepare does it", flush=True)

TASKS: dict = {}   # account -> the task that runs its comparison
def _begin(acct: str, f):
    RUNNING[acct] = "starting"
    TASKS[acct] = C._spawn(_run(acct, f))

# --- Panel ---
def _score(acct: str) -> str:
    rows = "".join(f"""<tr><td class="mono">{C._esc(_name(v))}</td><td>{won}</td><td>{of}</td></tr>""" for v, (won, of) in sorted(tally(acct).items(), key=lambda kv: -kv[1][0] / kv[1][1]))
    return f"""<table class="cv-tbl"><tr><th>version</th><th>liked best</th><th>of</th></tr>{rows}</table>""" if rows else ""

def _item(acct: str, f, i: int, x: dict, versions: list, adm: bool) -> str:
    ready = all(v in x["answers"] for v in versions)
    if not ready: return f"""<details class="sec"><summary class="cv-dim">{i + 1}. {C._esc(x["said"][:120])} - {len(x["answers"])} of {len(versions)} answers</summary></details>"""
    label = lambda k, v: f"""Answer {chr(65 + k)}""" + (f""": {C._esc(_name(v))}{" - liked best" if x["pick"] == v else ""}""" if x["pick"] is not None else "")
    like = lambda k, v: C._btn(f"{chr(65 + k)} is best", "compare_pick", "ui-btn cv-small", acct=acct, file=f.stem, i=i, pick=v) if x["pick"] is None and adm else ""
    cells = "".join(f"""<div class="glass" style="padding:.3rem .5rem"><div class="row"><b class="grow">{label(k, v)}</b>{like(k, v)}</div><div class="pre-wrap">{C._esc(x["answers"][v])}</div></div>""" for k, v in enumerate(x["order"]))
    seen = " (from before the last training: it may have learnt from this one)" if x.get("seen") else ""
    same = C._btn("No difference to me", "compare_pick", "ui-btn cv-small", acct=acct, file=f.stem, i=i, pick="same") if x["pick"] is None and adm else ""
    return f"""<details class="sec"{" open" if x["pick"] is None else ""}><summary><b>{i + 1}. {C._esc(x["said"][:160])}</b><span class="cv-dim">{seen}{" - no difference" if x["pick"] == "same" else ""}</span></summary><div class="pre-wrap cv-dim">{C._esc(x["said"]) if len(x["said"]) > 160 else ""}</div><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(16rem,1fr));gap:.4rem">{cells}</div>{same}</details>"""

def _body(request, acct: str, note: str = "", bad: bool = False) -> str:
    adm, files, vs, on = C._admin(request), _files(acct), _versions(acct), acct in RUNNING
    if len(vs) < 2 and not files: return C._dim("Compare versions: the machine its model runs on holds no adapter yet.")
    form = f"""<form id="cv-cmp-f" onsubmit="return false"><div class="row" style="flex-wrap:wrap">{"".join(f'<label class="chip"><input type="checkbox" name="v" value="{C._esc(v) or "-"}"{" checked" if k < 2 else ""}> {C._esc(_name(v))}</label>' for k, v in enumerate(vs))}</div>
               <div class="row" style="flex-wrap:wrap"><label>latest messages to answer again <input type="number" name="n" value="6" min="0" class="module-select" style="width:4rem"></label></div><textarea name="own" class="cm-input" rows="2" placeholder="Your own messages to try, an empty line between two (optional)"></textarea>
               {C._btn("Compare", "compare_start", acct=acct, include="#cv-cmp-f")}</form>{C._dim("Each version means loading its model again, so this takes a while. It waits while you talk, and reads the conversation in again at the end.")}""" if adm and not on else ""
    d = _load(files[0]) if files else None
    items = "".join(_item(acct, files[0], i, x, d["versions"], adm) for i, x in enumerate(d["items"])) if d else ""
    stands = f"""<div class="row"><b class="grow">Comparing: {C._esc(RUNNING[acct])}</b>{C._btn("Stop", "compare_stop", "ui-btn cv-danger", acct=acct) if adm else ""}</div>""" if on else ""
    rest = f"""<div class="row">{C._note(f"Not finished: {d['note'] or 'the portal was restarted'}", True)}{C._btn("Go on", "compare_go", acct=acct) if adm else ""}</div>""" if d and not on and d["status"] != "done" else ""
    again = f""" {C._act("compare_look", acct=acct)} hx-trigger="every 20s" """ if on else ""
    return f"""<div{again}><b>Compare versions</b>{C._note(note, bad) if note else ""}{stands}{rest}{_score(acct)}{items}<details class="sec"{"" if d else " open"}><summary>New comparison</summary>{form or C._dim("One is running." if on else "Only a portal admin starts one.")}</details></div>"""

def panel(request, acct: str) -> str: return f"""<div id="cv-compare">{_body(request, acct)}</div>"""

# --- Intents ---
def _show(request, imr, acct: str, note: str = "", bad: bool = False): return imr.oob(_body(request, acct, note, bad), "cv-compare")

async def _h_start(request, payload, imr):
    acct = payload["acct"]
    if not C._admin(request): return _show(request, imr, acct, "Only a portal admin starts a comparison.", True)
    if acct in RUNNING: return _show(request, imr, acct)
    if not C.BESIDE["learn_view"]._main(acct)[0]: return _show(request, imr, acct, "It has no conversation yet, so no model of its own.", True)
    got = payload.get("v") or []
    vs = ["" if v == "-" else v for v in ([got] if isinstance(got, str) else got)]
    own = [{"context": [{"role": "user", "content": p.strip()}], "said": p.strip(), "day": "", "seen": False} for p in str(payload.get("own") or "").replace("\r\n", "\n").split("\n\n") if p.strip()]
    items = own + _examples(acct, int(float(payload.get("n") or 0)))
    if len(vs) < 2: return _show(request, imr, acct, "Tick at least two versions.", True)
    if not items: return _show(request, imr, acct, "Nothing to answer: write a message, or gather examples first.", True)
    f = _dir(acct) / f"""{time.strftime("%Y%m%d-%H%M%S")}.json"""
    _keep(f, {"versions": vs, "items": [{**x, "answers": {}, "order": random.sample(vs, len(vs)), "pick": None} for x in items], "status": "running", "note": ""})
    _begin(acct, f)
    return _show(request, imr, acct)

async def _h_stop(request, payload, imr):
    if C._admin(request) and (t := TASKS.get(payload["acct"])): t.cancel()
    await asyncio.sleep(0.2)
    return _show(request, imr, payload["acct"])

async def _h_go(request, payload, imr):
    if C._admin(request) and payload["acct"] not in RUNNING: _begin(payload["acct"], _files(payload["acct"])[0])
    return _show(request, imr, payload["acct"])

async def _h_look(request, payload, imr): return _show(request, imr, payload["acct"])

async def _h_pick(request, payload, imr):
    if not C._admin(request): return _show(request, imr, payload["acct"], "Only a portal admin votes here.", True)
    f = next(x for x in _files(payload["acct"]) if x.stem == payload["file"])
    d = _load(f)
    d["items"][int(payload["i"])]["pick"] = payload["pick"]
    _keep(f, d)
    return _show(request, imr, payload["acct"])
