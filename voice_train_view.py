"""voice_train_view.py - Lyrebird > Hear and say, "Train a voice of your own (Piper)": recordings of one speaker made into a fast voice on a machine with the voice_train program (Magpie modules/voice_train).
The work is the machine's: its recordings, clips, checkpoints and state are kept there; this page sends the steps (read new recordings, train, make it a voice now, stop) and shows the machine's own record, asking again every 10 s while something runs.
The clips list is for correcting: the unsure ones first, each with its words to fix, a keep mark and Listen."""
import time

C = None
PAGE = 25   # clips shown per page of the list

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_vt_{k}": [f] for k, f in {"prepare": _h_prepare, "train": _h_train, "stop": _h_stop, "export": _h_export, "state": _h_state, "rows": _h_rows, "edit": _h_edit, "listen": _h_listen}.items()})

# --- The machine's record ---

async def _status(p: dict) -> dict:
    try: return await C.PROV.machine(p, "GET", "/info/voice_train_status", timeout=10.0)
    except C.PROV.ProviderError as e: return {"status": "unknown", "error": C.older(e, "say how its voice training goes"), "voices": []}

async def _bases(p: dict) -> list:
    try: return (await C.PROV.machine(p, "GET", "/info/voice_train_bases", timeout=60.0)).get("bases") or []
    except C.PROV.ProviderError: return []

def _form(user: str) -> dict: return C.BESIDE["voice_lab"]._load(user).get("vtrain") or {}
def _keep_form(user: str, f: dict):
    d = C.BESIDE["voice_lab"]._load(user)
    d["vtrain"] = {**(d.get("vtrain") or {}), **f}
    C.BESIDE["voice_lab"]._save(user, d)

# --- The section ---

async def part(request) -> str:
    ms = C.BESIDE["voice_lab"]._machines(request, "voice_train")
    if not ms: return C._dim("No machine trains voices yet: install Voice training (Piper) on one with a GPU and 12 GB or more of memory (Settings > Machines > What each machine runs). It needs speech-to-text installed in the same machine's speech program (for the Whisper model that writes each clip's words).")
    f = _form(C._user(request))
    p = C.AV.lib.get("provider", f["pid"]) if f.get("pid") in {q["id"] for q, _ in ms} else ms[0][0]
    return f"""<div id="cv-vt">{await _body(request, p, f)}</div>"""

async def _body(request, p: dict, f: dict, said: str = "", bad: bool = False) -> str:
    ms, st = C.BESIDE["voice_lab"]._machines(request, "voice_train"), await _status(p)
    voice = f.get("voice") or ""
    v = next((x for x in st.get("voices") or [] if x["voice"] == voice), None)
    sel = C.BESIDE["voice_lab"]._sel("pid", [(q["id"], q.get("name") or q["id"]) for q, _ in ms], p["id"], C._act("vt_state", include="#cv-vt-f") + ' hx-trigger="change"')
    known = "".join(f"""<option value="{C._esc(x["voice"])}">""" for x in st.get("voices") or [])
    head = f"""<form id="cv-vt-f" class="row" style="flex-wrap:wrap" onsubmit="return false"><label>machine {sel}</label><label>voice <input name="voice" list="cv-vt-known" class="module-input" value="{C._esc(voice)}" placeholder="a name: letters, digits, _" {C._act("vt_state", include="#cv-vt-f")} hx-trigger="change"><datalist id="cv-vt-known">{known}</datalist></label></form>"""
    if not voice: return head + C._dim("Name the voice (a new name starts a new one).") + (C._note(said, bad) if said else "")
    run = st.get("running") and st.get("voice") == voice
    return f"""{head}{C._note(said, bad) if said else ""}{_steps(p, voice, v, st, run, f, await _bases(p) if not (v and v.get("checkpoint")) else [])}{_run_html(p, voice, st) if st.get("voice") == voice else ""}<div id="cv-vt-rows">{await _rows_html(p, voice, f.get("which") or "unsure", 0) if v and v.get("clips") else ""}</div>"""

def _steps(p: dict, voice: str, v, st: dict, run: bool, f: dict, bases: list) -> str:
    """The three steps with what each has to work on."""
    v = v or {"clips": 0, "kept": 0, "kept_min": 0, "unsure": 0, "waiting": [], "incoming": f"""(on {p.get("name") or p["id"]}) audio_models/voice_training/{voice}/incoming""", "checkpoint": "", "epoch": 0, "base": {}, "exported": []}
    langs, where = C.BESIDE["voice_lab"]._langs(), C._esc(v["incoming"])
    how = f"""Put recordings of this one speaker (any common audio or video format; other voices and music are better cut out first) into <span class="mono">{where}</span> on the machine (scp is fine), then read them. Each is listened to once, cut into clips of up to 12 s with their words, and listed below."""
    unsure = f""", {v["unsure"]} unsure""" if v["unsure"] else ""
    one = f"""<div class="cv-sec"><b>1. Recordings</b>{C._dim(how)}
        <form id="cv-vt-prep-f" class="row" style="flex-wrap:wrap" onsubmit="return false"><span class="grow">{len(v["waiting"])} new recording(s) waiting{": " + C._esc(", ".join(v["waiting"][:6])) + (" ..." if len(v["waiting"]) > 6 else "") if v["waiting"] else ""}. {v["kept"]} of {v["clips"]} clip(s) kept, {v["kept_min"]} min of speech{unsure}.</span><label>language {C.BESIDE["voice_lab"]._sel("lang", langs, f.get("lang") or "")}</label>{C._btn("Read new recordings", "vt_prepare", pid=p["id"], voice=voice, include="#cv-vt-prep-f", title="Transcribes and cuts every recording not read since it last changed") if not st.get("running") else ""}</form></div>"""
    base_pick = f"""<label>start from {C.BESIDE["voice_lab"]._sel("base", [(b["path"], b["path"]) for b in bases], f.get("base") or "en/en_US/lessac/medium")}</label><label>espeak voice <input name="espeak" class="module-input" value="{C._esc(f.get("espeak") or "en-us")}" style="width:6em" title="The language Piper's phonemes are made in (espeak-ng's name: en-us, en-gb, zh ...)"></label>""" if not v["checkpoint"] else C._dim(f"""Carries on from {C._esc(v["checkpoint"])} (epoch {v["epoch"]}), started from {C._esc((v.get("base") or {}).get("path", "?"))}.""")
    two = f"""<div class="cv-sec"><b>2. Train</b><form id="cv-vt-train-f" class="row" style="flex-wrap:wrap" onsubmit="return false">{base_pick}<label>more epochs {C.BESIDE["voice_lab"]._num("epochs", f.get("epochs") or 1000, "100", "How many more passes over the clips; it can be stopped at any time and carried on later")}</label><label>batch {C.BESIDE["voice_lab"]._num("batch_size", f.get("batch_size") or 16, "1", "Clips per step: lower if the machine runs out of memory")}</label><span class="grow"></span>{C._btn("Train", "vt_train", pid=p["id"], voice=voice, include="#cv-vt-train-f", title="Starts (or carries on) the training on this machine as background work: it goes on without this page") if not st.get("running") else ""}{C._btn("Stop", "vt_stop", "ui-btn cv-danger", pid=p["id"], confirm="Stop? The latest checkpoint is kept; Train carries on from it.") if run else ""}</form>{C._dim("A base voice with a similar voice (same sex, accent) learns faster; the language may differ.") if not v["checkpoint"] else ""}</div>"""
    made = f"""Made: {C._esc(", ".join(v["exported"]))} - in this machine's voice list (Speaking and listening, and Say above).""" if v["exported"] else "Not made yet."
    three = f"""<div class="cv-sec"><b>3. Make it a voice</b><div class="row"><span class="grow cv-dim">{made} Possible while training goes on, to hear how far it has come; the one it replaces is kept beside it.</span>{C._btn("Make it a voice now", "vt_export", pid=p["id"], voice=voice) if v["checkpoint"] else ""}</div></div>"""
    return one + two + three

def _run_html(p: dict, voice: str, st: dict) -> str:
    """The machine's latest run for this voice: what it is doing, its last lines; asks again every 10 s while it runs."""
    run, lines = st.get("running"), st.get("lines") or []
    took = (st.get("ended") or time.time()) - st["started"] if st.get("started") else 0
    what = f"""epoch {st.get("epoch")} of {st.get("epoch_to")}""" if st.get("kind") == "training" else (lines[-1] if lines else "")
    out = f"""<div class="row"><b class="grow">{C._esc(st.get("kind") or "")}: {C._esc(st.get("status", ""))} - {C._esc(str(what))}{f" - {took / 3600:.1f} h" if took > 3600 else f" - {took / 60:.0f} min" if took else ""}</b></div>{C._note(st["error"], True) if st.get("error") else ""}<details><summary class="cv-dim">its last lines</summary><div class="quote-block mono cv-log pre-wrap">{C._esc(chr(10).join(lines[-40:]))}</div></details>"""
    return f"""<div id="cv-vt-run" {C._act("vt_state", pid=p["id"], voice=voice)} hx-trigger="every 10s">{out}</div>""" if run else f"""<div id="cv-vt-run">{out}</div>"""

def _row(p: dict, voice: str, x: dict) -> str:
    """One clip to correct: its words, its keep mark, Listen."""
    rid = f"""#cv-vt-r-{x["id"]}"""
    return f"""<form class="row" id="cv-vt-r-{C._esc(x["id"])}" onsubmit="return false" style="flex-wrap:wrap"><span class="mono cv-dim" style="width:11em">{C._esc(x["id"])} {x["seconds"]} s{" ?" if x.get("unsure") else ""}</span><input name="text" class="module-input grow" value="{C._esc(x["text"])}" {C._act("vt_edit", pid=p["id"], voice=voice, id=x["id"], include=rid)} hx-trigger="change"><label><input type="checkbox" name="keep" value="1"{" checked" if x.get("keep") else ""} {C._act("vt_edit", pid=p["id"], voice=voice, id=x["id"], keep_set="1", include=rid)} hx-trigger="change"> keep</label>{C._btn("Listen", "vt_listen", "ui-btn cv-small", pid=p["id"], voice=voice, id=x["id"])}<span id="cv-vt-play-{C._esc(x["id"])}"></span></form>"""

async def _rows_html(p: dict, voice: str, which: str, offset: int) -> str:
    try: r = await C.PROV.run(p, "voice_train_rows", {"voice": voice, "which": which, "offset": offset, "limit": PAGE})
    except C.PROV.ProviderError as e: return C._note(str(e), True)
    got = r.get("result") or r
    rows = "".join(_row(p, voice, x) for x in got["rows"])
    nav = "".join(C._btn(label, "vt_rows", "ui-btn cv-small", pid=p["id"], voice=voice, which=w, offset=o) for label, w, o in (("Unsure first", "unsure", 0), ("All in order", "all", 0), ("Dropped", "dropped", 0), ("Earlier", which, max(0, offset - PAGE)), ("Later", which, offset + PAGE)) if (label not in ("Earlier", "Later")) or (label == "Earlier" and offset) or (label == "Later" and offset + PAGE < got["total"]))
    return f"""<div class="cv-sec"><b>Clips</b> <span class="cv-dim">{offset + 1}-{min(offset + PAGE, got["total"])} of {got["total"]} ({C._esc(which)}). Words are kept as soon as a box changes; a clip with someone else in it, music or the wrong words: untick keep.</span><div class="row">{nav}</div>{rows}</div>""" if got["total"] else C._dim("No clips in this view.")

# --- Steps ---

async def _redraw(request, imr, payload, said: str = "", bad: bool = False):
    user = C._user(request)
    _keep_form(user, {k: payload[k] for k in ("pid", "voice", "lang", "base", "espeak", "epochs", "batch_size") if k in payload})
    f = _form(user)
    return imr.oob(await _body(request, C.AV.lib.get("provider", f["pid"]), f, said, bad), "cv-vt")

async def _h_state(request, payload, imr): return await _redraw(request, imr, payload)

async def _h_prepare(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    try: await C.PROV.machine(p, "POST", "/run/voice_train_prepare?background=1", {"voice": payload["voice"], "lang": payload.get("lang") or ""}, timeout=30.0)
    except C.PROV.ProviderError as e: return await _redraw(request, imr, payload, str(e), True)
    return await _redraw(request, imr, payload, "Reading the new recordings on the machine: this page follows it.")

async def _h_train(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    body = {"voice": payload["voice"], **{k: payload[k] for k in ("base", "espeak") if payload.get(k)}, **{k: int(payload[k]) for k in ("epochs", "batch_size") if str(payload.get(k) or "").strip()}}
    try: await C.PROV.machine(p, "POST", "/run/voice_train?background=1", body, timeout=120.0)   # the first run fetches its base checkpoint before it answers
    except C.PROV.ProviderError as e: return await _redraw(request, imr, payload, str(e), True)
    return await _redraw(request, imr, payload, "Training on the machine: it goes on without this page; this page follows it.")

async def _h_stop(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    try: r = await C.PROV.machine(p, "POST", "/act/voice_train_stop", {}, timeout=90.0)
    except C.PROV.ProviderError as e: return await _redraw(request, imr, payload, str(e), True)
    return await _redraw(request, imr, payload, r.get("note") or "Stopped: the latest checkpoint is kept.")

async def _h_export(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    try: r = (await C.PROV.run(p, "voice_train_export", {"voice": payload["voice"]})).get("result") or {}
    except C.PROV.ProviderError as e: return await _redraw(request, imr, payload, str(e), True)
    C._recheck(p["id"])   # the machine's voice list has a new voice: asked again so the choices show it
    return await _redraw(request, imr, payload, f"""Made {r.get("voice")} from epoch {r.get("epoch")}: pick it under Say above, or as a conversation's voice.""")

async def _h_rows(request, payload, imr):
    _keep_form(C._user(request), {"which": payload.get("which") or "unsure"})
    return imr.oob(await _rows_html(C.AV.lib.get("provider", payload["pid"]), payload["voice"], payload.get("which") or "unsure", int(payload.get("offset") or 0)), "cv-vt-rows")

async def _h_edit(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    body = {"voice": payload["voice"], "id": payload["id"], **({"keep": bool(payload.get("keep"))} if payload.get("keep_set") else {"text": payload.get("text", "")})}
    try: await C.PROV.run(p, "voice_train_edit", body)
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), f"""cv-vt-play-{payload["id"]}""")
    return imr.oob("<span class='cv-dim'>kept</span>", f"""cv-vt-play-{payload["id"]}""")

async def _h_listen(request, payload, imr):
    p = C.AV.lib.get("provider", payload["pid"])
    try: r = (await C.PROV.run(p, "voice_train_clip", {"voice": payload["voice"], "id": payload["id"]})).get("result") or {}
    except C.PROV.ProviderError as e: return imr.oob(C._note(str(e), True), f"""cv-vt-play-{payload["id"]}""")
    name = f"""vt-{payload["voice"]}-{payload["id"]}.wav"""
    C.MEDIA._keep_audio(C._user(request), name, r["audio_b64"])
    return imr.oob(f"""<audio controls autoplay src="{C._P}/audio/{C._esc(name)}"></audio>""", f"""cv-vt-play-{payload["id"]}""")
