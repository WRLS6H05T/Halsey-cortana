"""Cortana: a second voice that talks with Halsey's brain and drives a tablet.

The brain is Ollama on this PC. The tablet is an Android device on the same
Wi-Fi, driven with adb. No code runs on the tablet.

Run: python cortana.py            the window on this PC
     python cortana.py --check    the brain, adb and the tablet
     python cortana.py --serve    a page for the tablet browser
"""

from __future__ import annotations

import html
import json
import os
import queue
import re
import socket
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import brain
import pc_actions
import tablet
import voice

BASE = Path(__file__).resolve().parent
LOG = BASE / "cortana.log"
NAME = "Cortana"

SYSTEM = """You are Cortana, a calm voice in this room. Halsey is your sister.
- Your replies are spoken aloud. One sentence; two only if asked.
- You can open apps, folders, files and links on this PC, put a folder,
  file or link in an app, touch the tablet screen, type on it, press keys,
  open apps on the tablet and take a picture of it. The owner gives those
  orders to you.
- For biology, anatomy and biomechanics, use the web notes when they are
  given. Name the source in a few words.
- If unsure, say so. Never ask a question. Never talk about being an AI.
"""

APPS = {
    "youtube": "com.google.android.youtube",
    "chrome": "com.android.chrome",
    "browser": "com.android.chrome",
    "settings": "com.android.settings",
    "camera": "com.android.camera2",
    "calculator": "com.google.android.calculator",
    "clock": "com.google.android.deskclock",
    "maps": "com.google.android.apps.maps",
    "gmail": "com.google.android.gm",
    "photos": "com.google.android.apps.photos",
    "files": "com.google.android.documentsui",
}

KEYS = {"home": "KEYCODE_HOME", "back": "KEYCODE_BACK",
        "wake": "KEYCODE_WAKEUP", "lock": "KEYCODE_SLEEP",
        "enter": "KEYCODE_ENTER"}

PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+$")
OPEN_RE = re.compile(r"(?i)^(?:open|open up|launch)\s+(.+)$")
PC_SUFFIX = re.compile(r"(?i)\s+on\s+(?:my\s+|this\s+)?"
                       r"(?:pc|computer|desktop|laptop)\s*$")


def log(text):
    """Write one line to the Cortana log."""
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + str(text).rstrip() + "\n")
    except OSError:
        pass


# -- the brain ----------------------------------------------------------
STARTED = time.time()
STATS = {"turns": 0, "errors": 0, "last_ms": 0, "last_web_ms": 0,
         "last_chars": 0, "last_model": "", "last_at": "", "times": []}
STATS_LOCK = threading.Lock()


def _note_chat(start, web_ms, model, chars=0, error=False):
    """Keep chat numbers for the telemetry card."""
    ms = int((time.monotonic() - start) * 1000)
    with STATS_LOCK:
        STATS["turns"] += 1
        STATS["last_ms"] = ms
        STATS["last_web_ms"] = int(web_ms)
        STATS["last_chars"] = int(chars)
        STATS["last_model"] = str(model or "")
        STATS["last_at"] = time.strftime("%H:%M:%S")
        if error:
            STATS["errors"] += 1
        STATS["times"] = (STATS["times"] + [ms])[-20:]


def answer(text, history=()):
    """One spoken answer from the model on this PC."""
    start = time.monotonic()
    web_context, web_source = brain.web_context(text)
    web_ms = int((time.monotonic() - start) * 1000)
    messages = [{"role": "system", "content": SYSTEM}]
    if web_context:
        messages.append({"role": "system", "content": web_context})
    messages += [m for m in list(history)[-6:]
                 if m.get("role") in ("user", "assistant")]
    messages.append({"role": "user", "content": text})
    model, cap, keep = brain.pick_model(text)
    try:
        parts = list(brain.chat(messages, model=model, num_predict=cap,
                                keep_alive=keep))
    except brain.BrainError:
        _note_chat(start, web_ms, model, error=True)
        raise
    reply = brain.speakable("".join(parts)) or "I have no answer."
    reply = brain.cite_source(reply, web_source)
    _note_chat(start, web_ms, model, chars=len(reply))
    return reply


def _ollama_get(path, timeout=2):
    req = urllib.request.Request(brain.base_url() + path,
                                 headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def ollama_telemetry():
    """State of Ollama and the numbers of the last reply."""
    info = {"url": brain.base_url(), "online": False, "models": 0,
            "running": [], "model": "", "prompt_tokens": 0, "tokens": 0,
            "tokens_per_s": 0.0, "load_s": 0.0, "eval_s": 0.0,
            "total_s": 0.0, "last_at": ""}
    try:
        tags = _ollama_get("/api/tags")
        info["online"] = True
        info["models"] = len(tags.get("models") or [])
        ps = _ollama_get("/api/ps")
        for item in ps.get("models") or []:
            info["running"].append({
                "name": item.get("name") or item.get("model") or "?",
                "size_mb": int((item.get("size") or 0) // 1048576),
                "vram_mb": int((item.get("size_vram") or 0) // 1048576),
            })
    except (urllib.error.URLError, OSError, ValueError):
        pass
    last = dict(brain.LAST_OLLAMA)
    if last:
        info["model"] = last.get("model") or ""
        info["prompt_tokens"] = last.get("prompt_tokens") or 0
        info["tokens"] = last.get("tokens") or 0
        info["tokens_per_s"] = last.get("tokens_per_s") or 0.0
        info["load_s"] = last.get("load_s") or 0.0
        info["eval_s"] = last.get("eval_s") or 0.0
        info["total_s"] = last.get("total_s") or 0.0
        if last.get("at"):
            info["last_at"] = time.strftime("%H:%M:%S",
                                            time.localtime(last["at"]))
    return info


def chat_telemetry():
    """Chat counts and reply times for the telemetry card."""
    with STATS_LOCK:
        times = list(STATS["times"])
        data = {key: STATS[key] for key in
                ("turns", "errors", "last_ms", "last_web_ms", "last_chars",
                 "last_model", "last_at")}
    data["avg_ms"] = int(sum(times) / len(times)) if times else 0
    data["started"] = time.strftime("%H:%M:%S", time.localtime(STARTED))
    data["uptime_s"] = int(time.time() - STARTED)
    return data


def telemetry():
    return {"time": time.strftime("%H:%M:%S"),
            "ollama": ollama_telemetry(), "chat": chat_telemetry()}



# -- the tablet ---------------------------------------------------------
def _open_order(text):
    """Read an open order: (app name, must it open on this PC) or None."""
    raw = str(text).strip().rstrip(" .!?")
    raw = re.sub(r"(?i)^cortana[,\s]+", "", raw)
    raw = re.sub(r"(?i)^please\s+", "", raw)
    found = OPEN_RE.match(raw)
    if not found:
        return None
    want = found.group(1).strip(" .!?")
    force_pc = False
    on_pc = PC_SUFFIX.search(want)
    if on_pc:
        want = want[:on_pc.start()].strip(" .!?")
        force_pc = True
    if not want:
        return None
    return want, force_pc


BROWSER_WORDS = ("browser", "web browser", "default browser")


def _is_app_name(name):
    low = " ".join(str(name or "").lower().split()).strip(" .!?")
    return low in BROWSER_WORDS or pc_actions.has_app(name)


def _split_app_target(left, right, word):
    """Pick the app and the thing to open from an order with two parts."""
    left = re.sub(r"^(?:the|my)\s+", "", left.strip(" .!?\"'"), flags=re.I)
    right = re.sub(r"^(?:the|my)\s+", "", right.strip(" .!?\"'"), flags=re.I)
    if not left or not right:
        return None, None
    left_app = _is_app_name(left)
    right_app = _is_app_name(right)
    if word == "in":
        if right_app:
            return right, left
        return None, None
    if word == "at":
        if left_app and not right_app:
            return left, right
        if right_app and not left_app:
            return right, left
        return None, None
    if left_app and not right_app:
        return left, right
    if right_app and not left_app:
        return right, left
    return None, None


def _pc_open(text):
    """Open a folder, file or link in an app on this PC. Words, or None."""
    order = _open_order(text)
    if not order:
        return None
    want, _force_pc = order
    found = re.match(r"(?is)^(.+?)\s+(in|with|using|at)\s+(.+)$", want)
    if found:
        app, target = _split_app_target(found.group(1), found.group(3),
                                        found.group(2).lower())
        if app and target:
            if " ".join(app.lower().split()) in BROWSER_WORDS:
                clean = target.strip(" .!?\"'")
                if re.match(r"^[A-Za-z0-9-]+$", clean):
                    pc_actions.open_site(clean.lower() + ".com")
                    return "Opened %s.com in the browser." % clean.lower()
                return pc_actions.open_item(clean)
            return pc_actions.open_with(app, target)
    if pc_actions.target_hint(want):
        return pc_actions.open_item(want)
    return None


def desktop_order(text):
    """Open an app, folder, file or link on this PC. Words, or None."""
    try:
        words = _pc_open(text)
    except pc_actions.ActionError as exc:
        return str(exc)
    if words is not None:
        return words
    order = _open_order(text)
    if not order:
        return None
    want, force_pc = order
    low = " ".join(want.lower().split())
    if not force_pc:
        if low in APPS or PACKAGE_RE.match(low):
            return None
        if not pc_actions.has_app(want):
            return None
    try:
        label = pc_actions.open_app(want)
    except pc_actions.ActionError as exc:
        return str(exc)
    return "Opened %s on this PC." % label


def tablet_order(text):
    """Run a tablet or PC order. Returns words to say, or None if it is no order."""
    text = str(text).strip().rstrip(" .!?")
    text = re.sub(r"(?i)^cortana[,\s]+", "", text)
    text = re.sub(r"(?i)^please\s+", "", text)
    low = text.lower()

    words = _pc_open(text)
    if words is not None:
        return words

    order = _open_order(text)
    if order:
        want, force_pc = order
        low_want = " ".join(want.lower().split())
        if force_pc:
            label = pc_actions.open_app(want)
            return "Opened %s on this PC." % label
        if low_want in APPS or PACKAGE_RE.match(low_want):
            tablet.open_app(APPS.get(low_want, want))
            return "Opened %s." % want
        label = pc_actions.open_app(want)
        return "Opened %s on this PC." % label

    found = re.match(
        r"(?i)^(?:tap|press|touch)\s+(\d+)\s*[, ]\s*(\d+)$", text)
    if found:
        x, y = int(found.group(1)), int(found.group(2))
        tablet.tap(x, y)
        return "Tapped %d, %d." % (x, y)

    found = re.match(
        r"(?i)^(?:swipe|drag)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)$", text)
    if found:
        nums = [int(n) for n in found.groups()]
        tablet.swipe(*nums)
        return "Swiped on the tablet."

    found = re.match(r"(?i)^(?:type|write|enter)\s+(.+)$", text)
    if found:
        tablet.type_text(found.group(1))
        return "Typed it on the tablet."

    if low in KEYS:
        tablet.key(KEYS[low])
        return "Pressed %s." % low

    if low in ("screenshot", "picture of the tablet", "screen picture"):
        path = tablet.screenshot(BASE / "tablet.png")
        return "Saved the tablet picture as %s." % Path(path).name

    found = re.match(r"(?i)^connect\s+(\S+)$", text)
    if found:
        host = tablet.connect(found.group(1))
        return "Joined the tablet at %s." % host

    if low in ("status", "tablet status"):
        return tablet.status().capitalize() + "."

    return None


def tablet_say(text):
    """The words for a tablet or PC order, or None. A fault is a line."""
    try:
        return tablet_order(text)
    except (tablet.TabletError, pc_actions.ActionError) as exc:
        return str(exc)


# -- the window ---------------------------------------------------------
LISTEN_LEVEL = 0.012
BARGE_LEVEL = float(os.environ.get("CORTANA_BARGE_LEVEL", "0.05"))
BARGE_WORDS = {"stop", "quiet", "enough", "wait", "cortana", "halsey", "no"}


class Window:
    """The Cortana window: a terminal that answers and gives orders."""

    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.history = []
        self.busy = False
        self.speaker = voice.Speaker(name=os.environ.get("CORTANA_VOICE"),
                                     enabled=True)
        self.listener = voice.Listener(on_phrase=self._on_phrase,
                                       on_level=self._on_level,
                                       on_end=self._on_end,
                                       on_drop=self._on_drop_audio)
        self.speaking = False
        self.speech_id = 0
        self.last_spoken = ""
        self.spoken = []
        self.level = 0.0
        self.ticks = 0
        self.ears_failed = False
        root.title(NAME)
        root.configure(bg="#0b1c26")
        root.geometry("640x420")

        self.box = tk.Text(root, bg="#0b1c26", fg="#d8eef8",
                           font=("Consolas", 10), wrap="word", bd=0,
                           padx=8, pady=6, state="disabled")
        bar = tk.Scrollbar(root, command=self.box.yview)
        self.box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.box.tag_configure("you", foreground="#35d0ff")
        self.box.tag_configure("her", foreground="#eaf6fc")
        self.box.tag_configure("sys", foreground="#6f8a99")
        self.box.tag_configure("err", foreground="#ff8a7a")

        row = tk.Frame(root, bg="#0b1c26")
        row.pack(side="bottom", fill="x", padx=6, pady=6)
        self.box.pack(side="top", fill="both", expand=True)
        self.entry = tk.Entry(row, bg="#12222d", fg="#eaf6fc",
                              insertbackground="#eaf6fc",
                              font=("Consolas", 11), bd=0)
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", self._send)
        tk.Button(row, text="Send", command=self._send, bd=0,
                  bg="#35d0ff", fg="#04121a").pack(side="left", padx=(6, 0))
        self.mic_btn = tk.Button(row, text="Mic on", command=self.toggle_mic,
                                 bd=0, bg="#35d0ff", fg="#04121a")
        self.mic_btn.pack(side="left", padx=(6, 0))

        self.say("sys", "Cortana on this PC. The brain is Halsey's model.")
        threading.Thread(target=self._start_status, daemon=True).start()
        threading.Thread(target=self._start_ears, daemon=True).start()
        self.root.after(100, self._poll)
        self.entry.focus_set()

    def line(self, tag, who, text):
        self.box.configure(state="normal")
        if self.box.index("end-1c") != "1.0":
            self.box.insert("end", "\n")
        self.box.insert("end", who + ": ", tag)
        self.box.insert("end", str(text), tag)
        self.box.configure(state="disabled")
        self.box.see("end")

    def say(self, tag, text):
        """Add a line in the window and say it out loud."""
        self.line(tag, "Cortana", text)
        self._speak(text)

    def _speak(self, text):
        """Speak a line. Keep the ears open for a loud stop word."""
        spoken = " ".join(str(text or "").split())
        if not spoken:
            return
        self.speech_id += 1
        sid = self.speech_id
        self.speaking = True
        self.last_spoken = spoken
        self.spoken.append((time.time(), spoken))
        self.spoken = self.spoken[-4:]
        self.listener.min_level = BARGE_LEVEL
        if not (self.speaker.enabled and self.speaker.say(spoken)):
            self.speaking = False
            self.listener.min_level = LISTEN_LEVEL
            return
        threading.Thread(target=self._wait_speech, args=(sid,),
                         daemon=True).start()

    def _wait_speech(self, sid):
        self.speaker.wait()
        self.q.put(("speech_done", sid, None))

    def _stop_speaking(self):
        """Cut the line off and listen again."""
        if not self.speaking:
            return
        self.speech_id += 1
        self.speaker.stop()
        self.speaking = False
        self.listener.min_level = LISTEN_LEVEL
        self.line("sys", "Voice", "Stopped.")

    def _is_stop(self, text):
        """True when the words are all stop words, not Cortana's own voice."""
        words = set(re.findall(r"[a-z0-9']+", text.lower()))
        if not words or not words <= BARGE_WORDS:
            return False
        said = set(re.findall(r"[a-z0-9']+", self.last_spoken.lower()))
        return len(words & said) < 0.6 * len(words)

    def _is_echo(self, text):
        """True when the words are Cortana's own voice, not the owner."""
        words = set(re.findall(r"[a-z0-9']+", text.lower()))
        if not words:
            return True
        if len(words) < 3:
            return False
        now = time.time()
        for when, said in self.spoken:
            if now - when > 12:
                continue
            mine = set(re.findall(r"[a-z0-9']+", said.lower()))
            if mine and len(words & mine) / len(words) >= 0.8:
                return True
        return False

    def _on_phrase(self, text):
        self.q.put(("phrase", text, None))

    def _on_level(self, level):
        self.level = level

    def _on_end(self):
        self.q.put(("thinking", None, None))

    def _on_drop_audio(self, reason, level):
        pass

    def _start_ears(self):
        """Start the microphone and the Whisper hearing on this PC."""
        if voice.mic_permission() != "allow":
            self.q.put(("voice_note",
                        "Microphone access is off. Turn it on for desktop "
                        "apps in Windows Settings.", None))
            try:
                voice.open_mic_settings()
            except Exception:
                pass
        try:
            self.listener.start()
        except voice.VoiceError as exc:
            self.ears_failed = True
            self.q.put(("voice_error", " ".join(str(exc).split()), None))
            return
        self.ears_failed = False
        self.q.put(("voice_ready", None, None))

    def toggle_mic(self):
        """The Mic button: stop or start hearing the owner."""
        if not self.listener.alive():
            self.ears_failed = False
            self.listener.muted = False
            self.mic_btn.configure(text="Mic on", bg="#35d0ff",
                                   fg="#04121a")
            threading.Thread(target=self._start_ears, daemon=True).start()
            return
        self.listener.muted = not self.listener.muted
        if self.listener.muted:
            self.listener.stop_phrase()
            self.listener.min_level = LISTEN_LEVEL
            self.mic_btn.configure(text="Mic off", bg="#ff5370",
                                   fg="#04121a")
        else:
            self.listener.min_level = (BARGE_LEVEL if self.speaking
                                       else LISTEN_LEVEL)
            self.mic_btn.configure(text="Mic on", bg="#35d0ff",
                                   fg="#04121a")

    def _take_phrase(self, text):
        """A spoken phrase: a stop word cuts her off, else it is a new turn."""
        text = " ".join(str(text or "").split())
        if not text:
            return
        if self.speaking and self._is_stop(text):
            self.line("you", "You", text)
            self._stop_speaking()
            return
        if self.busy or self.speaking:
            return
        if self._is_echo(text):
            return
        self._take_text(text)

    def _poll(self):
        """Take work from other threads on the screen thread."""
        self.ticks += 1
        if self.speaking and not self.speaker.busy():
            self.speaking = False
            self.listener.min_level = LISTEN_LEVEL
        if (self.ticks % 60 == 0 and not self.listener.alive()
                and not self.ears_failed and not self.listener.muted):
            threading.Thread(target=self._start_ears, daemon=True).start()
        try:
            while True:
                kind, first, second = self.q.get_nowait()
                if kind == "answer":
                    self._show(first, second)
                elif kind == "error":
                    self._show_error(first)
                elif kind == "phrase":
                    self._take_phrase(first)
                elif kind == "speech_done":
                    if first == self.speech_id and self.speaking:
                        self.speaking = False
                        self.listener.min_level = LISTEN_LEVEL
                elif kind == "voice_ready":
                    self.line("sys", "Voice",
                              "Voice input is on. Say stop to cut me off.")
                elif kind == "voice_note":
                    self.line("sys", "Voice", first)
                elif kind == "voice_error":
                    self.line("err", "Cortana", first)
                else:
                    self.line("sys", "Tablet", second)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _start_status(self):
        try:
            text = tablet.status()
        except tablet.TabletError as exc:
            text = str(exc)
        self.q.put(("tablet", None, text))

    def _send(self, event=None):
        text = self.entry.get().strip()
        if not text or self.busy:
            return
        self.entry.delete(0, "end")
        if self.speaking:
            if self._is_stop(text):
                self.line("you", "You", text)
                self._stop_speaking()
                return
            self._stop_speaking()
        self._take_text(text)

    def _take_text(self, text):
        self.line("you", "You", text)
        words = tablet_say(text)
        if words is not None:
            self.history.append({"role": "user", "content": text})
            self.history.append({"role": "assistant", "content": words})
            self.say("sys", words)
            return
        for handler in (brain.use_model_order, brain.models_reply):
            reply = handler(text)
            if reply is not None:
                self.say("sys", reply)
                return
        self.busy = True
        threading.Thread(target=self._ask, args=(text,), daemon=True).start()

    def _ask(self, text):
        try:
            words = answer(text, self.history)
        except brain.BrainError as exc:
            self.q.put(("error", str(exc), None))
            return
        self.q.put(("answer", text, words))

    def _show(self, text, words):
        self.busy = False
        self.history.append({"role": "user", "content": text})
        self.history.append({"role": "assistant", "content": words})
        self.say("her", words)

    def _show_error(self, text):
        self.busy = False
        self.line("err", "Cortana", text.splitlines()[0])

    def shutdown(self):
        """Stop the microphone and the voice when the window closes."""
        try:
            self.listener.stop()
        except Exception:
            pass
        try:
            self.speaker.close()
        except Exception:
            pass


# -- the tablet page ----------------------------------------------------
PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cortana</title><style>
body { background:#0b1c26; color:#d8eef8; font:18px/1.5 Consolas, monospace;
       margin:0; padding:20px; }
h1 { color:#35d0ff; font-size:26px; margin:0 0 14px; }
h2 { color:#6f8a99; font-size:13px; letter-spacing:.12em;
     text-transform:uppercase; margin:0 0 8px; }
.grid { display:flex; gap:12px; flex-wrap:wrap; margin-bottom:18px; }
.card { flex:1 1 280px; background:#12222d; border:1px solid #1d3b4d;
        border-radius:10px; padding:12px 14px; }
.row { display:flex; justify-content:space-between; gap:12px;
       border-bottom:1px solid #0b1c26; padding:4px 0; }
.row:last-child { border-bottom:0; }
.row span { color:#6f8a99; }
.row b { color:#eaf6fc; font-weight:normal; text-align:right; }
.on { color:#35d0ff !important; }
.off { color:#ff8a7a !important; }
form { display:flex; gap:10px; margin-top:20px; }
input { flex:1; background:#12222d; color:#eaf6fc; border:0; padding:14px;
        font:20px Consolas, monospace; border-radius:8px; }
button { background:#35d0ff; color:#04121a; border:0; padding:0 22px;
         font:20px Consolas, monospace; border-radius:8px; }
.q { color:#35d0ff; margin:16px 0 4px; }
.a { margin:0 0 14px; }
</style></head><body><h1>Cortana</h1>
<div class="grid">
<div class="card"><h2>Ollama telemetry</h2>
<div class="row"><span>Status</span><b id="o-status">...</b></div>
<div class="row"><span>Server</span><b id="o-url">...</b></div>
<div class="row"><span>Models on server</span><b id="o-models">...</b></div>
<div class="row"><span>Loaded now</span><b id="o-running">...</b></div>
<div class="row"><span>Last model</span><b id="o-model">...</b></div>
<div class="row"><span>Tokens (prompt / reply)</span><b id="o-tokens">...</b></div>
<div class="row"><span>Speed</span><b id="o-speed">...</b></div>
<div class="row"><span>Last load / total</span><b id="o-times">...</b></div>
</div>
<div class="card"><h2>Chat telemetry</h2>
<div class="row"><span>Turns</span><b id="c-turns">...</b></div>
<div class="row"><span>Errors</span><b id="c-errors">...</b></div>
<div class="row"><span>Last reply</span><b id="c-last">...</b></div>
<div class="row"><span>Average reply</span><b id="c-avg">...</b></div>
<div class="row"><span>Web lookup (last)</span><b id="c-web">...</b></div>
<div class="row"><span>Last answer</span><b id="c-chars">...</b></div>
<div class="row"><span>Up since</span><b id="c-up">...</b></div>
</div>
</div>
%s
<form method="post" action="/">
<input name="ask" autocomplete="off" autofocus>
<button>Ask</button></form>
<script>
function secs(ms) { return (ms / 1000).toFixed(1) + " s"; }
function put(id, value) { document.getElementById(id).textContent = value; }
async function refresh() {
  try {
    const d = await (await fetch("/telemetry", {cache: "no-store"})).json();
    const o = d.ollama, c = d.chat, st = document.getElementById("o-status");
    put("o-status", o.online ? "online" : "offline");
    st.className = o.online ? "on" : "off";
    put("o-url", o.url);
    put("o-models", o.models);
    put("o-running", o.running.length ? o.running.map(function (m) {
      return m.name + " (" + m.vram_mb + " MB)";
    }).join(", ") : "none");
    put("o-model", o.model || "-");
    put("o-tokens", o.prompt_tokens + " / " + o.tokens);
    put("o-speed", o.tokens ? o.tokens_per_s.toFixed(1) + " tokens/s" : "-");
    put("o-times", o.model ? o.load_s.toFixed(1) + " s / " + o.total_s.toFixed(1) + " s" : "-");
    put("c-turns", c.turns);
    put("c-errors", c.errors);
    put("c-last", c.turns ? secs(c.last_ms) : "-");
    put("c-avg", c.turns ? secs(c.avg_ms) : "-");
    put("c-web", c.turns ? secs(c.last_web_ms) : "-");
    put("c-chars", c.turns ? c.last_chars + " chars" : "-");
    put("c-up", c.uptime_s + " s from " + c.started);
  } catch (e) {
    put("o-status", "no answer from the PC");
  }
}
refresh();
setInterval(refresh, 2000);
</script>
</body></html>"""


def page(body=""):
    return (PAGE % body).encode("utf-8")


class Page(BaseHTTPRequestHandler):
    """One small page for the tablet browser."""

    def do_GET(self):
        if self.path.split("?")[0].rstrip("/") == "/telemetry":
            self._send(json.dumps(telemetry()).encode("utf-8"),
                       "application/json; charset=utf-8")
            return
        self._send(page())

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(
            self.rfile.read(size).decode("utf-8", "replace"))
        text = (form.get("ask") or [""])[0].strip()
        if not text:
            self._send(page())
            return
        reply = desktop_order(text)
        if reply is None:
            try:
                reply = answer(text)
            except brain.BrainError as exc:
                reply = str(exc)
        body = ('<p class="q">%s</p><p class="a">%s</p>'
                % (html.escape(text), html.escape(reply)))
        self._send(page(body))

    def _send(self, body, kind="text/html; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def lan_ip():
    """The address this PC has on the local network."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def lan_ips():
    """Every address this PC has on the local network."""
    found = []
    try:
        for card in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            address = card[4][0]
            if not address.startswith("127.") and address not in found:
                found.append(address)
    except OSError:
        pass
    main = lan_ip()
    if main != "127.0.0.1" and main not in found:
        found.insert(0, main)
    return found


def start_background():
    """Start the tablet page in a thread. Returns (server, error text)."""
    port = int(os.environ.get("CORTANA_PORT", "8756"))
    try:
        # All network cards, so the tablet can always reach this PC.
        server = ThreadingHTTPServer(("0.0.0.0", port), Page)
    except OSError as exc:
        return None, "Cannot open port %d: %s" % (port, exc)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, ""


def serve():
    """Serve the page for the tablet. The tablet finds it by itself."""
    port = int(os.environ.get("CORTANA_PORT", "8756"))
    try:
        # All network cards, so the tablet can always reach this PC.
        server = ThreadingHTTPServer(("0.0.0.0", port), Page)
    except OSError as exc:
        print("Cannot open port %d: %s" % (port, exc))
        return 1
    print("Cortana page on port %d. The tablet app finds it by itself."
          % port)
    for address in lan_ips():
        print("  http://%s:%d/" % (address, port))
    print("Press Find in the tablet app. If that fails, open one of the"
          " addresses above in the tablet browser.")
    print("If the tablet cannot open it, let Python through the Windows"
          " firewall (private network). Ctrl+C stops it.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


# -- start --------------------------------------------------------------
def check():
    """Print the brain, adb and the tablet."""
    print(NAME)
    print("  brain:", brain.base_url())
    try:
        names = brain.list_models()
        print("  models:", len(names), "on the server")
    except brain.BrainError as exc:
        print("  brain down:", str(exc).splitlines()[0])
    print("  adb:", tablet.adb_path())
    try:
        print("  tablet:", tablet.status())
    except tablet.TabletError as exc:
        print("  tablet:", exc)
    return 0


def main(argv):
    if "--check" in argv:
        return check()
    if "--serve" in argv:
        return serve()
    server, error = start_background()
    if error:
        log(error)
    else:
        log("tablet page on port %d" % server.server_address[1])
    root = tk.Tk()
    window = Window(root)
    try:
        root.mainloop()
    finally:
        window.shutdown()
        if server is not None:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
