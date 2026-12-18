"""avatar_view.py - Generic AI entity avatar integration for Corvid & Aviary.

Responsibilities (4-layer split, all OFF by default):
- Identity (`identity.avatar_*`): links visual preset, level (1-4), palette, 3D model, and stream ID to an AI identity.
- Window (`window.avatar_ui`, `window.avatar_height`, `window.avatar_collapsed`, `window.avatar_provider`): per-user
  display mode (`off`, `chat_top` collapsible ~1/4-screen strip over chat, `workspace_top` collapsible strip below
  view tabs, or `overlay` click-through transparent no-BG layer over the working area).
- Operations (`input.avatar_engine`, `input.avatar_exec_sync`, `input.avatar_model`, `input.avatar_min_interval`,
  `input.avatar_id_slot`): off by default; supports `lifecycle` (0 LLM tokens + TTS lip-sync), `chunked_decide`
  (System One / small model per sentence chunk), and `chunked_slot` (recycled short-context micro-stream on the
  entity's own model).
- Same-origin HTTP + WebSocket reverse proxy (`/module/corvid/avatar/<pid>/...`) so LAN, WireGuard, and HTTPS
  mobile PWA clients embed Portal Avatar with zero mixed-content errors and zero extra exposed ports.
"""
import re, json, time, asyncio, httpx
from urllib.parse import quote, urlencode
from fastapi import Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, HTMLResponse

C = None
_TASKS = set()
_SYNCED_FP: dict = {}        # (pid, stream_id) -> identity visual fingerprint already pushed
_LAST_STATE: dict = {}       # stream_id -> {"action", "emotion", "intensity", "thought", "t"}
_SETTLE_TASKS: dict = {}     # stream_id -> asyncio.Task (returns to idle after turn ends)

VALID_ACTIONS = ("idle", "listening", "thinking", "speaking", "working", "wave", "nod", "shake_head", "point", "celebrate", "bow", "sit_desk", "walk", "nap")
VALID_EMOTIONS = ("neutral", "happy", "curious", "focused", "amused", "concerned", "excited", "sleepy", "surprised", "shy")
_SENT_END = re.compile(r"\n+|(?<=[.!?\u2026])[\"')\]]*[ \t]+|(?<=[\u3002\uff01\uff1f\uff1b])[\u201d\u300d\u300f\uff09]*")
_JSON_OBJ = re.compile(r"\{[^{}]*\}", re.S)

REACTOR_SYSTEM = """You drive an AI entity's live visual avatar from short streamed chunks of its reply or executive loop events.
Output ONLY one compact JSON object with keys:
- "action": one of idle, listening, thinking, speaking, working, wave, nod, shake_head, point, celebrate, bow, sit_desk, walk, nap
- "emotion": one of neutral, happy, curious, focused, amused, concerned, excited, sleepy, surprised, shy
- "emotion_intensity": float 0.25 to 1.0
- "thought": optional very short status phrase (<= 48 chars, or "" to clear)
Pick subtle, natural shifts. Do not output prose or markdown fences."""


def _spawn(coro):
    t = asyncio.create_task(coro)
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)
    return t


def init(c):
    global C
    C = c
    C.IM.scripts.update({
        "corvid_avatar_ui": [_h_avatar_ui],
        "corvid_avatar_sync": [_h_avatar_sync],
    })


# --- Provider discovery & cached catalogues (functional, capability-based, never hardcoded ports) ---

def avatar_providers() -> list:
    """Registered Aviary providers offering `avatar_command` (or using an `avatar` translator)."""
    out, seen = [], set()
    for o in C._offers_now():
        p = o["p"]
        if any("avatar_command" in (a.get("capabilities") or []) for a in (o.get("assets") or [])):
            out.append(p); seen.add(p["id"])
    for p in C.AV.lib.list("provider"):
        if p["id"] in seen: continue
        if "avatar" in str(p.get("speaks") or "").lower():
            out.append(p); seen.add(p["id"])
    return out


def resolve_provider(t: dict = None, user: str = "", explicit_pid: str = "") -> dict:
    """Resolves the active Avatar provider dict (`{id, name, url, ...}`), or `{}` if none registered."""
    pid = str(explicit_pid or "").strip()
    if not pid and t is not None:
        pid = str(C.COLLAB.window(t, user).get("avatar_provider") or "").strip()
    if pid and C.AV.lib.has("provider", pid):
        return C.AV.lib.get("provider", pid)
    provs = avatar_providers()
    return provs[0] if provs else {}


def _base_url(p: dict) -> str:
    return str((p or {}).get("url") or "").strip().rstrip("/")


async def _fetch_json(url: str, timeout: float = 4.0) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as cli:
        r = await cli.get(url)
        r.raise_for_status()
        return r.json()


def _cached_list(p: dict, kind: str, path: str, list_key: str) -> list:
    if not p or not _base_url(p): return []
    key = f"""{p["id"]}:avatar:{kind}"""
    cur = (getattr(C.AV.seen, "data", {}) or {}).get(key, {}).get("value")
    ttl = 120.0 if cur else 8.0
    url = f"""{_base_url(p)}{path}"""
    got = C.AV.seen.get(key, lambda u=url, lk=list_key: _fetch_list(u, lk), ttl)["value"]
    return got if isinstance(got, list) else []


async def _fetch_list(url: str, list_key: str) -> list:
    d = await _fetch_json(url, timeout=5.0)
    v = d.get(list_key) if isinstance(d, dict) else d
    return v if isinstance(v, list) else []


def cat_providers() -> list:
    return [{"value": p["id"], "label": p.get("name") or p["id"], "says": _base_url(p)} for p in avatar_providers()]


def cat_presets(t: dict = None, user: str = "") -> list:
    p = resolve_provider(t, user)
    items = _cached_list(p, "presets", "/api/presets", "presets")
    return [{"value": x["id"], "label": x.get("name") or x["id"], "says": f"""L{x.get("level", "?")} ({x.get("source", "shipped")})"""} for x in items if isinstance(x, dict) and x.get("id")]


def cat_palettes(t: dict = None, user: str = "") -> list:
    p = resolve_provider(t, user)
    items = _cached_list(p, "palettes", "/api/palettes", "palettes")
    return [{"value": x["id"], "label": x.get("name") or x["id"], "says": x.get("source", "shipped")} for x in items if isinstance(x, dict) and x.get("id")]


def cat_models(t: dict = None, user: str = "") -> list:
    p = resolve_provider(t, user)
    items = _cached_list(p, "models", "/api/models", "models")
    return [{"value": x["name"], "label": x["name"], "says": f"""{max(1, int(x.get("size", 0)) // 1024)} KB ({x.get("source", "shipped")})"""} for x in items if isinstance(x, dict) and x.get("name")]


# --- Config helpers (4-layer read) ---

def stream_id_of(t: dict) -> str:
    ident = C.COLLAB.ident_of(t) if C.COLLAB.is_stream(t.get("id", "")) else {}
    custom = str(ident.get("avatar_stream") or "").strip()
    raw = custom or str(t.get("ai") or ident.get("account") or t.get("id") or "default")
    return re.sub(r"[^a-zA-Z0-9_\-]", "_", raw)[:48] or "default"


def ui_config(t: dict, user: str) -> dict:
    w = C.COLLAB.window(t, user) if t else {}
    mode = str(w.get("avatar_ui") or "off").strip().lower()
    if mode not in ("off", "chat_top", "workspace_top", "overlay"): mode = "off"
    h_raw = w.get("avatar_height")
    height = max(14, min(50, int(h_raw))) if h_raw not in (None, "") else 24
    return {
        "mode": mode,
        "height": height,
        "collapsed": bool(w.get("avatar_collapsed", False)),
        "provider": str(w.get("avatar_provider") or "").strip(),
    }


def engine_config(t: dict) -> dict:
    ins = (t.get("inputs") or {}) if t else {}
    eng = str(ins.get("avatar_engine") or "off").strip().lower()
    if eng not in ("off", "lifecycle", "chunked_decide", "chunked_slot"): eng = "off"
    iv = ins.get("avatar_min_interval")
    min_iv = max(0.5, min(15.0, float(iv))) if iv not in (None, "") else 1.8
    sl = ins.get("avatar_id_slot")
    id_slot = int(sl) if sl not in (None, "") else -1
    return {
        "engine": eng,
        "exec_sync": bool(ins.get("avatar_exec_sync", True)),
        "model": str(ins.get("avatar_model") or "").strip(),
        "min_interval": min_iv,
        "id_slot": id_slot,
    }


def is_engine_active(t: dict) -> bool:
    return bool(t and engine_config(t)["engine"] != "off" and resolve_provider(t))


# --- Non-blocking Avatar HTTP commands + Identity visual sync ---

async def send_command(p: dict, payload: dict, timeout: float = 3.0) -> bool:
    base = _base_url(p)
    if not base: return False
    try:
        async with httpx.AsyncClient(timeout=timeout) as cli:
            r = await cli.post(f"{base}/api/command", json=payload)
            return r.status_code < 400
    except Exception:
        return False


async def send_speak(p: dict, sid: str, text: str, emotion: str = "") -> bool:
    base = _base_url(p)
    if not base or not str(text or "").strip(): return False
    body = {"stream_id": sid, "text": str(text)[:400]}
    if emotion in VALID_EMOTIONS: body["emotion"] = emotion
    try:
        async with httpx.AsyncClient(timeout=3.0) as cli:
            r = await cli.post(f"{base}/api/speak", json=body)
            return r.status_code < 400
    except Exception:
        return False


async def sync_identity(t: dict, user: str = "", force: bool = False) -> bool:
    """Applies the entity's linked Identity visuals (`avatar_preset`, `avatar_level`, `avatar_palette`,
    `avatar_model_3d`, and display `name`) to the Avatar service once per fingerprint."""
    p = resolve_provider(t, user)
    base = _base_url(p)
    if not base: return False
    ident = C.COLLAB.ident_of(t) if C.COLLAB.is_stream(t.get("id", "")) else {}
    sid = stream_id_of(t)
    preset = str(ident.get("avatar_preset") or "").strip()
    level = str(ident.get("avatar_level") or "").strip()
    palette = str(ident.get("avatar_palette") or "").strip()
    model3d = str(ident.get("avatar_model_3d") or "").strip()
    disp = str(ident.get("name") or t.get("title") or "AI").strip()
    fp = f"{preset}|{level}|{palette}|{model3d}|{disp}"
    if not force and _SYNCED_FP.get((p["id"], sid)) == fp:
        return True
    try:
        async with httpx.AsyncClient(timeout=5.0) as cli:
            if preset:
                await cli.post(f"""{base}/api/presets/{quote(preset)}/load?stream_id={quote(sid)}""")
            if palette:
                await cli.post(f"""{base}/api/palettes/{quote(palette)}/apply?stream_id={quote(sid)}""")
            cmd = {"stream_id": sid, "name": disp}
            if level in ("1", "2", "3", "4"): cmd["level"] = int(level)
            if model3d: cmd["appearance_human"] = {"model_3d": model3d}
            await cli.post(f"{base}/api/command", json=cmd)
        _SYNCED_FP[(p["id"], sid)] = fp
        return True
    except Exception:
        return False


def on_settings_changed(user: str, cid: str, key: str):
    """Clears cached visual fingerprint when an avatar identity setting changes."""
    if key.startswith("avatar_"):
        _SYNCED_FP.clear()


# --- Same-Origin HTTP + WebSocket Reverse Proxy (Zero Mixed-Content on Mobile PWA / HTTPS) ---

def _proxy_shim_js(prefix: str) -> str:
    return f"""<script>(function(){{var P={json.dumps(prefix)};function rw(u){{if(typeof u!=='string')return u;if(u.indexOf(P)===0)return u;if(u.indexOf('/api/')===0||u.indexOf('/models/')===0||u.indexOf('/static/')===0)return P+u;return u;}}var of=window.fetch;if(of){{window.fetch=function(i,n){{return of(typeof i==='string'?rw(i):i,n);}};}}var OW=window.WebSocket;if(OW){{window.WebSocket=function(u,pr){{try{{var x=new URL(u,location.href);if(x.pathname==='/ws'||x.pathname.indexOf('/ws?')===0){{x.pathname=P+'/ws';u=x.toString();}}}}catch(e){{}}return pr!==undefined?new OW(u,pr):new OW(u);}};window.WebSocket.prototype=OW.prototype;}}}})();</script>"""


def rewrite_proxied_html(html_text: str, prefix: str) -> str:
    """Rewrites root-relative `/static/` asset URLs and injects the fetch/WebSocket prefix shim into proxied Avatar HTML."""
    out = html_text.replace('href="/static/', f'href="{prefix}/static/').replace('src="/static/', f'src="{prefix}/static/')
    shim = _proxy_shim_js(prefix)
    if "<head>" in out: return out.replace("<head>", f"<head>{shim}", 1)
    return shim + out


async def proxy_http(request: Request, pid: str, path: str) -> Response:
    """Same-origin HTTP proxy for Portal Avatar assets, `/embed`, `/stage`, `/api/*`, and `/models/*`."""
    p = C.AV.lib.get("provider", pid) if C.AV.lib.has("provider", pid) else resolve_provider()
    base = _base_url(p)
    if not base: return HTMLResponse("Avatar service provider is not configured.", status_code=503)
    rel = path.lstrip("/")
    qs = str(request.url.query or "")
    target = f"""{base}/{rel}{"?" + qs if qs else ""}"""
    body = await request.body()
    hdrs = {}
    if ct := request.headers.get("content-type"): hdrs["content-type"] = ct
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as cli:
            r = await cli.request(request.method, target, content=body if body else None, headers=hdrs)
    except Exception as e:
        return HTMLResponse(f"""<div style="font-family:sans-serif;padding:.6rem;color:#cbd5e1;font-size:.8rem">Avatar service unreachable ({C._esc(type(e).__name__)}).</div>""", status_code=502)
    ctype = r.headers.get("content-type", "application/octet-stream")
    if "text/html" in ctype.lower():
        prefix = f"""{C._P}/avatar/{quote(p["id"])}"""
        return HTMLResponse(rewrite_proxied_html(r.text, prefix), status_code=r.status_code)
    out_h = {}
    if cc := r.headers.get("cache-control"): out_h["cache-control"] = cc
    return Response(content=r.content, status_code=r.status_code, media_type=ctype.split(";", 1)[0], headers=out_h)


async def proxy_ws(websocket: WebSocket, pid: str):
    """Same-origin WebSocket relay to Portal Avatar `/ws` (falls back cleanly if upstream or `websockets` is absent)."""
    await websocket.accept()
    p = C.AV.lib.get("provider", pid) if C.AV.lib.has("provider", pid) else resolve_provider()
    base = _base_url(p)
    if not base:
        await websocket.close(code=1013)
        return
    try:
        import websockets
    except ImportError:
        await websocket.close(code=1013)
        return
    ws_base = re.sub(r"^http", "ws", base, count=1)
    qs = str(websocket.url.query or "")
    up_url = f"""{ws_base}/ws{"?" + qs if qs else ""}"""
    try:
        async with websockets.connect(up_url, open_timeout=5.0, close_timeout=2.0) as up:
            async def c2u():
                try:
                    while True:
                        msg = await websocket.receive_text()
                        await up.send(msg)
                except (WebSocketDisconnect, Exception):
                    pass

            async def u2c():
                try:
                    async for msg in up:
                        if isinstance(msg, bytes): await websocket.send_bytes(msg)
                        else: await websocket.send_text(msg)
                except Exception:
                    pass

            t1, t2 = asyncio.create_task(c2u()), asyncio.create_task(u2c())
            done, pending = await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
            for pt in pending: pt.cancel()
    except Exception:
        try: await websocket.close(code=1011)
        except Exception: pass


# --- UI Rendering: Collapsible Top Strip (`chat_top` / `workspace_top`) & No-BG Working-Area Overlay ---

def _embed_src(p: dict, t: dict, overlay: bool) -> str:
    ident = C.COLLAB.ident_of(t) if C.COLLAB.is_stream(t.get("id", "")) else {}
    q = {"stream_id": stream_id_of(t), "mode": "overlay" if overlay else "call"}
    if ident.get("avatar_preset"): q["preset"] = str(ident["avatar_preset"])
    if ident.get("avatar_level") in ("1", "2", "3", "4", 1, 2, 3, 4): q["level"] = str(ident["avatar_level"])
    return f"""{C._P}/avatar/{quote(p["id"])}/embed?{urlencode(q)}"""


def render_slot(face_id: str, t: dict, user: str, slot: str) -> str:
    """Renders the collapsible avatar drawer or no-BG overlay for `slot` (`chat_top`, `workspace_top`, or `overlay`).
    Returns empty string immediately when `window.avatar_ui` is off or assigned to another slot."""
    if not t: return ""
    cfg = ui_config(t, user)
    if cfg["mode"] != slot: return ""
    p = resolve_provider(t, user, cfg["provider"])
    ident = C.COLLAB.ident_of(t) if C.COLLAB.is_stream(t.get("id", "")) else {}
    name = str(ident.get("name") or t.get("title") or "AI")
    cid = t["id"]
    eng = engine_config(t)["engine"]
    eng_chip = f"""<span class="chip cv-ok">{C._esc(eng)}</span>""" if eng != "off" else """<span class="chip">stream off</span>"""

    if not p:
        return f"""<div id="cv-avatar-{slot}" class="cv-avatar-drawer cv-avatar-collapsed"><div class="cv-avatar-bar"><b class="grow">{C._esc(name)} Avatar</b><span class="cv-dim">No Avatar service registered (Parrot &gt; Other servers)</span>{C._btn("Hide", "avatar_ui", "ui-btn cv-small", face=face_id, cid=cid, mode="off")}</div></div>"""

    _spawn(sync_identity(t, user))
    src = _embed_src(p, t, overlay=(slot == "overlay"))
    coll = cfg["collapsed"]
    tog_lbl = "&#x25BE; Show" if coll else "&#x25B4; Fold"
    tog_btn = C._btn(tog_lbl, "avatar_ui", "ui-btn cv-small", face=face_id, cid=cid, toggle_collapse="1", title="Collapse or expand avatar")
    m_btns = (
        (C._btn("Chat", "avatar_ui", "ui-btn cv-small", face=face_id, cid=cid, mode="chat_top", title="Dock above chat") if slot != "chat_top" else "")
        + (C._btn("Top", "avatar_ui", "ui-btn cv-small", face=face_id, cid=cid, mode="workspace_top", title="Dock below top tabs over workspace") if slot != "workspace_top" else "")
        + (C._btn("Overlay", "avatar_ui", "ui-btn cv-small", face=face_id, cid=cid, mode="overlay", title="Transparent no-BG overlay over working area") if slot != "overlay" else "")
        + C._btn("&#x2715;", "avatar_ui", "ui-btn cv-small", face=face_id, cid=cid, mode="off", title="Turn off avatar display")
    )

    if slot == "overlay":
        cls = "cv-avatar-overlay cv-avatar-collapsed" if coll else "cv-avatar-overlay"
        frame = "" if coll else f"""<iframe class="cv-avatar-frame" src="{C._esc(src)}" title="{C._esc(name)} avatar" allow="autoplay"></iframe>"""
        return f"""<div id="cv-avatar-overlay" class="{cls}"><div class="cv-avatar-ov-bar"><span class="cv-dim">{C._esc(name)}</span>{eng_chip}{tog_btn}{m_btns}</div>{frame}</div>"""

    cls = "cv-avatar-drawer cv-avatar-collapsed" if coll else "cv-avatar-drawer"
    h_style = f""" style="--cv-av-h:{cfg["height"]}dvh" """ if not coll else ""
    frame = "" if coll else f"""<iframe class="cv-avatar-frame" src="{C._esc(src)}" title="{C._esc(name)} avatar" allow="autoplay"></iframe>"""
    return f"""<div id="cv-avatar-{slot}" class="{cls}"{h_style}><div class="cv-avatar-bar"><b class="grow">{C._esc(name)}</b>{eng_chip}{tog_btn}{m_btns}</div>{frame}</div>"""


async def _h_avatar_ui(request, payload, imr):
    """Quick 1-click UI mode or collapse toggle on the avatar drawer (writes per-user `window.avatar_*`)."""
    user, fid, cid = C._user(request), payload["face"], payload["cid"]
    t = C._talk(user, cid)
    cur = dict((t.get("window") or {}).get(user) or {})
    if payload.get("toggle_collapse"):
        cur["avatar_collapsed"] = not bool(cur.get("avatar_collapsed", False))
    if "mode" in payload:
        m = str(payload["mode"] or "off")
        if m in ("off", "chat_top", "workspace_top", "overlay"):
            cur["avatar_ui"] = m
            cur["avatar_collapsed"] = False
    t = {**t, "window": {**(t.get("window") or {}), user: cur}}
    C._talk_save(user, t)
    return await C._refresh(request, imr, fid)


async def _h_avatar_sync(request, payload, imr):
    user, cid = C._user(request), payload["cid"]
    ok = await sync_identity(C._talk(user, cid), user, force=True)
    return imr.oob(C._note("Avatar identity visuals synced." if ok else "Avatar service not reachable.", not ok), "cv-msg")


# --- Operational Reaction Stream (`AvatarReactor`: mirrors media.py:Speaker chunking) ---

def _parse_reaction_json(raw: str) -> dict:
    m = _JSON_OBJ.search(str(raw or ""))
    if not m: return {}
    try: d = json.loads(m.group(0))
    except Exception: return {}
    if not isinstance(d, dict): return {}
    out = {}
    if str(d.get("action") or "").strip().lower() in VALID_ACTIONS: out["action"] = str(d["action"]).strip().lower()
    if str(d.get("emotion") or "").strip().lower() in VALID_EMOTIONS: out["emotion"] = str(d["emotion"]).strip().lower()
    if d.get("emotion_intensity") is not None:
        try: out["emotion_intensity"] = round(max(0.15, min(1.0, float(d["emotion_intensity"]))), 2)
        except Exception: pass
    if isinstance(d.get("thought"), str): out["thought"] = d["thought"].strip()[:64]
    return out


async def _resolve_llm_binding(face: dict, t: dict, user: str, eng: dict) -> tuple:
    """Resolves `(provider, model_asset)` for `chunked_decide` or `chunked_slot`, or `(None, "")` if unavailable."""
    pick = eng.get("model") or ""
    if pick and "|" in pick and not pick.startswith("~pool|"):
        pid, asset = pick.split("|", 1)
        if C.AV.lib.has("provider", pid): return C.AV.lib.get("provider", pid), asset
    if eng["engine"] == "chunked_decide":
        # Prefer conversation decision_model -> cluster judge role -> decide capability
        dm = str((t.get("inputs") or {}).get("decision_model") or "").strip()
        if dm and "|" in dm and not dm.startswith("~pool|"):
            pid, asset = dm.split("|", 1)
            if C.AV.lib.has("provider", pid): return C.AV.lib.get("provider", pid), asset
        try:
            b = await C.ROLES.place(C.AV.lib, "judge", {"needs": ["decide"]}, C._cands("judge", face.get("profiles", [])), None, face.get("case") or {}, user)
            return C.AV.lib.get("provider", b["provider"]), b.get("asset", "")
        except Exception:
            pass
    # Fallback / `chunked_slot`: entity's own pinned or identity model
    pins = C._pins(C._conv_spec(face, t=t), t)
    try:
        b = await C.ROLES.place(C.AV.lib, "main", {"needs": ["chat"]}, C._cands("main", face.get("profiles", [])), pins.get("main"), face.get("case") or {}, user)
        return C.AV.lib.get("provider", b["provider"]), b.get("asset", "")
    except Exception:
        return None, ""


class AvatarReactor:
    """Chunked, non-blocking reaction stream for one live turn (mirrors `media.py:Speaker`).
    Collects streamed text until sentence boundaries, coalesces bursts within `min_interval`,
    and dispatches state changes to the Avatar service in order without ever blocking Slot 1."""

    def __init__(self, user: str, t: dict, face: dict, provider: dict, eng: dict):
        self.user, self.t, self.face, self.provider, self.eng = user, t, face, provider, eng
        self.sid = stream_id_of(t)
        self.buf, self.fed = "", False
        self.q: asyncio.Queue = asyncio.Queue()
        self.last_push_t = 0.0
        self.pending_text = ""
        self.closed = False
        if (st := _SETTLE_TASKS.pop(self.sid, None)) and not st.done(): st.cancel()
        self.worker = _spawn(self._work())

    async def _on_start(self):
        await sync_identity(self.t, self.user)
        await send_command(self.provider, {"stream_id": self.sid, "action": "thinking", "emotion": "focused", "thought": ""})

    def feed(self, text: str):
        if self.closed: return
        self.fed = True
        self.buf += text
        while len(self.buf) >= 24 and (m := _SENT_END.search(self.buf, 16)):
            chunk = self.buf[:m.end()]
            self.buf = self.buf[m.end():]
            self._enqueue_chunk(chunk)

    def _enqueue_chunk(self, raw: str):
        clean = C.MEDIA.plain(C.MEDIA.strip_triggers_for_tts(raw)).strip()
        if not clean: return
        self.q.put_nowait(clean)

    def close(self, full_text: str = "", run_state: str = "done", triggers: list = None):
        if self.closed: return
        self.closed = True
        if not self.fed and full_text: self.buf = full_text
        if self.buf.strip(): self._enqueue_chunk(self.buf)
        self.q.put_nowait({"_end": True, "state": run_state, "triggers": triggers or []})

    def cancel(self):
        self.closed = True
        self.worker.cancel()

    async def _decide_chunk(self, chunk: str) -> dict:
        p_llm, asset = await _resolve_llm_binding(self.face, self.t, self.user, self.eng)
        if not p_llm or not asset: return {"action": "speaking"}
        prev = _LAST_STATE.get(self.sid) or {"action": "idle", "emotion": "neutral"}
        user_msg = f"""Previous avatar state: {json.dumps(prev, ensure_ascii=False)}\nCurrent spoken chunk: {chunk[:360]}\nReturn updated JSON only."""
        body = {
            "model": asset,
            "messages": [{"role": "system", "content": REACTOR_SYSTEM}, {"role": "user", "content": user_msg}],
            "think": False,
            "options": {"temperature": 0.2, "num_predict": 80, "num_ctx": 1024},
        }
        if self.eng["engine"] == "chunked_slot":
            body["session"] = f"avatar-{self.sid}"
            if self.eng["id_slot"] >= -1: body["id_slot"] = self.eng["id_slot"]
        try:
            r = await asyncio.wait_for(C.PROV.run(p_llm, "chat", body), timeout=8.0)
            res = r.get("result") if isinstance(r.get("result"), dict) else {}
            txt = str(r.get("text") or res.get("text") or (res.get("message") or {}).get("content") or "")
            return _parse_reaction_json(txt) or {"action": "speaking"}
        except Exception:
            return {"action": "speaking"}

    async def _work(self):
        try:
            await self._on_start()
            while True:
                item = await self.q.get()
                if isinstance(item, dict) and item.get("_end"):
                    if self.pending_text:
                        await self._dispatch_chunk(self.pending_text)
                        self.pending_text = ""
                    await self._finish(item.get("state", "done"), item.get("triggers") or [])
                    return
                # Coalesce rapid chunks so we never flood the decision model or Avatar server
                self.pending_text = f"{self.pending_text} {item}".strip() if self.pending_text else str(item)
                now = time.monotonic()
                if self.eng["engine"] == "lifecycle":
                    if now - self.last_push_t >= 0.8:
                        await self._dispatch_chunk(self.pending_text)
                        self.pending_text = ""
                else:
                    if now - self.last_push_t >= self.eng["min_interval"] or len(self.pending_text) >= 180:
                        await self._dispatch_chunk(self.pending_text)
                        self.pending_text = ""
        except asyncio.CancelledError:
            return

    async def _dispatch_chunk(self, chunk: str):
        self.last_push_t = time.monotonic()
        if self.eng["engine"] == "lifecycle":
            cmd = {"stream_id": self.sid, "action": "speaking", "thought": ""}
            await send_command(self.provider, cmd)
            _LAST_STATE[self.sid] = {**(_LAST_STATE.get(self.sid) or {}), "action": "speaking", "t": time.time()}
            return
        dec = await self._decide_chunk(chunk)
        dec.setdefault("action", "speaking")
        await send_command(self.provider, {"stream_id": self.sid, **dec})
        _LAST_STATE[self.sid] = {**(_LAST_STATE.get(self.sid) or {}), **dec, "t": time.time()}

    async def _finish(self, run_state: str, triggers: list):
        has_task = any(str(x.get("kind") or "") in ("task", "reason") for x in triggers if isinstance(x, dict))
        if run_state != "done":
            await send_command(self.provider, {"stream_id": self.sid, "action": "idle", "emotion": "concerned", "thought": "Hit an issue..."})
            return
        if has_task:
            await send_command(self.provider, {"stream_id": self.sid, "action": "working", "emotion": "focused", "thought": "Working in background..."})
            return
        # Hold the final expression briefly, then relax smoothly back to idle
        sid, prov = self.sid, self.provider
        async def _settle():
            try:
                await asyncio.sleep(4.0)
                await send_command(prov, {"stream_id": sid, "action": "idle", "thought": ""})
            except asyncio.CancelledError:
                pass
        _SETTLE_TASKS[sid] = _spawn(_settle())


def begin_turn(user: str, t: dict, face: dict, spec: dict, may: list):
    """Starts an `AvatarReactor` for a live turn when `input.avatar_engine` is enabled (returns `None` when off)."""
    if not t: return None
    eng = engine_config(t)
    if eng["engine"] == "off": return None
    p = resolve_provider(t, user)
    if not p: return None
    return AvatarReactor(user, t, face, p, eng)


def on_spoken_chunk(t: dict, text: str):
    """Called by `media.py:Speaker` as each TTS sentence is ready so avatar lip-sync matches spoken audio."""
    if not t or not text or not is_engine_active(t): return
    p = resolve_provider(t)
    if not p: return
    sid = stream_id_of(t)
    emo = (_LAST_STATE.get(sid) or {}).get("emotion", "")
    _spawn(send_speak(p, sid, text, emo))


def on_branch_state(user: str, cid: str, state: str, label: str = ""):
    """Mirrors Slot 2+ background branch start/completion onto the avatar when engine + exec_sync are on."""
    try: t = C._talk(user, cid)
    except Exception: return
    eng = engine_config(t)
    if eng["engine"] == "off" or not eng["exec_sync"]: return
    p = resolve_provider(t, user)
    if not p: return
    sid = stream_id_of(t)
    if state == "done":
        cmd = {"stream_id": sid, "action": "nod", "emotion": "happy", "thought": f"Done: {label[:34]}" if label else "Task finished"}
    elif state in ("failed", "held", "unplaced"):
        cmd = {"stream_id": sid, "action": "thinking", "emotion": "concerned", "thought": f"Check: {label[:32]}" if label else "Task needs review"}
    else:
        return
    _spawn(send_command(p, cmd))


def on_exec_event(event: dict):
    """Decoupled listener for `Aviary.executive.event_cb`: mirrors Slot 0 lifecycle, ticks, interjections, and failure alerts."""
    if not isinstance(event, dict): return
    kind = str(event.get("kind") or "")
    cid = str(event.get("cid") or "")
    user = str(event.get("user") or "")
    if not cid:
        # Resolve stream by executive account when cid wasn't attached (e.g. periodic tick)
        acct = str(event.get("account") or "")
        if acct and C.COLLAB.path(f"stream-{acct}").exists():
            cid = f"stream-{acct}"
    if not cid: return
    try: t = C._talk(user or "admin", cid)
    except Exception: return
    eng = engine_config(t)
    if eng["engine"] == "off" or not eng["exec_sync"]: return
    p = resolve_provider(t, user)
    if not p: return
    sid = stream_id_of(t)
    if kind == "lifecycle":
        to_st = str(event.get("to") or "")
        if to_st == "off":
            _spawn(send_command(p, {"stream_id": sid, "action": "nap", "emotion": "sleepy", "thought": ""}))
        elif to_st == "focused":
            _spawn(sync_identity(t, user))
            _spawn(send_command(p, {"stream_id": sid, "action": "idle", "emotion": "neutral", "thought": ""}))
    elif kind == "interjection":
        _spawn(send_command(p, {"stream_id": sid, "action": "listening", "emotion": "curious", "thought": ""}))
    elif kind == "run_failed":
        lbl = str(event.get("label") or "")[:32]
        _spawn(send_command(p, {"stream_id": sid, "action": "thinking", "emotion": "concerned", "thought": f"Inspecting: {lbl}" if lbl else "Inspecting issue..."}))
    elif kind == "tick_end":
        active_n = int(event.get("active_runs") or 0)
        if active_n > 0:
            _spawn(send_command(p, {"stream_id": sid, "action": "working", "emotion": "focused", "thought": f"Watching {active_n} active run(s)"}))
