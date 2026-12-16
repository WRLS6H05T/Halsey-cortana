"""Cortana: a second voice that talks with Halsey's brain and drives a tablet.

The brain is Ollama on this PC. The tablet is an Android device on the same
Wi-Fi, driven with adb. No code runs on the tablet.

Run: python cortana.py            the window on this PC
     python cortana.py --check    the brain, adb and the tablet
     python cortana.py --serve    a page for the tablet browser
"""

from __future__ import annotations

import html
import os
import queue
import re
import socket
import sys
import threading
import time
import tkinter as tk
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import brain
import speak
import tablet

BASE = Path(__file__).resolve().parent
LOG = BASE / "cortana.log"
NAME = "Cortana"

SYSTEM = """You are Cortana, a calm voice in this room. Halsey is your sister.
- Your replies are spoken aloud. One sentence; two only if asked.
- You can touch the tablet screen, type on it, press keys, open apps and
  take a picture of it. The owner gives those orders to you.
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


def log(text):
    """Write one line to the Cortana log."""
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + str(text).rstrip() + "\n")
    except OSError:
        pass


# -- the brain ----------------------------------------------------------
def answer(text, history=()):
    """One spoken answer from the model on this PC."""
    web_context, web_source = brain.web_context(text)
    messages = [{"role": "system", "content": SYSTEM}]
    if web_context:
        messages.append({"role": "system", "content": web_context})
    messages += [m for m in list(history)[-6:]
                 if m.get("role") in ("user", "assistant")]
    messages.append({"role": "user", "content": text})
    model, cap, keep = brain.pick_model(text)
    parts = list(brain.chat(messages, model=model, num_predict=cap,
                            keep_alive=keep))
    reply = brain.speakable("".join(parts)) or "I have no answer."
    return brain.cite_source(reply, web_source)


# -- the tablet ---------------------------------------------------------
def tablet_order(text):
    """Run a tablet order. Returns words to say, or None if it is no order."""
    text = str(text).strip().rstrip(" .!?")
    text = re.sub(r"(?i)^cortana[,\s]+", "", text)
    text = re.sub(r"(?i)^please\s+", "", text)
    low = text.lower()

    found = re.match(r"(?i)^(?:tap|press|touch)\s+(\d+)\s*[, ]\s*(\d+)$",
                     text)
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

    found = re.match(r"(?i)^open\s+(\S+)$", text)
    if found:
        want = found.group(1)
        tablet.open_app(APPS.get(want.lower(), want))
        return "Opened %s." % want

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
    """The words for a tablet order, or None. A tablet fault is a line."""
    try:
        return tablet_order(text)
    except tablet.TabletError as exc:
        return str(exc)


# -- the window ---------------------------------------------------------
class Window:
    """The Cortana window: a terminal that answers and gives orders."""

    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.history = []
        self.busy = False
        self.speaker = speak.Speaker(name=os.environ.get("CORTANA_VOICE"),
                                     enabled=True)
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

        self.say("sys", "Cortana on this PC. The brain is Halsey's model.")
        threading.Thread(target=self._start_status, daemon=True).start()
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
        self.speaker.say(text)

    def _poll(self):
        """Take work from other threads on the screen thread."""
        try:
            while True:
                kind, first, second = self.q.get_nowait()
                if kind == "answer":
                    self._show(first, second)
                elif kind == "error":
                    self._show_error(first)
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
        self.line("you", "You", text)
        words = tablet_say(text)
        if words is not None:
            self.history.append({"role": "user", "content": text})
            self.history.append({"role": "assistant", "content": words})
            self.say("sys", words)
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


# -- the tablet page ----------------------------------------------------
PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cortana</title><style>
body { background:#0b1c26; color:#d8eef8; font:20px/1.5 Consolas, monospace;
       margin:0; padding:24px; }
h1 { color:#35d0ff; font-size:26px; margin:0 0 18px; }
form { display:flex; gap:10px; margin-top:22px; }
input { flex:1; background:#12222d; color:#eaf6fc; border:0; padding:14px;
        font:20px Consolas, monospace; border-radius:8px; }
button { background:#35d0ff; color:#04121a; border:0; padding:0 22px;
         font:20px Consolas, monospace; border-radius:8px; }
.q { color:#35d0ff; margin:16px 0 4px; }
.a { margin:0 0 14px; }
</style></head><body><h1>Cortana</h1>%s
<form method="post" action="/">
<input name="ask" autocomplete="off" autofocus>
<button>Ask</button></form>
</body></html>"""


def page(body=""):
    return (PAGE % body).encode("utf-8")


class Page(BaseHTTPRequestHandler):
    """One small page for the tablet browser."""

    def do_GET(self):
        self._send(page())

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(
            self.rfile.read(size).decode("utf-8", "replace"))
        text = (form.get("ask") or [""])[0].strip()
        if not text:
            self._send(page())
            return
        try:
            reply = answer(text)
        except brain.BrainError as exc:
            reply = str(exc)
        body = ('<p class="q">%s</p><p class="a">%s</p>'
                % (html.escape(text), html.escape(reply)))
        self._send(page(body))

    def _send(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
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
    root = tk.Tk()
    Window(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
