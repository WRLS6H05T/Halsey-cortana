#!/usr/bin/env python3
"""Halsey. A round voice assistant that talks to Ollama on the SD card.

No text window. One circle: dim when idle, bright when she listens, rings and
bars when she speaks. The microphone stays open, so you can speak at any time.
If you speak while she talks, she stops and listens to you.

Click the circle to stop her voice. Right-click for the menu. Drag to move it.

    python halsey_chat.py                 show the circle
    python halsey_chat.py "question"      one answer in the terminal, spoken
    python halsey_chat.py --check         is the server up, and is the model there?

Settings (optional):
    HALSEY_MODEL=qwen2.5-coder:7b      self code edits
    HALSEY_CHAT_MODEL=qwen2.5:3b-instruct   quick spoken answers
    HALSEY_CODE_MODEL=qwen2.5-coder:7b     code in an answer
    HALSEY_DEEP_MODEL=qwen2.5:7b-instruct   hard questions
    HALSEY_EMBED_MODEL=nomic-embed-text     finds old notes
    HALSEY_VISION_MODEL=qwen2.5vl:3b        the eye on the screen
    HALSEY_URL=http://127.0.0.1:11434
    HALSEY_TIMEOUT=900

Say "use qwen 3.5 9b" to pick a model. Say "auto model" to go back.

Say "write ESP32 code for a BME280 on GPIO 21 and 22" to start the coding
team. The coding terminal shows the sub agents, the datasheets and the
extra context. Say "show coding terminal" or "hide coding terminal".
Say "reset yourself" to clear the talk and restart. Say "update yourself"
to install a newer copy from the updates folder.
"""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import socket
import ast
import subprocess
import sys
import textwrap
import threading
import traceback
import urllib.error
import urllib.request

from pathlib import Path
import time

import tkinter as tk
from tkinter import messagebox

import esp32_team
import pc_actions
import voice

# Let cortana.py share this running module for the tablet page.
if __name__ == "__main__":
    sys.modules.setdefault("halsey_chat", sys.modules[__name__])

DEFAULT_MODEL = "qwen2.5-coder:7b"
CHAT_MODEL = "qwen2.5:3b-instruct"  # small and fast for spoken answers
CODE_MODEL = "qwen2.5-coder:7b"     # writes code in an answer
DEEP_MODEL = "qwen2.5:7b-instruct"  # takes a hard question slowly
EMBED_MODEL = "nomic-embed-text"    # finds old notes by meaning
TITLE = "Halsey"
VERSION = "1.0"
BASE = Path(__file__).resolve().parent
NOTES = BASE / "notes.md"
MEMORY = BASE / "memory.json"
# Only a claim about herself. A normal answer that names an AI model,
# a language model or a PCB halo must pass.
IDENTITY = re.compile(
    r"\bi(?:'m| am) (?:an? )?(?:ai|language model|model|interface)\b"
    r"|\bi(?:'m| am) halsey from halo\b"
    r"|\bas (?:an? )?(?:ai|language model|model|assistant)\b"
    r"|\bas halsey from halo\b"
    r"|\bmy primary mode of communication\b"
    r"|\bi (?:do not|don't) have the (?:ability|capability) to "
    r"(?:open|access|browse)\b",
    re.I)
VERSION_FILE = BASE / "version.txt"
UPDATE_DIR = BASE / "updates"
BACKUP_DIR = BASE / "backup"
UPDATE_FILES = ("halsey_chat.py", "voice.py", "pc_actions.py",
                "esp32_team.py")
SELF_FILE = BASE / "self.md"          # rules the owner gave her
IDEAS = BASE / "ideas.md"             # feature ideas she has said
HEARD = BASE / "heard.log"
RESEARCH = BASE / "research.json"     # the topic and the notes she has read
RECALL = BASE / "recall.json"         # note lines and the meaning of each
RESEARCH_MAX = 6                       # pages for one research
RESEARCH_GAP = 12                      # seconds between pages
PENDING = BASE / "edit_pending.json"  # set before a self-edit restart
ROLLED_BACK = ""                       # name of a file put back at start
CAPABILITIES = ("open programs, folders, files and sites in an app, switch "
                "to, minimise and close open app windows, search the web, "
                "type and press keys, click the buttons on the screen, scroll, "
                "save notes, "
                "look up biology, anatomy and biomechanics on the web, read AI "
                "and hardware news, look at the screen, research a "
                "topic in the background and summarize it, run a light "
                "security check, open Freebuff with a task, update your own "
                "code, reset yourself, and code for an ESP32 with sub agents "
                "in a coding terminal that shows datasheets and notes")
SIZE = 260
CENTER = SIZE // 2
MIC_Y = 20                     # the mute button above the circle
MIC_R = 15
TRANSPARENT = "#ff00fe"  # key colour: these pixels are see-through

SYSTEM = """You are Halsey, a calm voice assistant in this room.
- Your replies are spoken aloud. Always use one short sentence, 20 words or less.
- Keep long details out of speech. Put code, lists, file paths, web links, tables and long numbers in the chat window only. Do not read them aloud.
- Code: one block, file name first line (# file: name.py). Say what it does in one short sentence.
- You can open programs, folders, files and pages, switch to, minimise
  and close app windows, type, press keys, click the named buttons on the
  screen, scroll, research a topic in the background, take notes and write
  code. Never say you cannot.
- A note about what is on the owner's screen may come with the question.
  Use it to answer about what the owner sees or asks about the screen.
- For light security you only look: Defender, the firewall and open doors
  of this PC, the red flags of a link, and the certificate of a site. You
  change nothing and you try nothing against another system.
- For biology, anatomy and biomechanics, use the web notes when they are
  given. Name the source in a few words. Do not read web links aloud.
- If unsure, say so in one short sentence.
- Never ask a question. Do not ask for the owner's name, title or setup again. Answer the owner and stop.
- Never talk about being an AI, a model, an interface or a character.
- Do not use a title unless one is given below.
"""

TITLE_QUESTION = "Should I call you sir, miss, or missus?"

# "open google", "can you open google?", "please open google."
SAY_PREFIX = (r"^(?:halsey[,\s]+)?(?:(?:can|could|would|will)\s+you\s+)?"
              r"(?:please\s+)?")

# Spoken words for the web browser when no browser name is given.
BROWSER_WORDS = ("browser", "web browser", "default browser", "my browser",
                 "google browser", "chrome", "google chrome", "internet",
                 "the internet", "web", "the web")


def _is_app_name(name):
    low = " ".join(str(name or "").lower().split()).strip(" .!?")
    return low in BROWSER_WORDS or pc_actions.has_app(name)


# Filler words at the start of a spoken order: "Okay, go ahead and open ...".
LEAD_WORDS = re.compile(
    r"^(?:(?:ok(?:ay)?|alright|all\s+right|so|well|now|and|then|also|just|"
    r"please|halsey|hey|yes|yeah|go\s+ahead(?:\s+and)?|"
    r"i\s+need\s+you\s+to|i\s+want\s+you\s+to|"
    r"i'?d\s+like\s+(?:you\s+to|to)|i\s+would\s+like\s+(?:you\s+to|to)|"
    r"(?:can|could|would|will)\s+you(?:\s+please)?)"
    r"(?:[\s,]+|$))+", re.I)


def _tidy_command(text):
    """Drop filler words at the start of a spoken order."""
    text = " ".join(str(text or "").strip().split())
    return LEAD_WORDS.sub("", text, count=1).strip()


def _site_name(text):
    """A web address from spoken words, or empty for words that are not one."""
    clean = str(text or "").strip(" .!?\"'").lower()
    clean = re.sub(r"^(?:https?://)?(?:www\.)?", "", clean)
    if re.match(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?$", clean):
        return clean
    if re.match(r"^[a-z0-9-]+$", clean):
        return clean + ".com"
    return ""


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
    # "with" or "using": either side may be the app.
    if left_app and not right_app:
        return left, right
    if right_app and not left_app:
        return right, left
    return None, None

# Said at start. The long line is the answer to "are you there".
INTRO = "Systems online."
PRESENT = "I am Halsey, and your models stay on your card."
PRESENT_ASK = re.compile(
    r"\b(?:are you there|you there|are you around|are you awake)\b", re.I)

# Coming back after this long gets a dry welcome.
GAP_LINE = "Took you long enough."
GAP_SECONDS = 6 * 3600


class _Tee:
    """Write text to the console and put a copy in the chat window."""

    def __init__(self, stream, q, tag):
        self.stream = stream
        self.q = q
        self.tag = tag

    def write(self, text):
        text = str(text)
        if self.stream is not None:
            try:
                self.stream.write(text)
            except (OSError, ValueError):  # console closed under us
                pass
        line = text.rstrip()
        if line.strip():
            self.q.put(("console", self.tag, line))
        return len(text)

    def flush(self):
        if self.stream is not None:
            try:
                self.stream.flush()
            except (OSError, ValueError):
                pass

    def isatty(self):
        return False


class UpdateError(RuntimeError):
    """A problem with the update folder that the owner can act on."""


def _version_parts(text):
    return [int(x) for x in re.findall(r"\d+", str(text))] or [0]


def current_version():
    """The version written on the card, or the one in this file."""
    try:
        text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return VERSION
    return text or VERSION


def find_update():
    """Return (version, folder) when updates/ is newer and complete.

    None means there is nothing new. A folder that claims a newer version
    but is broken raises UpdateError with the exact problem.
    """
    if not UPDATE_DIR.is_dir():
        return None
    try:
        version = (UPDATE_DIR / "version.txt").read_text(
            encoding="utf-8").strip()
    except OSError:
        return None
    if not version:
        return None
    if _version_parts(version) <= _version_parts(current_version()):
        return None
    for name in UPDATE_FILES:
        path = UPDATE_DIR / name
        if not path.is_file():
            raise UpdateError(f"The update folder has no {name}.")
        if path.stat().st_size < 500:
            raise UpdateError(f"The update file {name} is nearly empty.")
    return version, UPDATE_DIR


def apply_update(version, folder):
    """Back up, stage the new files, swap them in, then write the version.

    A failed copy leaves the old files in place and the old version.
    """
    staged = []
    try:
        BACKUP_DIR.mkdir(exist_ok=True)
        for name in UPDATE_FILES:
            if (BASE / name).is_file():
                shutil.copy2(BASE / name, BACKUP_DIR / name)
        for name in UPDATE_FILES:
            temp = BASE / (name + ".new")
            shutil.copy2(Path(folder) / name, temp)
            staged.append((temp, BASE / name))
        for temp, target in staged:
            os.replace(temp, target)
        VERSION_FILE.write_text(str(version).strip() + "\n", encoding="utf-8")
    except OSError as exc:
        for temp, _target in staged:
            try:
                temp.unlink()
            except OSError:
                pass
        for name in UPDATE_FILES:
            backup = BACKUP_DIR / name
            if not backup.is_file():
                continue
            try:
                shutil.copy2(backup, BASE / name)
            except OSError:
                pass
        raise UpdateError(f"The update failed: {exc}") from exc


def own_rules():
    """The rules the owner gave her. Empty when she has none."""
    try:
        return SELF_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def system_prompt(title=None):
    """The system message, with the owner's title and rules."""
    text = SYSTEM
    if title:
        text += f'\n- Address the owner as "{title}".'
    rules = own_rules()
    if rules:
        text += "\n\nThe owner gave you these rules. Follow them.\n" + rules
    return text


def settle_edit():
    """Undo a self-edit when the start after it did not stay up."""
    try:
        data = json.loads(PENDING.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    name = str(data.get("file") or "")
    backup = Path(str(data.get("backup") or ""))
    tries = int(data.get("tries") or 0)
    if tries >= 1 and name in UPDATE_FILES and backup.is_file():
        try:
            shutil.copy2(backup, BASE / name)
            PENDING.unlink()
        except OSError:
            pass
        return name
    data["tries"] = tries + 1
    try:
        PENDING.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return ""


def _read_function(raw):
    """Read {"function": ..., "code": ...} from the model's reply."""
    match = re.search(r"\{.*\}", str(raw or ""), re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    name = str(data.get("function") or "").strip()
    code = str(data.get("code") or "")
    code = "\n".join(ln for ln in code.splitlines()
                     if not ln.strip().startswith("```"))
    code = textwrap.dedent(code).strip("\n")
    if not re.match(r"^[A-Za-z_]\w*$", name):
        return None
    if not re.match(r"^(?:async\s+)?def\s+", code):
        return None
    return name, code


def _swap_function(text, name, code):
    """Put a new version of one function in place of the old one."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    found = [node for node in ast.walk(tree)
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name == name]
    if len(found) != 1:
        return None
    node = found[0]
    lines = text.splitlines(keepends=True)
    start = node.lineno - 1
    if node.decorator_list:
        start = min(d.lineno for d in node.decorator_list) - 1
    lead = re.match(r"[ \t]*", lines[start]).group(0)
    body = "\n".join((lead + ln) if ln.strip() else ln
                     for ln in code.splitlines())
    return "".join(lines[:start] + [body + "\n"] + lines[node.end_lineno:])


def recent_requests(limit=12):
    """The last phrases the owner said, newest last."""
    try:
        lines = HEARD.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found = []
    for line in lines.splitlines():
        if "[accepted]" not in line or "|" not in line:
            continue
        said = line.split("|", 1)[1].strip()
        if said and not said.startswith("["):
            found.append(said)
    return found[-limit:]


SECURITY_PC = re.compile(
    r"\bsecurity check\b|\bcheck (?:my |the |this )?(?:pc|computer|laptop|"
    r"security|firewall|defender)\b|\bis (?:my|this) (?:pc|computer|laptop) "
    r"(?:safe|secure)\b|\bam i safe\b|\bhow safe is (?:my|this)\b|"
    r"\bwhat ports? are open\b|\bopen ports?\b|\bis (?:my|the) firewall on\b",
    re.I)
SECURITY_TIPS = re.compile(
    r"\b(?:password|passphrase)s? (?:tips?|rules?|advice)\b|"
    r"\bstrong (?:password|passphrase)\b|"
    r"\b(?:make|create|choose|pick) a (?:good|strong|safe) "
    r"(?:password|passphrase)\b|\bsafe passwords?\b", re.I)
SECURITY_CERT = re.compile(r"\b(?:certificate|ssl|tls)\b", re.I)
SECURITY_LINK = re.compile(r"\b(?:link|url|website|site|address)\b", re.I)
SECURITY_ASK = re.compile(
    r"\b(?:check|checks|scan|test|verify|is|are|safe|trust|look at)\b", re.I)
BARE_URL = re.compile(r"https?://[^\s<>\"']+", re.I)
URL_TOKEN = re.compile(
    r"\b((?:https?://)?(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:/\S*)?)", re.I)

PASSWORD_TIPS = ("Use one long pass phrase you can remember, with three or "
                 "four unrelated words. Do not use the same password on two "
                 "sites. Turn on two step login where the site offers it.")


def security_kind(text):
    """Read a light security request: (kind, value). kind None when not one."""
    phrase = " ".join(str(text or "").split())
    low = phrase.lower()
    found = BARE_URL.search(phrase) or URL_TOKEN.search(phrase)
    value = found.group(0) if found else ""
    value = value.rstrip(".,!?;:)")
    if SECURITY_CERT.search(low):
        return "cert", value
    if value and (SECURITY_ASK.search(low) or SECURITY_LINK.search(low)
                  or re.search(r"\b(?:phish\w*|scam)\b", low)):
        return "link", value
    if SECURITY_TIPS.search(low):
        return "tips", ""
    if SECURITY_PC.search(low):
        return "pc", ""
    return None, ""


NEWS_ASK = re.compile(
    r"^(?:halsey[,\s]+)?(?:what'?s|what is|any|tell me|give me|show me|"
    r"latest|news|headlines)\b", re.I)
NEWS_WORD = re.compile(r"\b(?:news|headlines)\b", re.I)


def news_kind(text):
    """Kind of news asked for: ai, hardware, dev, or None."""
    low = str(text or "").lower().replace("a.i.", "ai")
    if not NEWS_ASK.search(low) or not NEWS_WORD.search(low):
        return None
    words = set(re.findall(r"[a-z]+", low))
    if "ai" in words or "artificial" in words:
        return "ai"
    if {"hardware", "chip", "chips", "board", "boards"} & words:
        return "hardware"
    return "dev"


SPEECH_MAX = 150


def speakable(text):
    """Cut a capped answer back to its last full sentence."""
    body = str(text or "").strip()
    if not body or body[-1] in ".!?\"')]}":
        return body
    cut = max(body.rfind("."), body.rfind("!"), body.rfind("?"))
    return body[:cut + 1] if cut >= 15 else body


def speech_text(text, limit=SPEECH_MAX):
    """Make one short spoken sentence. Code, links and long details stay out."""
    body = str(text or "")
    body = re.sub(r"```.*?(?:```|$)", " ", body, flags=re.S)
    body = re.sub(r"`[^`\n]*`", " ", body)
    body = re.sub(r"https?://\S+", " ", body)
    body = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", body)
    body = re.sub(r"^\s{0,3}(?:#+|[-*+]|\d+[.)])\s+", "", body,
                  flags=re.M)
    body = re.sub(r"[*_#>|]+", " ", body)
    body = " ".join(body.split())
    if not body:
        return ""
    stop = re.search(r"[.!?](?=\s|$)", body)
    if stop:
        body = body[:stop.end()].strip()
    if len(body) > limit:
        cut = body[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        if len(cut) < 20:
            cut = body[:limit].rstrip(" ,;:-")
        body = cut + "."
    if body[-1] not in ".!?":
        body = body.rstrip("\"')]}") + "."
    return body


RESEARCH_STOP = re.compile(
    r"\b(?:stop|cancel|end|quit|halt)\b.*\bresearch\b", re.I)
RESEARCH_SUMMARY = re.compile(
    r"\b(?:summari[sz]e|summary)\b.*\bresearch\b|\bresearch summary\b|"
    r"\bread (?:me )?(?:the |your )?research\b|"
    r"\bgive me the research\b|\bwhat did you find(?: out)?\b|"
    r"\bi(?:'m| am) ready\b|\bready to hear\b|\bwhat have you found\b", re.I)
RESEARCH_STATUS = re.compile(
    r"\bhow is (?:the |your )?research\b|\bresearch progress\b|"
    r"\bwhat are you researching\b|\bresearch status\b", re.I)
RESEARCH_START = (
    re.compile(r"^(?:halsey[,\s]+)?(?:please\s+)?(?:start|begin|do)\s+"
               r"(?:an?\s+)?(?:autonomous\s+)?research\b"
               r"(?:\s+(?:on|about|into)\s+(.+))?[.!?]?$", re.I | re.S),
    re.compile(r"^(?:halsey[,\s]+)?(?:please\s+)?(?:start|begin)\s+"
               r"researching\s+(.+)$", re.I | re.S),
    re.compile(r"^(?:halsey[,\s]+)?(?:please\s+)?research\s+(.+?)\s+"
               r"(?:on your own|in the background|by yourself|autonomously|"
               r"for me)[.!?]?$", re.I | re.S),
    re.compile(r"^(?:halsey[,\s]+)?autonomous research"
               r"(?:\s+(?:on|about|into)\s+(.+))?[.!?]?$", re.I | re.S),
)


def research_kind(text):
    """Read a research command: (kind, topic). kind None when not one."""
    phrase = " ".join(str(text or "").split())
    if RESEARCH_STOP.search(phrase):
        return "stop", ""
    if RESEARCH_SUMMARY.search(phrase):
        return "summary", ""
    if RESEARCH_STATUS.search(phrase):
        return "status", ""
    for pattern in RESEARCH_START:
        found = pattern.match(phrase)
        if found:
            topic = next((g for g in found.groups() if g), "")
            return "start", topic.strip(" .!?")
    return None, ""


def load_research():
    """The saved research, or an empty dict."""
    try:
        data = json.loads(RESEARCH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_research(state):
    try:
        RESEARCH.write_text(json.dumps(state, indent=1), encoding="utf-8")
    except OSError as exc:
        log_error("research save: " + str(exc))


def pages_word(count):
    return str(count) + (" page" if count == 1 else " pages")


def title_from(text):
    """Read sir, miss or missus from the answer. None means no match."""
    words = re.findall(r"[a-z']+", str(text).lower())
    if "mrs" in words or "missus" in words or "misses" in words:
        return "Mrs"
    if "ms" in words or "miss" in words:
        return "Ms"
    if "sir" in words:
        return "sir"
    if "madam" in words or "ma'am" in words:
        return "madam"
    return None

PALETTE = {
    "idle": ("#1f5f78", "#0b1c26"),
    "listening": ("#35d0ff", "#0a2a3a"),
    "thinking": ("#b388ff", "#191030"),
    "speaking": ("#4fc3f7", "#0a1e2e"),
    "error": ("#ff5370", "#2a0a12"),
}

CHAT_BG = "#0b1c26"              # the chat window beside the circle
CHAT_FG = "#d8eef8"

BARGE_WORDS = {"stop", "quiet", "enough", "wait", "halsey", "no"}
# While she speaks the ears stay open, but only a loud stop word cuts in.
# Her own voice peaks at about 0.04 at the microphone on this PC.
BARGE_LEVEL = float(os.environ.get("HALSEY_BARGE_LEVEL", "0.05"))

SCREEN_PHRASES = (
    "look at my screen", "look at the screen", "look at my display",
    "look at this", "check my screen", "check the screen",
    "what is on my screen", "what's on my screen",
    "what is on the screen", "what's on the screen",
    "read my screen", "read the screen", "see my screen",
    "can you see my screen", "can you see the screen",
    "can you see my display", "describe my screen", "describe the screen",
    "what do you see", "what can you see", "what am i looking at",
    "what is this on screen", "what's this on screen")

# How often the screen reader takes a fresh look while Halsey is idle.
SCREEN_EVERY = float(os.environ.get("HALSEY_SCREEN_EVERY", "4"))
SCREEN_FRESH = 120.0   # a screen note older than this is not used

YES_WORDS = {"yes", "yeah", "yep", "sure", "ok", "okay", "do it",
             "go ahead", "please do", "affirmative"}

# Orders for the coding terminal. "open terminal" alone still opens the
# Windows terminal app.
SHOW_TERMINAL = re.compile(
    r"^(?:halsey[,\s]+)?(?:please\s+)?(?:"
    r"(?:show|display)\s+(?:the\s+|your\s+|my\s+)?"
    r"(?:(?:coding|esp32|code|datasheet|notes?)\s+)?terminal(?:s)?|"
    r"(?:open|bring\s+up)\s+(?:the\s+|your\s+)?"
    r"(?:coding|esp32|code|datasheet)\s+terminal(?:s)?)[.!?]*$", re.I)
HIDE_TERMINAL = re.compile(
    r"^(?:halsey[,\s]+)?(?:please\s+)?(?:"
    r"hide\s+(?:the\s+|your\s+|my\s+)?"
    r"(?:(?:coding|esp32|code|datasheet|notes?)\s+)?terminal(?:s)?|"
    r"close\s+(?:the\s+|your\s+)?"
    r"(?:coding|esp32|code|datasheet)\s+terminal(?:s)?)[.!?]*$", re.I)


class ChatError(RuntimeError):
    """A problem the user can act on."""


LOG = Path(__file__).resolve().parent / "error.log"


def log_error(text):
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + str(text).rstrip() + "\n")
    except OSError:
        pass


def web_lookup(text):
    """Web notes for a biology, anatomy or biomechanics question.

    Returns (context for the model, source name). Empty when the question
    is not about these subjects or when the web cannot be reached.
    """
    if not pc_actions.science_question(text):
        return "", ""
    try:
        notes = pc_actions.web_reference(text)
    except pc_actions.ActionError as exc:
        log_error("web lookup: " + str(exc))
        return "", ""
    if not notes:
        return "", ""
    source = notes[0].get("source") or "the web"
    log_error("web lookup: " + ", ".join(n.get("url", "") for n in notes))
    context = (
        "Web notes from the open web. Use them to answer the owner. "
        "If they do not answer, say so. Keep one short sentence for "
        "speaking. Name the source briefly, for example: Source: "
        + source + ". Do not read a link aloud.\n\n"
        + pc_actions.reference_context(notes))
    return context, source


# -- settings -----------------------------------------------------------
def base_url():
    url = (os.environ.get("HALSEY_URL") or "http://127.0.0.1:11434").strip()
    if not url.startswith("http"):
        url = "http://" + url
    return url.rstrip("/")


def model_name():
    return (os.environ.get("HALSEY_MODEL") or DEFAULT_MODEL).strip()


def chat_model():
    """The small model that writes spoken answers."""
    return (os.environ.get("HALSEY_CHAT_MODEL") or CHAT_MODEL).strip()


def code_model():
    """The model that writes code."""
    return (os.environ.get("HALSEY_CODE_MODEL") or CODE_MODEL).strip()


def deep_model():
    """The bigger model for a hard question."""
    return (os.environ.get("HALSEY_DEEP_MODEL") or DEEP_MODEL).strip()


def embed_model():
    """The small model that turns words into numbers."""
    return (os.environ.get("HALSEY_EMBED_MODEL") or EMBED_MODEL).strip()


def timeout():
    return int(os.environ.get("HALSEY_TIMEOUT", "900"))


# -- colour helpers -----------------------------------------------------
def _blend(a, b, t):
    t = max(0.0, min(1.0, t))
    pa = tuple(int(a[i:i + 2], 16) for i in (1, 3, 5))
    pb = tuple(int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(int(pa[i] + (pb[i] - pa[i]) * t) for i in range(3))


# -- ollama -------------------------------------------------------------
def _get(path):
    req = urllib.request.Request(base_url() + path,
                                 headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.URLError as exc:
        raise ChatError(
            "The model server is not running.\n"
            "Start it with Start Halsey.bat, or run: ollama serve"
        ) from exc


def list_models():
    data = _get("/api/tags")
    return [m.get("name", "?") for m in data.get("models", [])]


_MODELS = {"at": 0.0, "names": []}


def installed_models(max_age=60):
    """The model names on the card. Kept for a minute."""
    now = time.time()
    if _MODELS["names"] and now - _MODELS["at"] < max_age:
        return list(_MODELS["names"])
    try:
        names = list_models()
    except ChatError:
        return list(_MODELS["names"])
    _MODELS["at"] = now
    _MODELS["names"] = names
    return list(names)


same_model = pc_actions.same_model  # one rule for both files


def has_model(name):
    """True when a model with this name is on the card."""
    return bool(name) and any(same_model(n, name) for n in installed_models())


DEEP_ASK = re.compile(
    r"\b(?:think (?:hard|carefully|again)|take your time|in detail|"
    r"step by step|analy[sz]e|compare|prove|work (?:it )?out|solve|"
    r"make a plan|plan (?:for|out))\b", re.I)
RECALL_ASK = re.compile(
    r"\b(?:remember|recall|remind me|earlier|last time|used to|"
    r"what did (?:i|you) (?:say|tell)|notes? (?:about|on))\b", re.I)
MODEL_ASK = re.compile(
    r"\b(?:what|which|list|tell me)\b.*\bmodels?\b|"
    r"\bmodels? (?:do you|can you) (?:have|use)\b", re.I)
CODE_ASK = re.compile(
    r"\b(?:code|script|program|function|sketch|python|arduino|c\+\+|ino)\b",
    re.I)
USE_MODEL = re.compile(
    r"^(?:halsey[,\s]+)?(?:please\s+)?(?:use|"
    r"switch\s+(?:the\s+)?model\s+to|change\s+(?:the\s+)?model\s+to|"
    r"set\s+(?:the\s+)?model\s+to|talk\s+(?:with|using))\s+"
    r"(?:the\s+)?(?:model\s+)?(.+?)(?:\s+model)?[.!?]*$", re.I | re.S)
AUTO_MODEL = re.compile(
    r"^(?:halsey[,\s]+)?(?:please\s+)?(?:"
    r"(?:use|switch(?:\s+back)?\s+to|go\s+back\s+to|back\s+to)\s+"
    r"(?:the\s+)?(?:automatic|auto|default|normal)(?:\s+model)?|"
    r"(?:automatic|auto|default|normal)\s+model|"
    r"reset\s+(?:the\s+)?model(?:\s+choice)?)[.!?]*$", re.I)
_NUM_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15",
    "point": ".",
}
_NUM_RE = re.compile(r"\b(?:" + "|".join(_NUM_WORDS) + r")\b")
CHOSEN_MODEL = {"name": ""}


def _norm_model(text):
    """Turn 'Qwen 3.5 nine B' into 'qwen359b' for an easy match."""
    low = _NUM_RE.sub(lambda m: _NUM_WORDS[m.group(0)],
                      str(text or "").lower())
    return re.sub(r"[^a-z0-9]", "", low)


def _chat_models(names=None):
    """The model names that can talk. The notes finder is not one."""
    if names is None:
        try:
            names = list_models()
        except ChatError:
            names = installed_models()
    return [n for n in names if n and "embed" not in n.lower()]


def resolve_model(phrase, names=None):
    """Match a spoken or typed model name to a model on the card. Else ''."""
    names = _chat_models(names)
    want = _norm_model(phrase)
    if not want:
        return ""
    for name in names:
        if _norm_model(name) == want:
            return name
    bases = [n for n in names
             if _norm_model(n.split(":", 1)[0]) == want]
    if len(bases) == 1:
        return bases[0]
    if bases:
        for pick in (deep_model(), chat_model(), code_model()):
            for name in bases:
                if same_model(name, pick):
                    return name
        for name in bases:
            if name.lower().endswith(":latest"):
                return name
        return sorted(bases)[-1]
    loose = [n for n in names
             if _norm_model(n.split(":", 1)[0]).startswith(want)]
    if len(loose) == 1:
        return loose[0]
    return ""


def use_model_order(text):
    """Read 'use <model>' or 'auto model'. Return a reply to speak, or None."""
    text = " ".join(str(text or "").split())
    if not text:
        return None
    if AUTO_MODEL.match(text):
        CHOSEN_MODEL["name"] = ""
        return "Back to automatic model choice."
    if re.match(r"^(?:halsey[,\s]+)?(?:please\s+)?use\s+freebuff\b",
                text, re.I):
        return None
    found = USE_MODEL.match(text)
    if not found:
        return None
    names = _chat_models()
    if not names:
        return "I cannot reach the models on the card right now."
    phrase = found.group(1).strip(" .!?\"'")
    name = resolve_model(phrase, names)
    if not name:
        return ("I do not have that model on the card. "
                "Say what models do you have.")
    CHOSEN_MODEL["name"] = name
    return "Using " + name + " now."


def models_reply(text):
    """Read 'what models do you have'. Return a reply to speak, or None."""
    if not MODEL_ASK.search(text) or re.search(r"\bollama\b", text, re.I):
        return None
    names = _chat_models(installed_models())
    if not names:
        return "I do not see the models on the card."
    chosen = CHOSEN_MODEL["name"]
    if chosen:
        return ("I use " + chosen + " now. Models on the card: "
                + ", ".join(names) + ".")
    return "Models on the card: " + ", ".join(names) + "."


def pick_model(text):
    """The model for this request, its token cap and its keep time.

    Code goes to the coder. A hard question goes to the big model. A normal
    reply stays on the small fast one. A model that is not on the card is
    skipped, so the answer still starts. 'Use <model>' picks one by voice.
    """
    if CHOSEN_MODEL["name"]:
        return CHOSEN_MODEL["name"], 400, "10m"
    if has_model(code_model()) and CODE_ASK.search(text):
        return code_model(), 400, "10m"
    if has_model(deep_model()) and DEEP_ASK.search(text):
        return deep_model(), 400, "10m"
    return chat_model(), 62, "30m"


def warm_model(name, minutes="30m", system=None):
    """Load a model now and keep it in memory.

    When system is given, also read the system prompt once, so the first
    answer does not wait while the model reads the rules. Use the same
    options as chat_stream: Ollama loads the model again when the context
    size changes, so a warm without them did not help.
    """
    options = {
        "num_thread": max(4, (os.cpu_count() or 4)),
        "num_ctx": 2048,
    }
    if system:
        path = "/api/chat"
        payload = {
            "model": name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": "hi"},
            ],
            "stream": False,
            "keep_alive": minutes,
            "think": False,
            "options": dict(options, temperature=0, num_predict=1),
        }
    else:
        path = "/api/generate"
        payload = {
            "model": name,
            "keep_alive": minutes,
            "think": False,
            "options": options,
        }
    req = urllib.request.Request(
        base_url() + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            resp.read()
        log_error("warm " + name)
    except (urllib.error.URLError, OSError) as exc:
        log_error("warm failed %s: %s" % (name, exc))


LAST_OLLAMA = {}


def _save_ollama(data, model):
    """Keep the numbers of the last reply for telemetry."""
    tokens = int(data.get("eval_count") or 0)
    eval_ns = int(data.get("eval_duration") or 0)
    stats = {
        "model": str(model or ""),
        "at": time.time(),
        "prompt_tokens": int(data.get("prompt_eval_count") or 0),
        "tokens": tokens,
        "load_s": round(float(data.get("load_duration") or 0) / 1e9, 2),
        "eval_s": round(eval_ns / 1e9, 2),
        "total_s": round(float(data.get("total_duration") or 0) / 1e9, 2),
        "tokens_per_s": (round(tokens / (eval_ns / 1e9), 1)
                         if tokens and eval_ns else 0.0),
    }
    LAST_OLLAMA.clear()
    LAST_OLLAMA.update(stats)


def chat_stream(messages, model=None, temperature=0.6, num_predict=60,
                keep_alive="30m", num_ctx=2048):
    """Send the chat to Ollama and yield the answer in pieces."""
    payload = {
        "model": model or model_name(),
        "messages": messages,
        "stream": True,
        "keep_alive": keep_alive,
        "think": False,  # answer only; no long thinking block
        "options": {
            "temperature": temperature,
            "num_predict": num_predict,
            "num_thread": max(4, (os.cpu_count() or 4)),
            "num_ctx": num_ctx,
        },
    }
    req = urllib.request.Request(
        base_url() + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout()) as resp:
            for raw in resp:
                line = raw.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if data.get("error"):
                    raise ChatError(str(data["error"]))
                piece = (data.get("message") or {}).get("content") or ""
                if piece:
                    yield piece
                if data.get("done"):
                    _save_ollama(data, model or model_name())
                    log_error(
                        "ollama: prompt=%s tokens=%s load=%.1fs eval=%.1fs"
                        % (data.get("prompt_eval_count"),
                           data.get("eval_count"),
                           (data.get("load_duration") or 0) / 1e9,
                           (data.get("eval_duration") or 0) / 1e9))
                    return
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:400]
        hint = ""
        if exc.code == 404:
            hint = f"\nThe model is not on the card. Run: ollama pull {model or model_name()}"
        raise ChatError(f"HTTP {exc.code} from Ollama.{hint}\n{body}") from exc
    except urllib.error.URLError as exc:
        raise ChatError(
            "Cannot reach the model server. Start it with Start Halsey.bat,"
            " or run: ollama serve"
        ) from exc


# -- memory by meaning --------------------------------------------------
def _post(path, payload, timeout=120):
    req = urllib.request.Request(
        base_url() + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise ChatError("The model server said no: HTTP %d." % exc.code) from exc
    except urllib.error.URLError as exc:
        raise ChatError("Cannot reach the model server.") from exc


def embed_text(text):
    """The meaning of a text as a list of numbers."""
    data = _post("/api/embed", {"model": embed_model(), "input": text})
    vectors = data.get("embeddings") or []
    if not vectors:
        raise ChatError("The notes model sent no numbers.")
    # Five places are enough to compare two meanings, and the file stays small.
    return [round(float(x), 5) for x in vectors[0]]


def _cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def load_recall():
    """The saved meaning of each note line. {line: numbers}."""
    try:
        data = json.loads(RECALL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {line: vec for line, vec in data.items()
            if isinstance(vec, list) and vec}


def save_recall(index):
    """Write the note meanings to the card. A failure is only logged."""
    try:
        RECALL.write_text(json.dumps(index), encoding="utf-8")
    except OSError as exc:
        log_error("recall save: " + str(exc))


def note_lines():
    """The note lines on the card, newest last. None if the file will not read."""
    try:
        text = NOTES.read_text(encoding="utf-8")
    except OSError:
        return None
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith("-")]


def recall_notes(query, limit=3, floor=0.45):
    """Note lines that match the question by meaning, best first."""
    lines = note_lines()
    if lines is None:
        if not NOTES.exists():
            save_recall({})           # the notes are gone, so the cache goes too
        return []
    lines = list(dict.fromkeys(lines))   # one copy of each line
    saved = load_recall()
    live = set(lines)
    # Forget the lines that are no longer in the notes file.
    index = {line: vec for line, vec in saved.items() if line in live}
    if not lines or not has_model(embed_model()):
        if len(index) != len(saved):
            save_recall(index)        # the stale lines are gone
        return []
    try:
        asked = embed_text(query)
    except ChatError as exc:
        log_error("recall: " + str(exc))
        return []
    added = 0
    for line in lines:
        if line in index or added >= 40:
            continue
        try:
            index[line] = embed_text(line)
        except ChatError as exc:
            log_error("recall note: " + str(exc))
            break
        added += 1
    if added or len(index) != len(saved):
        save_recall(index)
    scored = []
    for line in lines:
        score = _cosine(asked, index.get(line) or [])
        if score >= floor:
            scored.append((score, line))
    scored.sort(reverse=True)
    return [line[2:].strip() for _score, line in scored[:limit]]


# -- the circle ---------------------------------------------------------
class OrbApp:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        # Keep the console, and copy every line into the chat window.
        self._out, self._err = sys.stdout, sys.stderr
        sys.stdout = _Tee(self._out, self.q, "out")
        sys.stderr = _Tee(self._err, self.q, "err")
        self.speaker = voice.Speaker(enabled=True)
        self.listener = voice.Listener(on_phrase=self._on_phrase,
                                       on_level=self._on_level,
                                       on_end=self._on_end,
                                       on_drop=self._on_drop_audio)
        self.level = 0.0
        self._ears_ready = False
        self._ears_began = 0.0
        self._last_ear_error = ""
        self.title = None
        self.title_settled = False
        self.away = False
        self.armed = False
        self.listen_timer = None
        self.pending = None
        self.confirming = False
        self.last_window = None
        self.spoken = []
        self.awaiting_title = False
        self.title_tries = 0
        self.title_timer = None
        self.busy = False
        self.speaking = False
        self.speech_id = 0
        self.ask_id = 0
        self.stopped_ask = -1
        self.end_at = 0.0
        self.last_spoken = ""
        self.screen_note = ""
        self.screen_at = 0.0
        self._screen_error = ""
        self._alive = True
        self.page_server = None
        self.state = "idle"
        self.messages = [{"role": "system", "content": system_prompt()}]
        self._load_memory()
        self.requests = 0
        self.next_idea = 30
        self.phase = 0.0
        self.press = None
        self.dragged = False
        self.ticks = 0

        root.title(TITLE)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{SIZE}x{SIZE}+{sw - SIZE - 70}+{sh - SIZE - 150}")
        root.configure(bg=TRANSPARENT)

        self.canvas = tk.Canvas(root, width=SIZE, height=SIZE, bg=TRANSPARENT,
                                highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Button-3>", self._menu)

        self.chat = None
        self.chat_win = None
        self.term = None
        self.term_win = None
        self.team_result = None
        self._make_chat()
        self._make_terminal()

        self.menu = tk.Menu(root, tearoff=0)

        root.report_callback_exception = self._on_error
        root.update_idletasks()
        root.lift()
        root.after(300, lambda: root.attributes("-topmost", True))
        root.after(50, self._tick)
        root.after(80, self._poll)

        if voice.mic_permission() != "allow":
            voice.open_mic_settings()
            messagebox.showinfo(
                TITLE,
                "Halsey needs the microphone.\n\n"
                "Windows Settings is open. Turn on microphone access for "
                "desktop apps, then start Halsey again.")

        threading.Thread(target=self._boot, daemon=True).start()
        self._start_tablet_page()
        root.after(700, self._watch_window)
        root.after(4000, self._resume_research)
        root.after(20000, self._edit_ok)
        if ROLLED_BACK:
            root.after(6000, lambda: self._speak(
                "My last change did not start, so I am back on the old code."))
        if self.title:
            root.after(900, self._start_saved)
        elif self.title_settled:
            root.after(900, lambda: self._speak(self._intro_text()))
        else:
            root.after(900, self._ask_title)

    def _start_tablet_page(self):
        """Give the tablet app a page to connect to on this PC."""
        flag = os.environ.get("HALSEY_TABLET_PAGE", "1").strip().lower()
        if flag in ("0", "off", "false", "no"):
            return
        try:
            import cortana
            server, error = cortana.start_background()
        except Exception as exc:
            log_error("tablet page: " + str(exc))
            return
        if server is None:
            log_error("tablet page: " + error)
            return
        self.page_server = server
        port = server.server_address[1]
        for address in cortana.lan_ips():
            log_error("tablet page: http://%s:%d/" % (address, port))

    # -- look -----------------------------------------------------------
    def _disc(self, cx, cy, r, fill):
        self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                fill=fill, outline=_blend(fill, "#ffffff", 0.25),
                                width=2)

    def _ring(self, cx, cy, r, color, width=2):
        if r < 2:
            return
        self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                outline=color, width=width)

    def _bars(self, cx, cy, base, color, amp):
        for i in range(24):
            ang = i * math.tau / 24
            height = base + amp * (0.5 + 0.5 * math.sin(self.phase * 2.6 + i * 0.7))
            x1, y1 = cx + math.cos(ang) * height, cy + math.sin(ang) * height
            x2 = cx + math.cos(ang) * (height + 9)
            y2 = cy + math.sin(ang) * (height + 9)
            self.canvas.create_line(x1, y1, x2, y2, fill=color, width=3)

    def _mic_icon(self):
        """The microphone button at the top. Red slash means off."""
        c, cx, cy = self.canvas, CENTER, MIC_Y
        edge = "#ff5370" if self.listener.muted else "#35d0ff"
        c.create_oval(cx - MIC_R, cy - MIC_R, cx + MIC_R, cy + MIC_R,
                      fill="#0b1c26", outline=edge, width=2)
        c.create_oval(cx - 3, cy - 8, cx + 3, cy + 2, fill=edge, outline="")
        c.create_line(cx, cy + 2, cx, cy + 7, fill=edge, width=2)
        c.create_line(cx - 5, cy + 7, cx + 5, cy + 7, fill=edge, width=2)
        if self.listener.muted:
            c.create_line(cx - 9, cy - 9, cx + 9, cy + 9, fill="#ff5370",
                          width=3)

    def _on_mic(self, x, y):
        return ((x - CENTER) ** 2 + (y - MIC_Y) ** 2) <= MIC_R ** 2

    def _tick(self):
        self.phase += 0.09
        c, cx, cy = self.canvas, CENTER, CENTER
        c.delete("all")
        state = self.state
        bright, dim = PALETTE.get(state, PALETTE["idle"])
        pulse = math.sin(self.phase)

        if state == "idle":
            amp = 4 + min(30.0, self.level * 220.0)
            self._bars(cx, cy, 62, _blend(dim, bright, 0.55), amp)
            self._ring(cx, cy, 92 + 4 * pulse, _blend(dim, bright, 0.35), 1)
            self._ring(cx, cy, 82 + 3 * pulse, _blend(dim, bright, 0.55), 2)
            self._disc(cx, cy, 62 + 2 * pulse, _blend(dim, bright, 0.35))
            self._disc(cx, cy, 30, dim)
        elif state == "listening":
            for i in range(3):
                t = (self.phase * 0.45 + i / 3) % 1.0
                self._ring(cx, cy, 62 + t * 52, _blend(bright, dim, t), 2)
            self._bars(cx, cy, 64, bright, 12)
            self._disc(cx, cy, 54 + 3 * pulse, dim)
            self._disc(cx, cy, 22, bright)
        elif state == "speaking":
            for i in range(4):
                t = (self.phase * 0.6 + i / 4) % 1.0
                self._ring(cx, cy, 62 + t * 50, _blend(bright, dim, t), 3)
            self._bars(cx, cy, 60, bright, 18)
            self._disc(cx, cy, 56 + 4 * pulse, _blend(dim, bright, 0.55))
            self._disc(cx, cy, 24, bright)
        elif state == "thinking":
            self._disc(cx, cy, 56, dim)
            self._disc(cx, cy, 22, _blend(dim, bright, 0.6))
            start = int(self.phase * 80) % 360
            self.canvas.create_arc(cx - 72, cy - 72, cx + 72, cy + 72,
                                   start=start, extent=80, style="arc",
                                   outline=bright, width=4)
            self.canvas.create_arc(cx - 72, cy - 72, cx + 72, cy + 72,
                                   start=start + 180, extent=50, style="arc",
                                   outline=_blend(bright, dim, 0.5), width=4)
        else:  # error
            self._ring(cx, cy, 84, bright, 2)
            self._disc(cx, cy, 58 + 3 * pulse, dim)
            self._disc(cx, cy, 20, bright)

        self._mic_icon()
        self.root.after(50, self._tick)

    # -- mouse ----------------------------------------------------------
    def _press(self, event):
        self.press = (event.x_root, event.y_root,
                      self.root.winfo_x(), self.root.winfo_y())
        self.dragged = False

    def _move(self, event):
        if not self.press:
            return
        px, py, wx, wy = self.press
        dx, dy = event.x_root - px, event.y_root - py
        if abs(dx) + abs(dy) > 4:
            self.dragged = True
        self.root.geometry(f"+{wx + dx}+{wy + dy}")

    def _release(self, event):
        moved, self.dragged = self.dragged, False
        self.press = None
        if moved:
            return
        if self._on_mic(event.x, event.y):
            self.toggle_mic()
            return
        if self.state == "error":
            self.state = "idle"
            self.check_server()
            return
        if self.armed:
            # Second click while she is recording: the owner has finished.
            # A click while nothing is recording only keeps her listening.
            if self.listener.recording:
                self.listener.stop_phrase()
                self.state = "thinking"
            return
        self._arm()

    def _menu(self, event):
        """Build the menu now, so each name matches the current state."""
        m = self.menu
        m.delete(0, "end")
        m.add_command(label="Listen now", command=self._arm)
        m.add_command(label="Stop listening", command=self._disarm)
        m.add_command(label="Mute voice" if self.speaker.enabled
                      else "Unmute voice", command=self.toggle_mute)
        m.add_command(label="Mute microphone" if not self.listener.muted
                      else "Unmute microphone", command=self.toggle_mic)
        m.add_command(label="Microphone settings",
                      command=voice.open_mic_settings)
        m.add_command(label="Show chat" if self.chat_win.state() == "withdrawn"
                      else "Hide chat", command=self._toggle_chat)
        m.add_command(label="Show coding terminal"
                      if self.term_win is None
                      or self.term_win.state() == "withdrawn"
                      else "Hide coding terminal",
                      command=self._toggle_terminal)
        m.add_separator()
        m.add_command(label="Close", command=self.close)
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    # -- chat window ----------------------------------------------------
    def _make_chat(self):
        """The Halsey window: a plain window that shows the talk."""
        win = tk.Toplevel(self.root)
        win.title("Halsey")
        win.configure(bg=CHAT_BG)
        win.minsize(360, 200)
        win.protocol("WM_DELETE_WINDOW", self._hide_chat)
        box = tk.Text(win, width=80, height=18, bg=CHAT_BG, fg=CHAT_FG,
                      font=("Consolas", 10), wrap="word", bd=0,
                      insertbackground=CHAT_FG, padx=8, pady=6,
                      state="disabled")
        bar = tk.Scrollbar(win, command=box.yview)
        box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        for tag, color in (("you", "#35d0ff"), ("her", "#eaf6fc"),
                           ("sys", "#6f8a99"), ("err", "#ff8a7a")):
            box.tag_configure(tag, foreground=color)
        win.geometry("640x360+70+70")
        self.chat, self.chat_win = box, win
        # Bring back the turns from the card, so the window has context.
        for turn in getattr(self, "messages", [])[1:]:
            self._chat("You" if turn.get("role") == "user" else "Halsey",
                       turn.get("content", ""))

    def _chat(self, who, text):
        """Add one line to the chat window. who is You, Halsey or Note."""
        box = self.chat
        if box is None:
            return
        tag = {"You": "you", "Halsey": "her", "Error": "err"}.get(who, "sys")
        box.configure(state="normal")
        if box.index("end-1c") != "1.0":
            box.insert("end", "\n")
        box.insert("end", who + ": ", tag)
        box.insert("end", str(text), tag)
        if int(box.index("end-1c").split(".")[0]) > 400:
            box.delete("1.0", "101.0")
        box.configure(state="disabled")
        box.see("end")

    def _console(self, tag, text):
        """Put console output in the chat window, one line at a time."""
        who = "Error" if tag == "err" else "Note"
        for line in str(text).splitlines():
            line = line.strip()
            if line:
                self._chat(who, line[:300])

    def _hide_chat(self):
        if self.chat_win is not None:
            self.chat_win.withdraw()

    def _show_chat(self):
        if self.chat_win is not None:
            self.chat_win.deiconify()
            self.chat_win.lift()

    def _toggle_chat(self):
        if self.chat_win is None:
            return
        if self.chat_win.state() == "withdrawn":
            self._show_chat()
        else:
            self._hide_chat()

    # -- coding terminal ------------------------------------------------
    def _make_terminal(self):
        """A terminal window for the ESP32 sub agents and their context."""
        win = tk.Toplevel(self.root)
        win.title("Halsey - ESP32 coding terminal")
        win.configure(bg=CHAT_BG)
        win.minsize(420, 240)
        win.geometry("780x480+110+110")
        win.protocol("WM_DELETE_WINDOW", self._hide_terminal)
        box = tk.Text(win, width=100, height=28, bg="#071018", fg=CHAT_FG,
                      font=("Consolas", 10), wrap="word", bd=0,
                      insertbackground=CHAT_FG, padx=8, pady=6,
                      state="disabled")
        bar = tk.Scrollbar(win, command=box.yview)
        box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        for tag, color in (("task", "#ffffff"), ("plan", "#9fb6c4"),
                           ("scout", "#35d0ff"), ("context", "#8fd3e8"),
                           ("pins", "#b388ff"), ("coder", "#4fc3f7"),
                           ("checker", "#ffd166"), ("code", "#eaf6fc"),
                           ("sys", "#6f8a99"), ("err", "#ff8a7a")):
            box.tag_configure(tag, foreground=color)
        win.withdraw()
        self.term, self.term_win = box, win

    def _clear_terminal(self, task=""):
        """Empty the coding terminal and start a new log file."""
        box = self.term
        if box is None:
            return
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.configure(state="disabled")
        if task:
            try:
                with open(BASE / "coding_terminal.log", "w",
                          encoding="utf-8") as fh:
                    fh.write(time.strftime("%Y-%m-%d %H:%M") + "  "
                             + task + "\n")
            except OSError:
                pass

    def _term_add(self, agent, text):
        """Add one agent line group to the coding terminal and its log."""
        box = self.term
        if box is None:
            return
        tags = ("task", "plan", "scout", "context", "pins", "coder",
                "checker", "code", "sys", "err")
        tag = agent if agent in tags else "sys"
        labels = {"team": "TEAM", "task": "TEAM", "plan": "PLAN",
                  "scout": "SCOUT", "context": "CONTEXT", "pins": "PINS",
                  "coder": "CODER", "checker": "CHECKER", "code": "CODE"}
        label = labels.get(agent, str(agent).upper())
        lines = str(text).splitlines() or [""]
        box.configure(state="normal")
        for index, line in enumerate(lines):
            if box.index("end-1c") != "1.0":
                box.insert("end", "\n")
            if agent == "code":
                box.insert("end", line, "code")
            else:
                box.insert("end", ("[" + label + "] " if index == 0
                                   else "         ") + line, tag)
        box.configure(state="disabled")
        box.see("end")
        try:
            with open(BASE / "coding_terminal.log", "a",
                      encoding="utf-8") as fh:
                for line in lines:
                    fh.write(("[" + label + "] " if agent != "code" else "")
                             + line + "\n")
        except OSError:
            pass

    def _hide_terminal(self):
        if self.term_win is not None:
            self.term_win.withdraw()

    def _show_terminal(self):
        if self.term_win is not None:
            self.term_win.deiconify()
            self.term_win.lift()

    def _toggle_terminal(self):
        if self.term_win is None:
            return
        if self.term_win.state() == "withdrawn":
            self._show_terminal()
        else:
            self._hide_terminal()

    # -- actions --------------------------------------------------------
    def toggle_mute(self):
        self.speaker.enabled = not self.speaker.enabled
        if not self.speaker.enabled:
            self.speaker.stop()
            self.speaking = False

    def toggle_mic(self):
        """The top button: stop or start hearing the owner."""
        self.listener.muted = not self.listener.muted
        if self.listener.muted:
            self._disarm()
            self.level = 0.0
        else:
            self._arm()

    def _thinking_timeout(self):
        if not self.busy and self.state == "thinking":
            self.state = "idle"

    def _open_ears(self):
        """Listen for the next phrase. Safe to call at any time."""
        if self.listener.muted:
            self.armed = False
            if self.state in ("speaking", "listening"):
                self.state = "idle"
            return
        self.armed = True
        self.listener.min_level = 0.012
        if self.state != "listening":
            self._chat("Note", "Listening")
        if self.state in ("idle", "speaking", "error"):
            self.state = "listening"
        self._cancel_timer()

    def _cancel_timer(self):
        if self.listen_timer is not None:
            self.root.after_cancel(self.listen_timer)
            self.listen_timer = None

    def _arm(self):
        """The owner clicked the circle. Take the next phrase."""
        if self.busy or self.listener.muted:
            return
        if self.speaking:
            self.stop_speaking()
        self._open_ears()

    def _listen_timeout(self):
        # Listening no longer stops on a timer. The owner wanted Halsey to
        # keep listening after every reply. The mute button and the menu
        # are the way to stop it.
        self.listen_timer = None

    def _disarm(self):
        self.armed = False
        self._cancel_timer()
        if self.state == "listening":
            self.state = "idle"

    def stop_speaking(self):
        if self.speaking:
            self._chat("Note", "Stopped")
        self.speech_id += 1
        self.stopped_ask = self.ask_id
        self.speaker.stop()
        self.speaking = False
        self.listener.min_level = 0.012
        self.state = "idle"

    def check_server(self):
        threading.Thread(target=self._check_server, daemon=True).start()

    def _check_server(self):
        try:
            names = list_models()
        except ChatError:
            self.q.put(("error",))
            return
        if model_name() in names or names:
            self.q.put(("ready",))
        else:
            self.q.put(("error",))

    def _self_update(self):
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._run_update, daemon=True).start()

    def _run_update(self):
        try:
            found = find_update()
        except UpdateError as exc:
            self._say_update(str(exc))
            return
        if not found:
            self._say_update("I am up to date. No new version is on the card.")
            return
        version, folder = found
        try:
            apply_update(version, folder)
        except UpdateError as exc:
            log_error(str(exc))
            self._say_update(str(exc))
            return
        self.q.put(("say", f"Version {version} is in. I will restart now."))
        self.q.put(("restart",))

    def _say_update(self, text):
        self.q.put(("say", text))
        self.q.put(("action_done",))

    def _restart(self):
        bat = BASE / "Start Halsey.bat"
        if bat.is_file():
            cmd = ["cmd", "/c", "start", "", str(bat)]
            flags = 0
        else:
            # No launcher (for example a copy in the project folder): start
            # this same script again.
            cmd = [sys.executable, str(BASE / "halsey_chat.py")]
            flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        try:
            subprocess.Popen(cmd, cwd=str(BASE), close_fds=True,
                             creationflags=flags)
        except OSError as exc:
            log_error("restart failed: " + str(exc))
            self.q.put(("say", "I cannot restart, so I will stay open."))
            return
        self.close()

    def _reset_self(self):
        """Clear the talk and the picked model, then start fresh."""
        self.stop_speaking()
        self.messages = [{"role": "system", "content": system_prompt(self.title)}]
        CHOSEN_MODEL["name"] = ""
        self.spoken = []
        self.pending = None
        self.confirming = False
        self.armed = False
        self._save_memory()
        self._chat("Note", "Reset: talk cleared, restarting")
        self.q.put(("say", "Resetting now. I will be back in a moment."))
        self.q.put(("restart",))

    def _add_note(self, text):
        line = ("- " + time.strftime("%Y-%m-%d %H:%M") + "  "
                + str(text).strip() + "\n")
        try:
            with open(NOTES, "a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError as exc:
            self._speak("I cannot write the note: " + str(exc))
            return
        self._speak("Noted.")

    def _speak_notes(self):
        try:
            lines = [ln.strip() for ln in
                     NOTES.read_text(encoding="utf-8").splitlines()
                     if ln.strip().startswith("-")]
        except OSError:
            lines = []
        if not lines:
            self._speak("I have no notes yet.")
            return
        latest = re.sub(r"^-\s*\d{4}-\d{2}-\d{2} \d{2}:\d{2}\s+", "", lines[-1])
        self._speak("My latest note says: " + latest,
                    detail="\n".join(lines[-5:]))

    def _save_code(self, text):
        """Write the first code block to the projects folder. Returns the name."""
        match = re.search(r"```([\w+#-]*)[^\n]*\n(.*?)```", text, re.S)
        if not match:
            return None
        lang = (match.group(1) or "").strip().lower()
        body = match.group(2)
        name = None
        for line in body.splitlines()[:3]:
            found = re.search(r"file\s*[:=]\s*([\w.\-]+)", line, re.I)
            if found:
                name = found.group(1)
                break
        if not name:
            ext = {"python": "py", "py": "py", "c": "c", "cpp": "cpp",
                   "c++": "cpp", "arduino": "ino", "ino": "ino", "h": "h",
                   "json": "json", "txt": "txt"}.get(lang, "txt")
            name = "code." + ext
        name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(name).name)[:60] or "code.txt"
        folder = Path(__file__).resolve().parent / "projects"
        try:
            folder.mkdir(exist_ok=True)
            (folder / name).write_text(body.rstrip() + "\n", encoding="utf-8")
        except OSError as exc:
            print("Halsey: cannot save the code: " + str(exc), file=sys.stderr)
            return None
        return name

    def _log_heard(self, text):
        try:
            path = HEARD
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("%H:%M:%S") + "  " + text + "\n")
        except OSError:
            pass

    def _on_phrase(self, text):
        if self.end_at:
            log_error("transcribe %.1fs" % (time.time() - self.end_at))
        self._log_heard(text)
        self.q.put(("phrase", text))

    def _on_drop_audio(self, reason, level):
        self.q.put(("drop", (reason, level)))

    def _state_text(self):
        return ("armed=%d speaking=%d busy=%d gate=%.3f"
                % (int(self.armed), int(self.speaking), int(self.busy),
                   self.listener.min_level))

    def _log_drop(self, reason, text=""):
        line = "  [dropped] " + self._state_text() + " reason=" + reason
        if text:
            line = line + " | " + str(text)[:90]
        self._log_heard(line)

    def _is_echo(self, text):
        """True when the words are Halsey's own voice, not the owner."""
        words = set(re.findall(r"[a-z0-9']+", text.lower()))
        if not words:
            return True
        if len(words) < 3:
            # Short answers such as "sir" or "yes" are never her own line.
            return False
        now = time.time()
        for when, said in self.spoken:
            if now - when > 12:
                continue
            mine = set(re.findall(r"[a-z0-9']+", said.lower()))
            if mine and len(words & mine) / len(words) >= 0.8:
                return True
        return False

    def _on_error(self, kind, value, tb):
        log_error("".join(traceback.format_exception(kind, value, tb)))

    def _on_level(self, level):
        self.level = level

    def _watch_window(self):
        title = pc_actions.foreground_title()
        if title and title != TITLE:
            self.last_window = title
        self.root.after(700, self._watch_window)

    def _on_end(self):
        # The microphone is done. Show the thinking circle while Whisper
        # turns the audio into words.
        self.end_at = time.time()
        self.q.put(("thinking",))

    def _warm_models(self):
        """Load the quick answer model and read the system prompt once."""
        warm_model(chat_model(), system=system_prompt(self.title))

    def _screen_loop(self):
        """Keep a fresh view of the screen while Halsey is idle.

        Windows OCR reads the words on the screen and the window in front
        in about a second. The newest note goes with every question, so
        Halsey can always answer about what is on the screen.
        """
        time.sleep(2.0)
        while self._alive:
            if self.busy or self.speaking:
                time.sleep(0.5)
                continue
            started = time.time()
            try:
                note = pc_actions.screen_text()
                self.screen_note = " ".join(note.split())[:420]
                self.screen_at = time.time()
                self._screen_error = ""
            except Exception as exc:
                text = " ".join(str(exc).split())
                if text != self._screen_error:
                    self._screen_error = text
                    log_error("screen: " + text)
            wait = SCREEN_EVERY - (time.time() - started)
            while wait > 0 and self._alive:
                time.sleep(min(0.5, wait))
                wait -= 0.5

    def _screen_context(self):
        """The last screen note and its age, or empty when it is too old."""
        note = self.screen_note
        age = time.time() - self.screen_at if self.screen_at else 0.0
        if not note or age > SCREEN_FRESH:
            return "", 0
        return note, int(max(0.0, age))

    def _say_models(self):
        """Name the models on the card and the job of each one."""
        names = installed_models()
        chat_names = _chat_models(names)
        if chat_names:
            self._chat("Note", "Models on the card: " + ", ".join(chat_names))
        if CHOSEN_MODEL["name"]:
            self._speak("I use " + CHOSEN_MODEL["name"]
                        + " now. Say auto model to go back.")
            return

        def have(name):
            return any(same_model(n, name) for n in names)

        roles = []
        if have(chat_model()):
            roles.append("the small one for quick answers")
        if have(code_model()):
            roles.append("the coder for code")
        if have(deep_model()):
            roles.append("the big one for hard questions")
        if have(embed_model()):
            roles.append("the finder for my notes")
        if pc_actions.vision_model(base_url(), names):
            roles.append("the eye for my screen")
        if not roles:
            self._speak("My models are not on the card.")
            return
        if len(roles) == 1:
            body = roles[0]
        else:
            body = ", ".join(roles[:-1]) + " and " + roles[-1]
        self._speak("I use " + body
                    + ". Say use and a model name to pick another.")

    def _boot(self):
        """Warm the quick model, start the screen reader and open the ears.

        The ears use base.en, which loads in a few seconds, so the card can
        also load the chat model at once. The first reply is then fast.
        The screen reader keeps a fresh view of the screen ready.
        """
        threading.Thread(target=self._warm_models, daemon=True).start()
        threading.Thread(target=self._screen_loop, daemon=True).start()
        self._start_ears()

    def _start_ears(self):
        self._ears_began = time.time()
        try:
            self.listener.start()
        except voice.VoiceError as exc:
            text = " ".join(str(exc).split())
            log_error("ears failed: " + text)
            print("Halsey: " + str(exc), file=sys.stderr)
            self.q.put(("ear_error", text))

    # -- memory ---------------------------------------------------------
    def _load_memory(self):
        """Bring back the title and the last turns from the card."""
        try:
            data = json.loads(MEMORY.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        try:
            then = time.mktime(time.strptime(str(data.get("saved")),
                                             "%Y-%m-%d %H:%M"))
            self.away = time.time() - then >= GAP_SECONDS
        except (ValueError, OverflowError):
            self.away = False
        if "title" in data:
            self.title_settled = True
        title = data.get("title")
        if title:
            self.title = str(title)
            self.messages[0]["content"] = system_prompt(self.title)
        turns = data.get("messages")
        for turn in (turns if isinstance(turns, list) else [])[-4:]:
            if not isinstance(turn, dict) or not isinstance(turn.get("content"), str):
                continue
            role = turn.get("role")
            if role not in ("user", "assistant"):
                continue
            if role == "assistant" and IDENTITY.search(turn["content"]):
                continue
            self.messages.append({"role": role, "content": turn["content"]})

    def _save_memory(self):
        turns = [m for m in self.messages[1:]
                 if m.get("role") in ("user", "assistant")][-4:]
        data = {"title": self.title, "messages": turns,
                "saved": time.strftime("%Y-%m-%d %H:%M")}
        try:
            MEMORY.write_text(json.dumps(data, indent=1), encoding="utf-8")
        except OSError as exc:
            log_error("memory not saved: " + str(exc))

    def _start_saved(self):
        """A title is on the card. Greet the owner, no question."""
        self._speak(self._intro_text())

    # -- speech ---------------------------------------------------------
    def _ask_title(self):
        if self.title_settled:
            return
        self.awaiting_title = True
        self.title_tries = 0
        self.state = "listening"
        self._speak(TITLE_QUESTION)
        self._arm_title_timer()

    def _arm_title_timer(self):
        if self.title_timer is not None:
            self.root.after_cancel(self.title_timer)
        self.title_timer = self.root.after(20000, self._title_timeout)

    def _title_timeout(self):
        self.title_timer = None
        if self.awaiting_title:
            self._set_title(None)

    def _intro_text(self):
        return ("Systems online, and you took your time." if self.away
                else INTRO)

    def _set_title(self, title):
        self.title_settled = True
        self.awaiting_title = False
        if self.title_timer is not None:
            self.root.after_cancel(self.title_timer)
            self.title_timer = None
        self.title = title
        self.messages[0]["content"] = system_prompt(title)
        self._save_memory()
        self._speak(self._intro_text())

    def _speak(self, text, detail=None, chat=True):
        original = str(text or "")
        spoken = speech_text(original)
        if not spoken and detail:
            spoken = "I put the details in the chat window."
        if not spoken:
            spoken = "Done."
        self.speech_id += 1
        sid = self.speech_id
        self.speaking = True
        self.last_spoken = spoken
        self.spoken.append((time.time(), spoken))
        self.spoken = self.spoken[-4:]
        if chat:
            self._chat("Halsey", detail if detail is not None else original)
        self.state = "speaking"
        log_error("speak %d chars: %s" % (len(spoken), spoken[:70]))
        if not (self.speaker.enabled and self.speaker.say(spoken)):
            self.speaking = False
            self.state = "idle"
            return
        # Keep the ears open at a high gate, so a loud "stop" cuts her off
        # and her own voice stays under the gate.
        self.listener.min_level = BARGE_LEVEL
        threading.Thread(target=self._wait_speech, args=(sid,),
                         daemon=True).start()

    def _wait_speech(self, sid):
        self.speaker.wait()
        self.q.put(("speech_done", sid))

    def _is_stop(self, text):
        """True when the words are all stop words, not her own voice."""
        words = set(re.findall(r"[a-z0-9']+", text.lower()))
        if not words or not words <= BARGE_WORDS:
            return False
        said = set(re.findall(r"[a-z0-9']+", self.last_spoken.lower()))
        return len(words & said) < 0.6 * len(words)

    # -- questions ------------------------------------------------------
    def _ask(self, text, aid=0):
        self.messages.append({"role": "user", "content": text})
        # Keep the prompt small. The 7B model answers faster with less text.
        if len(self.messages) > 5:
            self.messages = [self.messages[0]] + self.messages[-4:]
        model, cap, keep = pick_model(text)
        msgs = list(self.messages)
        wants_screen = any(phrase in text.lower() for phrase in SCREEN_PHRASES)
        screen_note, screen_age = self._screen_context()
        if not screen_note and wants_screen:
            # The watcher has not read the screen yet. Read it now.
            try:
                screen_note = " ".join(pc_actions.screen_text().split())[:420]
                self.screen_note = screen_note
                self.screen_at = time.time()
                screen_age = 0
            except Exception:
                screen_note, screen_age = "", 0
        if not screen_note and wants_screen:
            self.messages.pop()
            self.q.put(("say", "I cannot see the screen right now. "
                               "Check that the display is on and not locked."))
            self.q.put(("action_done",))
            return
        if screen_note:
            msgs.insert(1, {"role": "system", "content":
                            "The owner's screen %d seconds ago: %s"
                            % (screen_age, screen_note)})
        web_context, web_source = web_lookup(text)
        if web_context:
            msgs.insert(1, {"role": "system", "content": web_context})
        if RECALL_ASK.search(text):
            found = recall_notes(text)
            if found:
                msgs.insert(1, {"role": "system", "content":
                                "Your own notes from the card. Use them.\n"
                                + "\n".join("- " + line for line in found)})
        parts = []
        early = False
        sent = 0
        log_error("ask start %s" % model)
        try:
            for piece in chat_stream(msgs, model=model, num_predict=cap,
                                     keep_alive=keep):
                if not parts:
                    log_error("first token")
                parts.append(piece)
                if early:
                    continue
                sofar = "".join(parts)
                if "```" in sofar:
                    continue
                ends = [i for i in (sofar.find(". "), sofar.find("! "),
                                    sofar.find("? ")) if i >= 0]
                cut = min(ends) if ends else -1
                if cut >= 10:
                    line = speech_text(sofar[:cut + 1].strip())
                    if line:
                        early = True
                        sent = cut + 1
                        self.q.put(("say_part", (aid, line)))
        except ChatError as exc:
            log_error("ask failed: " + str(exc))
            print("Halsey: " + str(exc), file=sys.stderr)
            self.messages.pop()
            self.q.put(("error",))
            self.q.put(("done_empty",))
            return
        except Exception:
            log_error("ask crashed: " + traceback.format_exc())
            print("Halsey: " + traceback.format_exc(), file=sys.stderr)
            self.messages.pop()
            self.q.put(("error",))
            self.q.put(("done_empty",))
            return
        full = "".join(parts).strip()
        answer = pc_actions.cite_source(full, web_source)
        log_error("answer: %d chars" % len(answer))
        self.messages.append({"role": "assistant", "content": answer})
        # The tail starts after the early sentence, in the same raw text,
        # so no word is said twice.
        tail = full[sent:].strip() if early else ""
        if tail and answer != full:
            tail = pc_actions.cite_source(tail, web_source)
        self.q.put(("done", (answer, tail, early, aid)))

    # -- events ---------------------------------------------------------
    def _poll(self):
        self.ticks += 1
        # If a line ended without a speech_done message, open the ears
        # again. A stuck gate would leave her deaf.
        if self.speaking and not self.speaker.busy():
            # The speech_done message may be late or lost. Open the
            # ears here too, or she stays deaf after her own reply.
            self.speaking = False
            self._open_ears()
        ready = bool(getattr(self.listener, "is_ready", False))
        if ready and not self._ears_ready:
            self._ears_ready = True
            self._last_ear_error = ""
            log_error("ears ready in %.1fs"
                      % (time.time() - self._ears_began))
            if not (self.busy or self.speaking or self.listener.muted):
                self._open_ears()
        elif not ready:
            self._ears_ready = False
        if self.ticks % 60 == 0 and not self.listener.alive():
            log_error("ears stopped; starting again")
            threading.Thread(target=self._start_ears, daemon=True).start()
        if (self.ticks % 60 == 0 and self.requests >= self.next_idea
                and not (self.busy or self.speaking or self.armed)):
            self.next_idea = self.requests + 30
            self._suggest(proactive=True)
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "phrase":
                    self._take_phrase(item[1])
                elif kind == "thinking":
                    if not self.busy:
                        self.state = "thinking"
                        self._chat("Note", "Thinking")
                        self.root.after(6000, self._thinking_timeout)
                elif kind == "speech_done":
                    if item[1] == self.speech_id and self.state == "speaking":
                        self.speaking = False
                        self._open_ears()
                elif kind == "ready":
                    if self.state == "error":
                        self.state = "idle"
                    self._chat("Note", "Model server is up")
                elif kind == "error":
                    self.state = "error"
                    self._chat("Note", "The model server is not running")
                elif kind == "ear_error":
                    self.state = "error"
                    if item[1] != self._last_ear_error:
                        self._last_ear_error = item[1]
                        self._chat("Note", "Hearing is not working: "
                                   + item[1][:200])
                elif kind == "say":
                    detail = item[2] if len(item) > 2 else item[1]
                    self._speak(item[1], detail=detail)
                elif kind == "console":
                    self._console(item[1], item[2])
                elif kind == "terminal":
                    self._term_add(item[1], item[2])
                elif kind == "team_done":
                    self.busy = False
                    result = item[1]
                    self.team_result = result
                    answer = result.get("answer") or ""
                    saved = self._save_code(answer) if answer else None
                    self.messages.append({"role": "user",
                                          "content": result.get("task", "")})
                    if answer:
                        self.messages.append({"role": "assistant",
                                              "content": answer})
                    if len(self.messages) > 5:
                        self.messages = [self.messages[0]] + self.messages[-4:]
                    self._save_memory()
                    if answer:
                        self._chat("Halsey", answer)
                    errors = [c for c in (result.get("checks") or [])
                              if c.lower().startswith("error")]
                    spoken = "The ESP32 code is in"
                    if saved:
                        spoken += ", saved as " + saved
                    spoken += "."
                    if errors:
                        spoken += (" The checker found %d problem%s."
                                   % (len(errors), "" if len(errors) == 1
                                      else "s"))
                    if self.speaker.enabled:
                        self._speak(spoken, chat=False)
                    else:
                        self.state = "idle"
                        self._open_ears()
                elif kind == "drop":
                    self._log_heard("  [dropped audio] " + self._state_text()
                                    + " reason=" + item[1][0])
                elif kind == "restart":
                    self.root.after(5000, self._restart)
                elif kind == "action_done":
                    self.busy = False
                elif kind == "done_empty":
                    self.busy = False
                    self._open_ears()
                elif kind == "say_part":
                    aid, line = item[1]
                    if aid != self.stopped_ask and self.speaker.enabled:
                        self._speak(line, chat=False)
                elif kind == "done":
                    self.busy = False
                    answer, tail, early, aid = item[1]
                    saved = self._save_code(answer) if answer else None
                    self._save_memory()
                    spoken = tail if early else answer
                    if saved:
                        base = speech_text(spoken, 100).rstrip(".!? ")
                        spoken = ((base + f", saved as {saved}.") if base
                                  else f"Saved as {saved}.")
                    if aid == self.stopped_ask:
                        # The owner cut her off. Do not play the rest.
                        if answer:
                            self._chat("Halsey", answer)
                        if not self.speaking:
                            self.state = "idle"
                            self._open_ears()
                    elif spoken and self.speaker.enabled:
                        self._speak(speech_text(spoken), detail=answer or None)
                    else:
                        if answer and not self.speaking:
                            self._chat("Halsey", answer)
                        if not self.speaking:
                            self.state = "idle"
                            self._open_ears()
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _take_phrase(self, text):
        text = str(text or "").strip()
        if not text:
            self._log_drop("empty")
            return
        if self.speaking and self._is_stop(text):
            self._chat("You", text)
            self._log_heard("  [stop] " + text[:90])
            self.stop_speaking()
            self._open_ears()
            return
        if self.busy:
            self._log_drop("busy", text)
            return
        if not (self.awaiting_title or self.armed or self.confirming
                or self.speaking):
            self._log_drop("no turn: not armed", text)
            return
        if self._is_echo(text):
            self._log_drop("echo of her own voice", text)
            return
        if self.speaking:
            self._log_drop("not a stop word", text)
            return
        self._chat("You", text)
        self._log_heard(
            "  [accepted] armed=%d gate=%.3f | %s"
            % (int(self.armed), self.listener.min_level, text[:90]))
        self.requests += 1
        if self.confirming:
            self.confirming = False
            action, self.pending = self.pending, None
            if text.lower().strip(".!?") in YES_WORDS and action:
                self._do_action(action)
            else:
                self._speak("Cancelled.")
            return
        self.armed = False
        if self.listen_timer is not None:
            self.root.after_cancel(self.listen_timer)
            self.listen_timer = None
        if self.awaiting_title:
            self.listener.min_level = 0.012
            title = title_from(text)
            if title:
                self._set_title(title)
            else:
                # Ask once only. Do not keep asking the setup question.
                self._set_title(None)
            return
        if PRESENT_ASK.search(text):
            self._speak(PRESENT)
            return
        if SHOW_TERMINAL.match(text):
            self._show_terminal()
            self._speak("The coding terminal is open.")
            return
        if HIDE_TERMINAL.match(text):
            self._hide_terminal()
            self._speak("Coding terminal hidden.")
            return
        if re.search(r"\b(?:update yourself|self[- ]?update|"
                     r"check for updates?|any updates?|"
                     r"update from (?:the )?card|"
                     r"update (?:your|my) code(?!\s+to\b))\b", text, re.I):
            self._self_update()
            return
        if re.search(r"\b(?:reset yourself|self[- ]?reset|do a reset|"
                     r"reset halsey|reboot yourself|restart yourself|"
                     r"reset and restart|full reset)\b", text, re.I):
            self._reset_self()
            return
        if MODEL_ASK.search(text) and not re.search(r"\bollama\b", text, re.I):
            self._say_models()
            return
        kind, topic = research_kind(text)
        if kind == "start":
            self._start_research(topic)
            return
        if kind == "summary":
            if self._research_summary():
                return
            if "research" in text.lower():
                self._speak("I have no research yet, so say start research.")
                return
        if kind == "stop":
            self._stop_research()
            return
        if kind == "status":
            self._research_status()
            return
        found = re.match(
            r"^(?:halsey[,\s]+)?(?:from now on|remember this rule[:\s]+|"
            r"add (?:a )?rule[:\s]+|new rule[:\s]+|change yourself to)\s*(.+)$",
            text, re.I | re.S)
        if found:
            self._add_rule(found.group(1))
            return
        found = re.match(
            r"^(?:halsey[,\s]+)?(?:add (?:a )?feature(?: to yourself)?[:\s]+|"
            r"change your code to\s+|update your code to\s+|"
            r"edit yourself to\s+)(.+)$", text, re.I | re.S)
        if found:
            self._self_code(found.group(1).strip(" .!?"))
            return
        if re.search(r"\b(?:suggest|propose|any ideas?|ideas? for (?:you|a new)|"
                     r"new feature|what should you add|how can you improve)\b",
                     text, re.I):
            self._suggest()
            return
        match = re.search(r"\b(?:open|ask|use)\s+freebuff\b(?:\s+to\s+)?(.*)$",
                          text, re.I)
        if match:
            self._freebuff(match.group(1).strip(" .!?"))
            return
        reply = use_model_order(text)
        if reply is not None:
            self._speak(reply)
            return
        kind = news_kind(text)
        if kind:
            self._read_news(kind)
            return
        found = re.match(
            r"^(?:halsey[,\s]+)?(?:please\s+)?(?:take|make|add|write)\s+"
            r"(?:a\s+)?notes?(?:\s+(?:about|on))?[:\s]+(.+)$",
            text, re.I | re.S)
        if found:
            self._add_note(found.group(1))
            return
        if re.search(r"\bread\b.*\bnotes?\b", text, re.I):
            self._speak_notes()
            return
        if any(phrase in text.lower() for phrase in SCREEN_PHRASES):
            self.busy = True
            self.state = "thinking"
            self.ask_id += 1
            threading.Thread(target=self._ask, args=(text, self.ask_id),
                             daemon=True).start()
            return
        kind, value = security_kind(text)
        if kind:
            self._security(kind, value)
            return
        action = self._control_intent(text)
        if action:
            if action[0] == "no_window":
                self._speak("I do not see a window named " + action[1] + ".")
                return
            # No permission question: do the order at once.
            self._do_action(action)
            return
        task = esp32_team.wants(text)
        if task:
            self._start_team(task)
            return
        self.busy = True
        self.state = "thinking"
        self.ask_id += 1
        threading.Thread(target=self._ask, args=(text, self.ask_id),
                         daemon=True).start()

    # -- screen and control ---------------------------------------------
    def _control_intent(self, text):
        """Read a direct PC command. Returns (kind, value) or None."""
        text = _tidy_command(text)
        if not text:
            return None
        if re.search(r"\bupdate\b.*\b(?:signal ?intel ?go|sigint|the app|"
                     r"my app)\b", text, re.I):
            return ("app_update", None)
        found = re.match(
            SAY_PREFIX + r"(?:close|quit|exit|shut\s+down)\s+(?:the\s+)?(.+)$",
            text, re.I | re.S)
        if found:
            name = re.sub(r"\s+(?:app|application|program|window)$", "",
                          found.group(1).strip(" .!?\"'"), flags=re.I)
            if name:
                return ("close", name)
        found = re.match(
            SAY_PREFIX + r"(?:minimi[sz]e|minimize|minimise)\s+(?:the\s+)?(.+)$",
            text, re.I | re.S)
        if found:
            name = re.sub(r"\s+(?:app|application|program|window)$", "",
                          found.group(1).strip(" .!?\"'"), flags=re.I)
            if name:
                return ("minimise", name)
        found = re.match(
            SAY_PREFIX + r"(?:switch(?:\s+back)?\s+to|go\s+back\s+to|"
            r"focus(?:\s+on)?|activate)\s+(?:the\s+)?(.+)$",
            text, re.I | re.S)
        if found:
            name = re.sub(r"\s+(?:app|application|program|window)$", "",
                          found.group(1).strip(" .!?\"'"), flags=re.I)
            if name:
                return ("switch", name)
        found = re.match(
            SAY_PREFIX + r"bring\s+(?:the\s+)?(.+?)\s+(?:to\s+the\s+front|"
            r"to\s+front|forward|to\s+the\s+top)[.!?]?$",
            text, re.I | re.S)
        if found:
            name = re.sub(r"\s+(?:app|application|program|window)$", "",
                          found.group(1).strip(" .!?\"'"), flags=re.I)
            if name:
                return ("switch", name)
        found = re.match(r"^(?:halsey[,\s]+)?(?:please\s+)?scroll\s+"
                         r"(up|down)(?:\s+(?:by\s+)?(\d+)"
                         r"(?:\s+(?:lines?|clicks?|steps?))?)?", text, re.I)
        if found:
            steps = max(1, min(20, int(found.group(2) or 3)))
            return ("scroll", -steps if found.group(1).lower() == "up"
                    else steps)
        found = re.match(r"^(?:halsey[,\s]+)?(?:please\s+)?click\s+(?:at\s+)?"
                         r"(\d+)[,\s]+(\d+)", text, re.I)
        if found:
            return ("click", (int(found.group(1)), int(found.group(2))))
        found = re.match(
            r"^(?:halsey[,\s]+)?(?:please\s+)?(double[- ]?click|right[- ]?click|"
            r"single[- ]?click|click|tap)\s+(?:on\s+)?(?:the\s+)?(.+)$",
            text, re.I | re.S)
        if found:
            how = found.group(1).lower()
            rest = found.group(2).strip(" .!?")
            # "the button that says Save" means the Save button.
            said = re.search(r"\b(?:that\s+)?says?\s+(.+)$", rest, re.I)
            if said:
                rest = said.group(1).strip(" .!?\"'")
            window = None
            split = re.match(r"(.+?)\s+(?:in|inside|on)\s+(.+)$", rest, re.I)
            if split:
                window = pc_actions.window_name(split.group(2))
                rest = split.group(1)
            name = re.sub(r"\s+(?:button|link|icon|tab|menu|field|box|item|"
                          r"option)s?$", "", rest.strip(" .!?"), flags=re.I)
            if name:
                clicks = 2 if how.startswith("double") else 1
                button = "right" if how.startswith("right") else "left"
                return ("click_control", (name, window, button, clicks))
        found = re.match(SAY_PREFIX + r"type\s+(.+?)\s+(?:in|into)\s+(.+)$",
                         text, re.I | re.S)
        if found:
            window = pc_actions.window_name(found.group(2))
            if window:
                return ("type_in", (found.group(1).strip(), window))
            return ("no_window", found.group(2).strip(" .!?"))
        found = re.match(SAY_PREFIX + r"(?:press|hit)\s+(.+?)\s+(?:in|into)\s+(.+)$",
                         text, re.I)
        if found:
            window = pc_actions.window_name(found.group(2))
            if window:
                key = found.group(1).strip().lower().replace(" plus ", "+")
                return ("press_in", (key, window))
            return ("no_window", found.group(2).strip(" .!?"))
        found = re.match(
            r"^(?:halsey[,\s]+)?(?:please\s+)?type\s+(?:this\s*:?\s*)?(.+)$",
            text, re.I | re.S)
        if found:
            return ("type", found.group(1).strip())
        found = re.match(
            r"^(?:halsey[,\s]+)?(?:please\s+)?(?:press|hit)\s+(.+)$",
            text, re.I | re.S)
        if found:
            key = found.group(1).strip().lower().replace(" plus ", "+")
            if key.replace(" ", "+") in pc_actions.KEYS:
                return ("press", key.replace(" ", "+"))
            # Not a key on the list: he means a button on the screen.
            name = re.sub(r"^the\s+", "", found.group(1).strip(" .!?"),
                          flags=re.I)
            name = re.sub(r"\s+(?:button|link|icon|tab|menu|item|option)s?$",
                          "", name, flags=re.I)
            if name:
                return ("click_control", (name, None, "left", 1))
            return ("press", key)
        found = re.match(
            SAY_PREFIX + r"(?:search(?:\s+the\s+web)?(?:\s+for)?|"
            r"look up|google)\s+(.+)$", text, re.I | re.S)
        if found:
            query = found.group(1).strip().rstrip(".!?")
            if query:
                return ("search", query)
        # "Open the internet", "pull up the web", "open my browser".
        found = re.match(
            r"^(?:open|open\s+up|launch|start|go\s+to|pull\s+up|bring\s+up|"
            r"get\s+on|show\s+me|show)\s+(?:the\s+|my\s+)?(?:internet|web|"
            r"online|world\s+wide\s+web|(?:web\s+|default\s+|google\s+)?"
            r"browser)[.!?]?$", text, re.I)
        if found:
            if pc_actions.has_app("chrome"):
                return ("open", "chrome")
            return ("site", "google.com")
        # "Open Google Chrome and go to YouTube".
        found = re.match(
            r"^(?:open|open\s+up|launch|start)\s+(.+?)\s+and\s+(?:then\s+)?"
            r"(?:go\s+to|open|open\s+up|navigate\s+to|pull\s+up|visit)\s+"
            r"(.+?)[.!?]?$", text, re.I | re.S)
        if found and _is_app_name(found.group(1)):
            site = _site_name(found.group(2))
            if site:
                return ("site", site)
        # "Open YouTube through Google", "open google via Chrome".
        found = re.match(
            r"^(?:open|open\s+up|launch|start|go\s+to|pull\s+up|bring\s+up|"
            r"navigate\s+to|show\s+me|show)\s+(.+?)\s+(?:through|via)\s+"
            r"(?:google(?:\s+chrome)?|chrome|the\s+internet|the\s+web|"
            r"the\s+browser|my\s+browser)[.!?]?$", text, re.I | re.S)
        if found:
            site = _site_name(found.group(1))
            if site:
                return ("site", site)
        # Open something in an app: "open Downloads in File Explorer",
        # "open Chrome with youtube.com", "open notes.txt with Notepad".
        found = re.match(
            SAY_PREFIX + r"(?:open|open\s+up|launch|start|pull\s+up|"
            r"bring\s+up|go\s+to)\s+(.+?)\s+"
            r"(in|with|using|at)\s+(.+?)[.!?]?$", text, re.I | re.S)
        if found:
            app, target = _split_app_target(found.group(1), found.group(3),
                                            found.group(2).lower())
            if app and target:
                if app.lower() in BROWSER_WORDS:
                    clean = target.strip(" .!?\"'")
                    if re.match(r"^[A-Za-z0-9-]+$", clean):
                        return ("site", clean.lower() + ".com")
                    return ("open_item", clean)
                return ("open_with", (app, target))
        # Open a folder, file or path with its normal program.
        found = re.match(
            SAY_PREFIX + r"(?:open|open up|launch)\s+(.+)$", text, re.I | re.S)
        if found and pc_actions.target_hint(found.group(1)):
            return ("open_item", found.group(1).strip(" .!?\"'"))
        # One bare word: a PC app if we have it, else a .com site.
        found = re.match(
            SAY_PREFIX + r"(?:open|open\s+up|launch|start|go\s+to|pull\s+up|"
            r"bring\s+up|navigate\s+to|take\s+me\s+to|bring\s+me\s+to|"
            r"show\s+me|show|visit|load|get\s+to|go\s+on)\s+(?:the\s+)?"
            r"(?:website\s+|site\s+|page\s+)?([A-Za-z0-9-]+)[.!?]?$",
            text, re.I)
        if found:
            name = found.group(1).lower()
            if pc_actions.has_app(name):
                return ("open", name)
            return ("site", name + ".com")
        found = re.match(
            SAY_PREFIX + r"(?:open|open\s+up|launch|start|go\s+to|pull\s+up|"
            r"bring\s+up|navigate\s+to|take\s+me\s+to|visit|load|get\s+to|"
            r"show\s+me|show)\s+(?:the\s+)?(?:website\s+|site\s+|page\s+)?"
            r"((?:https?://)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:/\S*)?)"
            r"[.!?]?$", text, re.I)
        if found:
            return ("site", found.group(1).lower())
        found = re.match(SAY_PREFIX + r"(?:open|open up|launch)\s+(.+)$",
                         text, re.I)
        if found:
            return ("open", found.group(1).strip().lower().rstrip(".!?"))
        return None

    @staticmethod
    def _describe_action(action):
        kind, value = action
        if kind == "type_in":
            shown = value[0] if len(value[0]) <= 40 else value[0][:40] + "..."
            return f'type "{shown}" in {value[1]}'
        if kind == "press_in":
            return f"press {value[0]} in {value[1]}"
        if kind == "app_update":
            return "update Signal IntelGo"
        if kind == "click_control":
            how = ("right-click" if value[2] == "right"
                   else "double-click" if value[3] == 2 else "click")
            where = f" in {value[1]}" if value[1] else ""
            return f'{how} "{value[0]}"{where}'
        if kind == "scroll":
            return ("scroll down " if value > 0 else "scroll up ") + str(abs(value))
        if kind == "type":
            shown = value if len(value) <= 40 else value[:40] + "..."
            return f'type "{shown}"'
        if kind == "press":
            return f"press {value}"
        if kind == "switch":
            return f"switch to {value}"
        if kind == "minimise":
            return f"minimise {value}"
        if kind == "close":
            return f"close {value}"
        if kind == "open_item":
            return f"open {value}"
        if kind == "open_with":
            return f"open {value[1]} in {value[0]}"
        if kind == "open":
            return f"open {value}"
        if kind == "site":
            return f"open {value} in the browser"
        if kind == "search":
            return f'search the web for "{value}"'
        return f"click at {value[0]}, {value[1]}"

    def _do_action(self, action):
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._run_action, args=(action,),
                         daemon=True).start()

    def _run_action(self, action):
        kind, value = action
        try:
            if kind == "type":
                pc_actions.type_text(value, window=self.last_window)
                message = "Typed it."
            elif kind == "press":
                pc_actions.press_keys(value, window=self.last_window)
                message = f"Pressed {value}."
            elif kind == "type_in":
                pc_actions.type_text(value[0], window=value[1])
                message = f"Typed it in {value[1]}."
            elif kind == "press_in":
                pc_actions.press_keys(value[0], window=value[1])
                message = f"Pressed {value[0]} in {value[1]}."
            elif kind == "app_update":
                message = pc_actions.signal_update()
            elif kind == "click_control":
                label = pc_actions.click_control(value[0], window=value[1],
                                                 button=value[2], clicks=value[3])
                message = f'Clicked "{label}".'
            elif kind == "scroll":
                pc_actions.scroll(value)
                message = ("Scrolled down." if value > 0 else "Scrolled up.")
            elif kind == "switch":
                label = pc_actions.switch_app(value)
                message = f"Switched to {label}."
            elif kind == "minimise":
                label = pc_actions.minimise_app(value)
                message = f"Minimised {label}."
            elif kind == "close":
                label = pc_actions.close_app(value)
                message = f"Closed {label}."
            elif kind == "open_item":
                message = pc_actions.open_item(value)
            elif kind == "open_with":
                message = pc_actions.open_with(value[0], value[1])
            elif kind == "open":
                label = pc_actions.open_app(value)
                message = f"Opened {label}."
            elif kind == "site":
                pc_actions.open_site(value)
                message = f"Opened {value} in the browser."
            elif kind == "search":
                pc_actions.open_site(pc_actions.search_url(value))
                message = f"Here is the search for {value}."
            else:
                pc_actions.click_at(value[0], value[1])
                message = f"Clicked at {value[0]}, {value[1]}."
        except pc_actions.ActionError as exc:
            message = str(exc)
        self.q.put(("say", message))
        self.q.put(("action_done",))

    # -- ESP32 coding team ----------------------------------------------
    def _team_model(self):
        """The model for the coder sub agent."""
        if CHOSEN_MODEL["name"]:
            return CHOSEN_MODEL["name"]
        if has_model(code_model()):
            return code_model()
        return model_name()

    def _start_team(self, task):
        """Send an ESP32 coding order to the sub agents."""
        self.busy = True
        self.state = "thinking"
        self._clear_terminal(task)
        self._term_add("task", task)
        self._show_terminal()
        self._chat("Note", "ESP32 coding team started (see the coding terminal)")
        threading.Thread(target=self._run_team, args=(task,),
                         daemon=True).start()

    def _run_team(self, task):
        """Run the sub agents in the background and report to the terminal."""
        model = self._team_model()

        def emit(agent, text):
            self.q.put(("terminal", agent, text))

        try:
            result = esp32_team.run(task, emit, chat_stream, model)
        except Exception as exc:
            log_error("esp32 team: " + traceback.format_exc())
            emit("err", str(exc))
            self.q.put(("say", "The coding team hit a problem: " + str(exc)))
            self.q.put(("action_done",))
            return
        self.q.put(("team_done", result))

    def _freebuff(self, task):
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._do_freebuff, args=(task,),
                         daemon=True).start()

    def _do_freebuff(self, task):
        try:
            if task:
                note = pc_actions.use_freebuff(task)
            else:
                pc_actions.open_app("freebuff")
                note = "Freebuff is open, and its ads are on the screen."
        except pc_actions.ActionError as exc:
            note = str(exc)
        self.q.put(("say", note))
        self.q.put(("action_done",))

    def _add_rule(self, rule):
        """Save a rule the owner gave her, and use it at once."""
        rule = " ".join(str(rule or "").split()).strip(" .!?")
        if len(rule) < 3:
            self._speak("I did not catch the rule.")
            return
        try:
            with open(SELF_FILE, "a", encoding="utf-8") as fh:
                fh.write("- " + rule + "\n")
        except OSError as exc:
            self._speak("I cannot save the rule: " + str(exc))
            return
        self.messages[0]["content"] = system_prompt(self.title)
        self._speak("Rule added, and I follow it now.")

    def _self_code(self, task):
        if not task:
            self._speak("Tell me the change in a few words.")
            return
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._run_self_code, args=(task,),
                         daemon=True).start()

    def _say_edit(self, text):
        self.q.put(("say", text))
        self.q.put(("action_done",))

    def _run_self_code(self, task):
        """Ask the model for one exact change to her own code, then try it."""
        if re.search(r"\b(?:sub[- ]?agents?|esp32 team|datasheets?|"
                     r"coding team)\b", task, re.I):
            name = "esp32_team.py"
        elif re.search(r"\b(?:screen|look|vision|news|freebuff|open|site|"
                       r"search|type|note|app)\b", task, re.I):
            name = "pc_actions.py"
        else:
            name = "halsey_chat.py"
        path = BASE / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            self._say_edit("I cannot read my code: " + str(exc))
            return
        prompt = (
            "You change one Python file for Halsey, a voice app. "
            "Reply with JSON only, no other words:\n"
            '{"function": "<name of the one function to replace>", '
            '"code": "<the whole new function>"}\n'
            "Write the new function with no leading indentation. "
            "Keep its name the same.\n"
            "The change: " + task + "\n"
            "File " + name + ":\n" + text)
        try:
            raw = "".join(chat_stream([{"role": "user", "content": prompt}],
                                      model=model_name(), num_predict=400,
                                      keep_alive="5m", num_ctx=8192))
        except ChatError as exc:
            self._say_edit("I cannot plan the change now: " + str(exc))
            return
        change = _read_function(raw)
        if not change:
            log_error("self edit reply: " + raw[:400])
            self._say_edit("I could not plan that change, so my code is the same.")
            return
        new_text = _swap_function(text, change[0], change[1])
        if new_text is None:
            log_error("self edit no fit: " + change[0])
            self._say_edit("That change did not fit my code, so I made no change.")
            return
        try:
            compile(new_text, name, "exec")
        except SyntaxError as exc:
            self._say_edit("The new code had an error on line %s, so I kept "
                           "the old code." % exc.lineno)
            return
        try:
            folder = BACKUP_DIR / "edit"
            folder.mkdir(parents=True, exist_ok=True)
            keep = folder / (time.strftime("%Y%m%d-%H%M%S") + "-" + name)
            shutil.copy2(path, keep)
            temp = BASE / (name + ".new")
            temp.write_text(new_text, encoding="utf-8")
            os.replace(temp, path)
            PENDING.write_text(json.dumps({"file": name, "backup": str(keep),
                                           "tries": 0}), encoding="utf-8")
        except OSError as exc:
            self._say_edit("I cannot save the change: " + str(exc))
            return
        self.q.put(("say", "My new code is in, so I will restart and check it."))
        self.q.put(("restart",))

    def _suggest(self, proactive=False):
        if self.busy:
            return
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._run_suggest, args=(proactive,),
                         daemon=True).start()

    def _run_suggest(self, proactive):
        """Say one new feature that fits the way the owner uses her."""
        heard = recent_requests(12)
        prompt = (
            "You are Halsey, a voice helper on a Windows PC with a local "
            "model. You can already: " + CAPABILITIES + ".\n"
            "What the owner asked lately: "
            + ("; ".join(heard) or "nothing yet")
            + "\nName one new feature that would help this owner. "
            "One short sentence. No question. Start with the word Add.")
        try:
            idea = "".join(chat_stream(
                [{"role": "user", "content": prompt}],
                model=chat_model(), num_predict=60,
                keep_alive="30m")).strip()
        except ChatError as exc:
            self._say_edit("I cannot make an idea now: " + str(exc))
            return
        idea = speakable(idea) or "Add a timer that tells you when to stop."
        if not re.match(r"add\b", idea, re.I):
            idea = "Add " + idea
        idea = re.sub(r"^Add\s+add(?:ing)?\s+", "Add ", idea, flags=re.I)
        try:
            with open(IDEAS, "a", encoding="utf-8") as fh:
                fh.write("- " + time.strftime("%Y-%m-%d") + "  " + idea + "\n")
        except OSError:
            pass
        lead = "From what you ask me, here is an idea: " if proactive else ""
        self.q.put(("say", lead + idea))
        self.q.put(("action_done",))

    def _edit_ok(self):
        """She stayed up after a self-edit. Drop the rollback mark."""
        try:
            PENDING.unlink()
        except OSError:
            pass

    # -- research -------------------------------------------------------
    def _resume_research(self):
        """Pick up a research that a restart stopped."""
        state = load_research()
        if state and not state.get("done"):
            threading.Thread(target=self._research_loop, daemon=True).start()

    def _start_research(self, topic=""):
        topic = " ".join(str(topic or "").split()).strip(" .!?")
        state = load_research()
        if state and not state.get("done") and not topic:
            self._speak("I am already researching " + state.get("topic", "a topic")
                        + ", so ask me to summarize when you are ready.")
            return
        if not topic:
            topic = self._pick_topic()
        if not topic:
            self._speak("Tell me the topic to research.")
            return
        state = {"topic": topic, "notes": [], "done": False,
                 "started": time.strftime("%Y-%m-%d %H:%M")}
        save_research(state)
        self._speak("Research started on " + topic
                    + ", and I will read pages in the background.")
        threading.Thread(target=self._research_loop, daemon=True).start()

    def _pick_topic(self):
        """Choose one topic from what the owner asked lately."""
        heard = recent_requests(12)
        prompt = ("You are Halsey, a voice helper. The owner asked lately: "
                  + ("; ".join(heard) or "nothing yet")
                  + "\nName one topic worth a short research for this owner. "
                  "Reply with the topic only, three to five words, no question.")
        try:
            topic = "".join(chat_stream(
                [{"role": "user", "content": prompt}],
                model=chat_model(), num_predict=30, keep_alive="30m")).strip()
        except ChatError as exc:
            log_error("research topic: " + str(exc))
            return ""
        return " ".join(topic.split()).strip(" .!?\"'")[:80]

    def _research_loop(self):
        """Read pages one by one and keep two lines from each. No owner needed."""
        state = load_research()
        if not state or state.get("done"):
            return
        topic = state.get("topic", "")
        seen = {note.get("url") for note in state.get("notes", [])}
        for query in (topic, topic + " explained", topic + " news"):
            if len(state.get("notes", [])) >= RESEARCH_MAX:
                break
            try:
                results = pc_actions.web_search(query, count=4)
            except pc_actions.ActionError as exc:
                log_error("research search: " + str(exc))
                continue
            for title, url, _snippet in results:
                latest = load_research()
                if latest.get("done") or len(state.get("notes", [])) >= RESEARCH_MAX:
                    break
                if not url or url in seen:
                    continue
                seen.add(url)
                while self.busy or self.speaking:
                    time.sleep(3)
                if load_research().get("done"):
                    break
                try:
                    page_title, text = pc_actions.page_text(url)
                except pc_actions.ActionError:
                    continue
                note = self._research_note(topic, text)
                if not note:
                    continue
                state["notes"] = list(state.get("notes", [])) + [
                    {"url": url, "title": page_title or title, "note": note}]
                state["updated"] = time.strftime("%Y-%m-%d %H:%M")
                save_research(state)
                time.sleep(RESEARCH_GAP)
        latest = load_research()
        if not latest.get("done"):
            latest["notes"] = state.get("notes", [])
            latest["done"] = True
            latest["updated"] = time.strftime("%Y-%m-%d %H:%M")
            save_research(latest)

    def _research_note(self, topic, text):
        """One short sentence from one page, for the later summary."""
        prompt = ("These words come from one web page about " + topic + ". "
                  "Write one short sentence for a spoken summary. "
                  "Use only these words. No list, no link, no question."
                  "\n\n" + text)
        try:
            note = "".join(chat_stream(
                [{"role": "user", "content": prompt}], model=chat_model(),
                num_predict=90, keep_alive="30m", num_ctx=4096)).strip()
        except ChatError as exc:
            log_error("research note: " + str(exc))
            return ""
        return speech_text(note)

    def _research_summary(self):
        """Speak the summary now. False means there is no research at all."""
        state = load_research()
        if not state:
            return False
        notes = [note.get("note", "") for note in state.get("notes", [])
                 if note.get("note")]
        if not notes:
            self._speak("I have no research notes yet.")
            return True
        state["done"] = True
        save_research(state)
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._say_research_summary,
                         args=(state, notes), daemon=True).start()
        return True

    def _say_research_summary(self, state, notes):
        """Speak the short summary the owner asked to hear."""
        topic = state.get("topic", "the topic")
        body = "\n".join("- " + note for note in notes)[:3000]
        prompt = ("Here are notes about " + topic + ".\n" + body
                  + "\nWrite the summary in one short sentence for "
                  "speaking. No list, no link, no question.")
        try:
            answer = "".join(chat_stream(
                [{"role": "user", "content": prompt}], model=chat_model(),
                num_predict=80, keep_alive="30m", num_ctx=4096)).strip()
        except ChatError as exc:
            self.q.put(("say", "I cannot write the summary: " + str(exc)))
            self.q.put(("action_done",))
            return
        answer = speech_text(answer) or speech_text(notes[0])
        state["summary"] = answer
        save_research(state)
        self.q.put(("say", answer))
        self.q.put(("action_done",))

    def _stop_research(self):
        state = load_research()
        if not state or state.get("done"):
            self._speak("No research is running.")
            return
        count = len(state.get("notes", []))
        state["done"] = True
        state["updated"] = time.strftime("%Y-%m-%d %H:%M")
        save_research(state)
        self._speak("Research stopped after " + pages_word(count) + ".")

    def _research_status(self):
        state = load_research()
        if not state:
            self._speak("I have no research now.")
            return
        count = len(state.get("notes", []))
        topic = state.get("topic", "a topic")
        if state.get("done"):
            self._speak("The research on " + topic + " is done after "
                        + pages_word(count) + ", so ask me to summarize.")
            return
        self._speak("I am researching " + topic + " and have read "
                    + pages_word(count) + " so far.")

    # -- light security -------------------------------------------------
    def _security(self, kind, value):
        if kind in ("link", "cert") and not value:
            self._speak("Tell me the site, like example dot com.")
            return
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._run_security, args=(kind, value),
                         daemon=True).start()

    def _run_security(self, kind, value):
        try:
            if kind == "pc":
                message = " ".join(pc_actions.security_check())
            elif kind == "link":
                verdict, findings = pc_actions.link_check(value)
                if findings:
                    message = ("That link " + verdict + ": "
                               + "; ".join(findings[:2]) + ".")
                else:
                    message = "That link " + verdict + "."
            elif kind == "cert":
                message = pc_actions.site_cert(value)
            else:
                message = PASSWORD_TIPS
        except pc_actions.ActionError as exc:
            message = str(exc)
        self.q.put(("say", message))
        self.q.put(("action_done",))

    def _read_news(self, kind):
        self.busy = True
        self.state = "thinking"
        threading.Thread(target=self._say_news, args=(kind,),
                         daemon=True).start()

    def _say_news(self, kind):
        try:
            lines = pc_actions.news(kind)
        except pc_actions.ActionError as exc:
            self.q.put(("say", str(exc)))
            self.q.put(("action_done",))
            return
        self.q.put(("say", "Latest headlines: " + "; ".join(lines),
                    "Latest headlines:\n- " + "\n- ".join(lines)))
        self.q.put(("action_done",))

    def close(self):
        self._alive = False
        if isinstance(sys.stdout, _Tee):
            sys.stdout = self._out
        if isinstance(sys.stderr, _Tee):
            sys.stderr = self._err
        if self.page_server is not None:
            try:
                self.page_server.shutdown()
                self.page_server.server_close()
            except Exception:
                pass
            self.page_server = None
        self.stop_speaking()
        self.listener.stop()
        self.speaker.close()
        if getattr(self, "term_win", None) is not None:
            try:
                self.term_win.destroy()
            except tk.TclError:
                pass
            self.term_win = None
            self.term = None
        if self.chat_win is not None:
            self.chat_win.destroy()
            self.chat_win = None
            self.chat = None
        self.root.destroy()


# -- command line -------------------------------------------------------
def one_shot(question):
    web_context, web_source = web_lookup(question)
    messages = [{"role": "system", "content": system_prompt()}]
    if web_context:
        messages.append({"role": "system", "content": web_context})
    messages.append({"role": "user", "content": question})
    print("halsey> ", end="", flush=True)
    parts = []
    try:
        for piece in chat_stream(messages):
            parts.append(piece)
            print(piece, end="", flush=True)
    except ChatError as exc:
        print("\nerror: " + str(exc))
        return 1
    raw = "".join(parts).strip()
    answer = pc_actions.cite_source(raw, web_source)
    if answer != raw:
        print(answer[len(raw):], end="")
    print()
    speaker = voice.Speaker(enabled=True)
    speaker.say(speech_text(answer) or "I put the details above.")
    speaker.wait(180)
    return 0


def check():
    print(f"Server: {base_url()}")
    try:
        names = list_models()
    except ChatError as exc:
        print("  " + str(exc).replace("\n", "\n  "))
        return 1
    print("  up")
    roles = (("talk", chat_model()), ("code", code_model()),
             ("think", deep_model()), ("notes", embed_model()),
             ("eye", pc_actions.vision_model(base_url(), names)),
             ("edit", model_name()))
    missing = []
    for role, name in roles:
        there = any(same_model(n, name) for n in names)
        print(f"  {role:5s} {'yes' if there else 'NO ':4s} {name}")
        if not there and name not in missing:
            missing.append(name)
    if missing:
        print("\nMissing models on the card. Run:")
        for name in missing:
            print(f"  ollama pull {name}")
        return 1
    print("\nAll models are ready.")
    print(f"Voice: {voice.describe()}")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if argv and argv[0] == "--check":
        return check()
    if argv:
        return one_shot(" ".join(argv))

    # One Halsey only. Two windows would talk over each other.
    try:
        if not VERSION_FILE.is_file():
            VERSION_FILE.write_text(VERSION + "\n", encoding="utf-8")
    except OSError:
        pass

    # One Halsey only. Wait up to six seconds, so the copy that is
    # restarting can exit and free the port.
    lock = None
    for _try in range(20):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 47654))
            sock.listen(1)
            lock = sock
            break
        except OSError:
            sock.close()
            time.sleep(0.3)
    if lock is None:
        log_error("Another Halsey is already running. This one stopped.")
        print("Halsey is already running.", file=sys.stderr)
        return 0

    global ROLLED_BACK
    ROLLED_BACK = settle_edit()
    if ROLLED_BACK:
        log_error("self-edit rolled back: " + ROLLED_BACK)

    root = tk.Tk()
    try:
        OrbApp(root)
    except Exception:
        print(traceback.format_exc(), file=sys.stderr)
        root.destroy()
        return 1
    try:
        root.mainloop()
    except Exception:
        log_error(traceback.format_exc())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
