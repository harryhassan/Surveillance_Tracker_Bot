"""AI Commander server (Step 13): voice / text -> app actions.

FastAPI on port 5050, started by the app's Launcher ("AI Commander") in WSL.
Follows the project doc (ch. 5): Groq Whisper for speech-to-text and a Groq
LLM that maps a request onto app_schema.json. Differences from the doc:

- Voice is recorded by the app (Windows microphone) and uploaded to
  POST /ai/voice; a server inside WSL has no reliable microphone.
- Besides switching screens, the LLM can start/stop processes, send a map
  goal, stop the robot, and answer questions from the app state the app sends.
- Without a Groq key, or if Groq fails, text commands fall back to keyword
  matching (engine "keywords"), so the basics keep working in a demo.

    GET  /ai/health[?check=true]   key present? (check=true asks Groq)
    GET  /ai/schema                app_schema.json
    POST /ai        {"query": "...", "context": {...}}
    POST /ai/voice  multipart: audio=<wav>, context=<json string>

The Groq API key comes from $GROQ_API_KEY or ~/.config/surveillance/groq_api_key
(written by setup_ai_wsl.sh). It is read on every request, so adding it needs
no restart. $GROQ_MODEL picks the chat model; otherwise the first available of
PREFERRED_MODELS is used (Groq retires models often).
"""
import json
import math
import os
import pathlib
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

HERE = pathlib.Path(__file__).resolve().parent
SCHEMA: Dict[str, Any] = json.loads((HERE / "app_schema.json").read_text(encoding="utf-8"))
SCREENS: Dict[str, Any] = SCHEMA["screens"]
PROCESSES: Dict[str, Any] = SCHEMA["processes"]
ACTIONS: Dict[str, str] = SCHEMA["actions"]

KEY_FILE = pathlib.Path.home() / ".config" / "surveillance" / "groq_api_key"
PREFERRED_MODELS = [
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "llama-3.1-8b-instant",
]
STT_MODELS = ["whisper-large-v3-turbo", "whisper-large-v3"]
MAX_ACTIONS = 3

app = FastAPI(title="AI Commander", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])


# ------------------------------------------------------------------ Groq

def groq_key() -> Tuple[Optional[str], Optional[str]]:
    """(key, source) with source 'env' or 'file'; (None, None) if missing."""
    k = os.environ.get("GROQ_API_KEY", "").strip()
    if k:
        return k, "env"
    try:
        k = KEY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        k = ""
    return (k, "file") if k else (None, None)


_lock = threading.Lock()
_client_cache: Dict[str, Any] = {}  # key -> client
_model_cache: Dict[str, str] = {}   # key -> chosen chat model


def groq_client():
    key, _ = groq_key()
    if key is None:
        return None
    with _lock:
        if key not in _client_cache:
            from groq import Groq  # imported lazily: tests run without it
            _client_cache.clear()
            _model_cache.clear()
            _client_cache[key] = Groq(api_key=key, timeout=20.0)
        return _client_cache[key]


def chat_model(client) -> str:
    """$GROQ_MODEL, else the first PREFERRED_MODELS entry this key can use."""
    forced = os.environ.get("GROQ_MODEL", "").strip()
    if forced:
        return forced
    key, _ = groq_key()
    with _lock:
        if key in _model_cache:
            return _model_cache[key]
    available = {m.id for m in client.models.list().data}
    choice = next((m for m in PREFERRED_MODELS if m in available), None)
    if choice is None:  # none of ours: any non-audio, non-guard chat model
        choice = next(m for m in sorted(available)
                      if not re.search(r"whisper|guard|tts|playai|orpheus", m))
    with _lock:
        _model_cache[key] = choice
    return choice


# ------------------------------------------------------- action handling

def sanitize(obj: Any) -> Tuple[str, List[Dict[str, Any]]]:
    """Keeps only well-formed actions with keys that exist in the schema."""
    if not isinstance(obj, dict):
        return "", []
    say = str(obj.get("say") or obj.get("message") or "").strip()[:300]
    raw = obj.get("actions")
    if not isinstance(raw, list):
        raw = []
    if not raw and obj.get("screen"):  # the doc's {"screen": ...} shape
        raw = [{"type": "navigate", "screen": obj.get("screen")}]
    out: List[Dict[str, Any]] = []
    for a in raw:
        if not isinstance(a, dict) or len(out) >= MAX_ACTIONS:
            continue
        t = a.get("type") or a.get("action")
        if t == "navigate" and a.get("screen") in SCREENS:
            out.append({"type": t, "screen": a["screen"]})
        elif t in ("start_process", "stop_process") and a.get("process") in PROCESSES:
            out.append({"type": t, "process": a["process"]})
        elif t in ("start_all", "stop_all", "stop_robot"):
            out.append({"type": t})
        elif t == "send_goal":
            try:
                x, y = float(a.get("x")), float(a.get("y"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(x) and math.isfinite(y) and abs(x) <= 500 and abs(y) <= 500:
                out.append({"type": t, "x": x, "y": y})
    return say, out


def _norm(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9.\-]+", " ", text.lower()).strip() + " "


def _find(t: str, table: Dict[str, Any]) -> Optional[str]:
    """Key whose longest alias appears in t (whole words)."""
    best, best_len = None, 0
    for key, v in table.items():
        for alias in v.get("aliases", []):
            if len(alias) > best_len and re.search(r"\b" + re.escape(alias) + r"\b", t):
                best, best_len = key, len(alias)
    return best


_NUM = r"(-?\d+(?:\.\d+)?)"


def keyword_agent(query: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Offline fallback: simple commands only."""
    t = _norm(query)
    stop_verb = re.search(r"\b(stop|kill|close|shut ?down|terminate|end)\b", t)
    start_verb = re.search(r"\b(start|launch|run|boot|turn on|bring up)\b", t)

    if re.search(r"\b(stop|kill|shut ?down|close) (all|everything)\b", t):
        return "Stopping all processes.", [{"type": "stop_all"}]
    if re.search(r"\b(start|launch|run) (all|everything|the system)\b", t):
        return "Starting all processes.", [{"type": "start_all"}]
    goal = re.search(r"\b(go|drive|move|send|navigate|head)\b.*?" + _NUM + r"\s*(?:,|and|\s)\s*" + _NUM, t)
    if goal:
        x, y = float(goal.group(2)), float(goal.group(3))
        return f"Sending the robot to x {x:g}, y {y:g}.", [{"type": "send_goal", "x": x, "y": y}]
    if re.search(r"\b(emergency|halt|freeze|brake)\b", t) or (
            stop_verb and re.search(r"\b(robot|moving|driving)\b", t)):
        return "Stopping the robot.", [{"type": "stop_robot"}]
    proc = _find(t, PROCESSES)
    if proc and (start_verb or stop_verb):
        label = PROCESSES[proc]["label"]
        if stop_verb and (not start_verb or stop_verb.start() < start_verb.start()):
            return f"Stopping {label}.", [{"type": "stop_process", "process": proc}]
        return f"Starting {label}.", [{"type": "start_process", "process": proc}]
    screen = _find(t, SCREENS)
    if screen:
        return (f"Opening {screen.replace('_', ' ').replace('ros ', '')}.",
                [{"type": "navigate", "screen": screen}])
    return ("Sorry, I didn't understand. Without the AI model I only know simple "
            "commands like 'open the map', 'start gazebo' or 'stop the robot'."), []


def _system_prompt() -> str:
    screens = "\n".join(f"- {k}: {v['description']}" for k, v in SCREENS.items())
    procs = "\n".join(f"- {k}: {v['label']}" for k, v in PROCESSES.items())
    actions = "\n".join(f"- {k}: {v}" for k, v in ACTIONS.items())
    return f"""You are the AI Commander of a surveillance robot dashboard app.
Turn the user's request into actions the app will execute.

Reply with ONLY a JSON object, no other text:
{{"say": "<short spoken-style reply, at most 25 words>", "actions": [<0 to {MAX_ACTIONS} actions>]}}
Each action is an object with "type" and its fields, e.g. {{"type": "navigate", "screen": "ros_map"}}.

Actions:
{actions}

Screens:
{screens}

Processes:
{procs}

Rules:
- Use only the action types, screen keys and process keys listed above.
- Questions ("is gazebo running?", "where is the robot?"): answer in "say" from the
  app state you are given; add a navigate action only if it clearly helps.
- send_goal only with coordinates the user actually said. Never invent coordinates.
- "stop" about the robot or its motion means stop_robot, not stop_all.
- If the request is unclear or impossible, explain briefly in "say" with no actions.
- The user may speak casually or with speech-recognition mistakes; be forgiving."""


def _parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        m = re.search(r"\{.*\}", text or "", re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                pass
    return None


def llm_agent(client, query: str, context: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]], str]:
    model = chat_model(client)
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": "App state: " + json.dumps(context, default=str)[:4000]
                                    + "\nRequest: " + query},
    ]
    try:
        resp = client.chat.completions.create(
            model=model, messages=messages, temperature=0,
            response_format={"type": "json_object"})
    except Exception as e:  # some models reject JSON mode: retry without it
        if "response_format" not in str(e) and "json" not in str(e).lower():
            raise
        resp = client.chat.completions.create(model=model, messages=messages, temperature=0)
    obj = _parse_json(resp.choices[0].message.content or "")
    if obj is None:
        raise ValueError("the model did not return JSON")
    say, actions = sanitize(obj)
    return say, actions, model


def run_agent(query: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    query = (query or "").strip()
    context = context or {}
    result: Dict[str, Any] = {"success": True, "query": query, "engine": "keywords",
                              "model": None, "warning": None}
    client = None
    try:
        client = groq_client()
    except Exception as e:  # groq package missing, etc.
        result["warning"] = f"AI model unavailable ({e}); used keyword matching."
    if client is None and result["warning"] is None:
        result["warning"] = "No Groq API key: used keyword matching (run setup_ai_wsl.sh)."
    say, actions = "", []
    if client is not None:
        try:
            say, actions, model = llm_agent(client, query, context)
            result.update(engine="groq", model=model)
        except Exception as e:
            result["warning"] = f"AI model failed ({type(e).__name__}: {str(e)[:160]}); used keyword matching."
            client = None
    if client is None:
        say, actions = keyword_agent(query)
    nav = next((a["screen"] for a in actions if a["type"] == "navigate"), None)
    result.update(say=say or ("Done." if actions else "I'm not sure what to do."),
                  actions=actions, screen=nav, fields={})
    return result


# --------------------------------------------------------------- endpoints

class Command(BaseModel):
    query: str
    context: Dict[str, Any] = {}


@app.get("/ai/health")
def health(check: bool = False):
    key, source = groq_key()
    out = {"ok": True, "groq_key": key is not None, "key_source": source,
           "model": None, "stt_model": STT_MODELS[0], "error": None}
    if check and key:
        try:
            out["model"] = chat_model(groq_client())
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return out


@app.get("/ai/schema")
def schema():
    return SCHEMA


@app.post("/ai")
def ai_command(cmd: Command):
    if not cmd.query.strip():
        raise HTTPException(422, "Empty query")
    return run_agent(cmd.query, cmd.context)


@app.post("/ai/voice")
def ai_voice(audio: UploadFile = File(...), context: str = Form("{}")):
    data = audio.file.read()
    if len(data) < 2000:
        raise HTTPException(422, "The recording is too short.")
    try:
        client = groq_client()
    except Exception as e:
        raise HTTPException(503, f"AI model unavailable: {e}")
    if client is None:
        raise HTTPException(503, "Voice needs a Groq API key: run "
                                 "ai_backend/setup_ai_wsl.sh in Ubuntu. Typing still works.")
    text, last_error = None, None
    for model in STT_MODELS:
        try:
            tr = client.audio.transcriptions.create(
                file=(audio.filename or "audio.wav", data), model=model,
                response_format="json", language="en", temperature=0)
            text = (tr.text or "").strip()
            break
        except Exception as e:
            last_error = e
    if text is None:
        raise HTTPException(502, f"Speech-to-text failed: {type(last_error).__name__}: "
                                 f"{str(last_error)[:200]}")
    if not text:
        return {"success": False, "query": "", "engine": None, "model": None,
                "say": "I didn't hear anything.", "actions": [], "screen": None,
                "fields": {}, "warning": None}
    ctx = _parse_json(context)
    return run_agent(text, ctx if isinstance(ctx, dict) else {})
