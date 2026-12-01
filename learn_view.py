"""learn_view.py - what an AI account's stream gives for learning: examples gathered from its stream (the messages before each of its answers, the answer, and the next turn of the person it answered as their reaction), kept day by day in <data>/learning/<account>/<YYYY-MM-DD>.jsonl, each with a place for a judge's score.
This is the structure training will be plugged into: nothing is trained, judged or sent anywhere here (training: issues I-178, I-210). Gathering happens only when asked - the panel's button, or the corvid service learning_gather (a schedule, the night step). Examples are only ever added; a day's file is removed only by hand.
State per account in <data>/learning/<account>/_state.json: "last" (the id of the last answer gathered) and "keep" (how many messages before an answer each example carries)."""
import json, time

C = None
KEEP = 6   # messages before an answer an example carries, until the account's own number is set in the panel

def init(c):
    global C
    C = c
    C.IM.scripts.update({f"corvid_learn_{n}": [fn] for n, fn in (("gather", _h_gather), ("keep", _h_keep))})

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

# --- Panel ---
async def p_learning(c) -> str: return f"""<div id="cv-learn">{_body(c.request, C.BESIDE["collab_view"]._acct(c.face["id"]))}</div>"""

def _body(request, acct: str, note: str = "") -> str:
    st, days = _state(acct), _days(acct)
    rows = "".join(f"""<tr><td class="mono">{f.stem}</td><td>{n}</td><td>{j}</td></tr>""" for f in days for n, j in [_count(f)]) or """<tr><td colspan="3" class="cv-dim">none gathered yet</td></tr>"""
    ctl = f"""<form id="cv-learn-f" class="row" onsubmit="return false">{C._btn("Gather from the stream now", "learn_gather", acct=acct)}<span class="grow"></span><label>messages before each answer <input name="keep" type="number" min="0" step="1" class="module-select" style="width:4rem" value="{int(st.get("keep") or KEEP)}"></label>{C._btn("Set", "learn_keep", acct=acct, include="#cv-learn-f")}</form>""" if C._admin(request) else ""
    return f"""{C._dim(f"Examples for {C._esc(acct)}'s own adapter, from its stream: the messages before each answer, the answer, and the reaction of the person it answered (their next turn). Kept on this portal in learning/{C._esc(acct)}/, a file a day. Last gathered: {C._esc(st.get('gathered') or 'never')}.")}{C._note(note) if note else ""}{ctl}<table class="cv-tbl"><tr><th>day</th><th>examples</th><th>judged</th></tr>{rows}</table>{C._dim("Not built yet: the judge that scores each example from its reaction, and the training that turns judged examples into a new adapter version (kept beside the old, applied only if it does no worse). Gathering is ready for them; a schedule or the night step can call it (service corvid.learning_gather).")}"""

# --- Intents ---
async def _h_gather(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin gathers learning examples.", True), "cv-msg")
    r = gather(payload["acct"])
    return imr.oob(_body(request, payload["acct"], r.get("note") or f"""{r["added"]} example(s) added{" (" + ", ".join(r["days"]) + ")" if r["days"] else ""}{"; the latest answer waits for a reaction" if r["waiting"] else ""}."""), "cv-learn")

async def _h_keep(request, payload, imr):
    if not C._admin(request): return imr.oob(C._note("Only a portal admin changes this.", True), "cv-msg")
    _save_state(payload["acct"], {**_state(payload["acct"]), "keep": max(0, int(payload.get("keep") or KEEP))})
    return imr.oob(_body(request, payload["acct"], "Kept: examples gathered from now on carry that many messages."), "cv-learn")
