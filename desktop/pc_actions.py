#!/usr/bin/env python3
"""Screen and PC control for Halsey. Windows only, no packages.

    look()          take a screenshot and ask the vision model about it
    open_app(name)  start a known program
    switch_app(name)   bring an open app window to the front
    minimise_app(name) minimise an open app window
    close_app(name)    ask an open app window to close, as the X button does
    open_site(url)  open a web address in the browser
    search_url(q)   make a Google search address from words
    type_text(t)    type into the window in front
    press_keys(k)   press a key or a key combination
    click_at(x, y)  move the mouse and click
    find_control(n) read the name and the place of a button on the screen
    click_control(n) move the mouse and click the button with that name
    scroll(n)       turn the mouse wheel n lines
    security_check()  Defender, firewall and open doors of this PC
    link_check(u)   red flags in a link, no page opened
    site_cert(u)    the certificate of a site and its end date
    science_question(t) is it a biology, anatomy or biomechanics question?
    web_reference(q) trusted web notes for that question

Every action is a direct request from the owner. Nothing runs on its own.
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Halsey"
SEARCH_URL = "https://lite.duckduckgo.com/lite/?q="
GOOGLE_URL = "https://www.google.com/search?q="
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")

VISION_CHOICES = ("qwen2.5vl:3b", "moondream")  # best eye first
VISION_MODEL = os.environ.get("HALSEY_VISION_MODEL", "")  # owner's pick
FREEBUFF = (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
            / "@codebufffreebuff-desktop" / "Freebuff.exe")

FEEDS = {
    "ai": (("Google News", "https://news.google.com/rss/search?q=artificial"
                            "+intelligence&hl=en-US&gl=US&ceid=US:en"),
           ("OpenAI", "https://openai.com/blog/rss.xml")),
    "hardware": (("Hackaday", "https://hackaday.com/blog/feed/"),
                 ("Tom's Hardware", "https://www.tomshardware.com/feeds/all")),
    "dev": (("Hacker News", "https://hnrss.org/frontpage"),
            ("The Verge", "https://www.theverge.com/rss/index.xml")),
}

NEWS_TTL = 600
HEADLINES = 3
NEWS_CACHE = {}
ATOM = "{http://www.w3.org/2005/Atom}"

SIGNAL_LNK = Path.home() / "Desktop" / "Signal IntelGo Command Center.lnk"
SIGNAL_EXE = Path.home() / "AppData" / "Local" / "SignalIntelGo" / "SignalIntelGo.exe"
SIGNAL_TARGET = SIGNAL_LNK if SIGNAL_LNK.is_file() else SIGNAL_EXE

# Window titles Halsey can aim keys at, by spoken name.
WINDOWS = {"signal intel go": "Signal IntelGo",
           "signal intelgo": "Signal IntelGo",
           "sigint": "Signal IntelGo",
           "command center": "Signal IntelGo"}

APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "freebuff": str(FREEBUFF),
    "files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "code": "code",
    "vs code": "code",
    "visual studio code": "code",
    "signal intel go": str(SIGNAL_TARGET),
    "signal intelgo": str(SIGNAL_TARGET),
    "sigint": str(SIGNAL_TARGET),
    "command center": str(SIGNAL_TARGET),
    "file explorer": "explorer.exe",
    "command prompt": "cmd.exe",
}

# Other names the owner may say for an app in the Start menu.
APP_ALIASES = {
    "vs code": ("visual studio code",),
    "vscode": ("visual studio code",),
    "epic": ("epic games launcher",),
    "epic games": ("epic games launcher",),
    "obs": ("obs studio",),
    "roblox": ("roblox player",),
    "minecraft": ("minecraft launcher",),
    "teams": ("microsoft teams",),
    "word": ("word", "microsoft word"),
    "excel": ("excel", "microsoft excel"),
    "powerpoint": ("powerpoint", "microsoft powerpoint"),
    "outlook": ("outlook", "microsoft outlook"),
    "onenote": ("onenote", "microsoft onenote"),
    "firefox": ("firefox", "mozilla firefox"),
    "brave": ("brave browser", "brave"),
    "telegram": ("telegram desktop", "telegram"),
    "zoom": ("zoom workplace", "zoom"),
    "vlc": ("vlc media player",),
    "7 zip": ("7 zip file manager", "7 zip"),
}

APP_CACHE = {"at": 0.0, "items": [], "failed": False}
APP_CACHE_SECONDS = 300


def open_windows():
    """Titles of the windows that are open on this PC."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        titles = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _extra):
            if user32.IsWindowVisible(hwnd):
                size = user32.GetWindowTextLengthW(hwnd)
                if size:
                    buf = ctypes.create_unicode_buffer(size + 1)
                    user32.GetWindowTextW(hwnd, buf, size + 1)
                    if buf.value.strip():
                        titles.append(buf.value.strip())
            return True

        user32.EnumWindows(each, 0)
        return titles
    except Exception:
        return []


def window_name(text):
    """The title of the open window a spoken name points at, or None."""
    want = str(text or "").strip().lower().rstrip(".!?")
    if want in WINDOWS:
        return WINDOWS[want]
    if len(want) < 2:
        return None
    for title in open_windows():
        if want in title.lower():
            return title
    return None


SIGNAL_DIR = Path.home() / "AppData" / "Local" / "SignalIntelGo"
APP_BACKUPS = Path.home() / "AppData" / "Local" / "SignalIntelGo-backups"


def signal_builds():
    """Build folders in Downloads and Desktop that hold an app folder."""
    found = []
    for root in (Path.home() / "Downloads", Path.home() / "Desktop"):
        try:
            for path in root.glob("Signal_IntelGo*"):
                if not path.is_dir():
                    continue
                for app in (path / "app", path / "Signal_IntelGo" / "app"):
                    if app.is_dir():
                        found.append((app.stat().st_mtime, app.parent))
                        break
        except OSError:
            continue
    found.sort(reverse=True)
    return [path for _when, path in found]


def signal_running():
    """True when the app has a window on the screen."""
    out = _ps("$p = Get-Process | Where-Object { $_.MainWindowTitle -like "
              "'*Signal IntelGo*' }\n"
              "if ($p) { 'yes' } else { 'no' }\n", timeout=20)
    return "yes" in out


def close_signal_intel():
    """Stop the app, and only the app."""
    _ps("Get-Process | Where-Object { $_.MainWindowTitle -like "
        "'*Signal IntelGo*' } | Stop-Process -Force -ErrorAction SilentlyContinue\n"
        "Write-Output 'ok'\n", timeout=20)


def signal_update():
    """Put the newest build from Downloads in place of the installed app."""
    builds = signal_builds()
    if not builds:
        raise ActionError("I see no Signal IntelGo build in Downloads or on "
                          "the Desktop.")
    build = builds[0]
    old = SIGNAL_DIR / "app"
    new = build / "app"
    if not old.is_dir():
        raise ActionError("Signal IntelGo is not installed on this PC.")
    if new.stat().st_mtime <= old.stat().st_mtime:
        raise ActionError(
            "The newest build is " + time.strftime(
                "%Y-%m-%d", time.localtime(new.stat().st_mtime))
            + " and the app on this PC is newer. Put a new build in "
            "Downloads first.")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = APP_BACKUPS / ("signalintel-" + stamp)
    count = 1
    while backup.exists():
        count += 1
        backup = APP_BACKUPS / ("signalintel-" + stamp + "-" + str(count))
    try:
        APP_BACKUPS.mkdir(parents=True, exist_ok=True)
        shutil.copytree(old, backup)
        close_signal_intel()
        time.sleep(1)
        shutil.rmtree(old)
        shutil.copytree(new, old)
    except OSError as exc:
        raise ActionError("I cannot install the build: " + str(exc)) from exc
    open_app("signal intel go")
    for _try in range(20):
        time.sleep(1)
        if signal_running():
            return ("Signal IntelGo is updated and open. The old app is in "
                    + backup.name + ".")
    try:
        shutil.rmtree(old)
        shutil.copytree(backup, old)
    except OSError:
        pass
    open_app("signal intel go")
    raise ActionError("The new build did not open. I put the old app back.")

KEYS = {
    "enter": "{ENTER}", "return": "{ENTER}", "tab": "{TAB}", "escape": "{ESC}",
    "esc": "{ESC}", "space": " ", "backspace": "{BACKSPACE}",
    "delete": "{DELETE}", "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}",
    "right": "{RIGHT}", "home": "{HOME}", "end": "{END}", "page up": "{PGUP}",
    "page down": "{PGDN}", "f1": "{F1}", "f2": "{F2}", "f3": "{F3}",
    "f4": "{F4}", "f5": "{F5}", "f6": "{F6}", "f7": "{F7}", "f8": "{F8}",
    "f9": "{F9}", "f10": "{F10}", "f11": "{F11}", "f12": "{F12}",
    "ctrl+a": "^a", "ctrl+c": "^c", "ctrl+f": "^f", "ctrl+s": "^s",
    "ctrl+v": "^v", "ctrl+x": "^x", "ctrl+z": "^z", "ctrl+y": "^y",
    "alt+tab": "%{TAB}", "alt+f4": "%{F4}",
}


class ActionError(RuntimeError):
    """An action the owner can act on."""


def available():
    return os.name == "nt" and shutil.which("powershell.exe") is not None


def _quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def _ps(script, timeout=60):
    if not available():
        raise ActionError("This needs Windows.")
    with tempfile.TemporaryDirectory(prefix="halsey-pc-") as tmp:
        path = Path(tmp) / "run.ps1"
        path.write_text(script, encoding="utf-8")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            done = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(path)],
                capture_output=True, text=True, timeout=timeout,
                creationflags=flags)
        except subprocess.TimeoutExpired as exc:
            raise ActionError("The action took too long.") from exc
        except OSError as exc:
            raise ActionError(str(exc)) from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "unknown error").strip()
        raise ActionError(detail.splitlines()[0][:300])
    return (done.stdout or "").strip()


def foreground_title():
    """Title of the window in front, so Halsey can give focus back to it."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        size = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(size + 1)
        user32.GetWindowTextW(hwnd, buf, size + 1)
        return buf.value.strip()
    except Exception:
        return ""


# -- screen -------------------------------------------------------------
def capture(path=None):
    """Save a picture of the main screen and return the path."""
    path = Path(path or (Path(tempfile.gettempdir()) /
                         "halsey-screen.png"))
    script = (
        "Add-Type -AssemblyName System.Drawing\n"
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds\n"
        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height)\n"
        "$g = [System.Drawing.Graphics]::FromImage($bmp)\n"
        "$g.CopyFromScreen(0, 0, 0, 0, $bmp.Size)\n"
        f"$bmp.Save({_quote(path)}, [System.Drawing.Imaging.ImageFormat]::Png)\n"
        "$g.Dispose(); $bmp.Dispose()\n"
        "Write-Output 'ok'\n"
    )
    _ps(script, timeout=30)
    if not path.is_file():
        raise ActionError("The screenshot was not saved.")
    return path


def screen_text(timeout=30):
    """Read the screen now: the window in front and the words on it.

    Uses the OCR reader built into Windows (no packages, no cloud).
    A read takes about one to two seconds. Raises ActionError when the
    screen has no readable words, for example when the PC is locked.
    """
    if not available():
        raise ActionError("This needs Windows.")
    path = Path(tempfile.gettempdir()) / "halsey-ocr.png"
    try:
        out = _ps(_OCR_SCRIPT.replace("__SHOT__", _quote(str(path))),
                  timeout=timeout)
    except (ActionError, OSError, ValueError, UnicodeError) as exc:
        raise ActionError("I cannot read the screen: " + str(exc)) from exc
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    title = foreground_title()
    if title and any(word in title.lower() for word in ("halsey", "cortana")):
        title = ""
    lines = []
    for raw in out.splitlines():
        line = " ".join(raw.split())
        if len(line) < 2 or line == title or line in lines:
            continue
        lines.append(line)
    words = "; ".join(lines)[:420].strip("; ")
    if title and words:
        return 'Window "%s": %s' % (title[:80], words)
    if words:
        return words
    if title:
        return 'Window "%s".' % title[:80]
    raise ActionError("The screen is dark or has no readable words.")


_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen(0, 0, 0, 0, $bmp.Size)
$path = __SHOT__
$bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($Task, $Type) {
  $net = $asTask.MakeGenericMethod($Type).Invoke($null, @($Task))
  $net.Wait(-1) | Out-Null
  $net.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$soft = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
}
if (-not $engine) { throw 'No OCR language on this PC.' }
$result = Await ($engine.RecognizeAsync($soft)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()
Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue
foreach ($line in $result.Lines) { Write-Output $line.Text }
"""


def model_names(base_url, timeout=10):
    """The model names the server has. Empty when it does not answer."""
    try:
        with urllib.request.urlopen(base_url + "/api/tags",
                                    timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, ValueError):
        return []
    return [m.get("name", "") for m in data.get("models", [])]


def same_model(a, b):
    """True when two model names point to the same file."""
    def norm(name):
        text = str(name or "").strip().lower()
        return text if ":" in text else text + ":latest"
    return norm(a) == norm(b)


def vision_model(base_url, names=None):
    """The eye on the card: the owner's pick, else the best one. Else ""."""
    if names is None:
        names = model_names(base_url)
    picks = (VISION_MODEL,) if VISION_MODEL else VISION_CHOICES
    for want in picks:
        if any(same_model(n, want) for n in names):
            return want
    return ""


EYE_KEEP = "30m"       # keep the eye loaded between looks
EYE_CTX = 4096         # same context in the warm and in every look


def _eye_options(**extra):
    """Options for the eye. The warm and every look must use the same ones,
    or Ollama loads the vision model again (about two minutes from the card)."""
    options = {
        "temperature": 0.2,
        "num_predict": 110,
        "num_ctx": EYE_CTX,
        "num_thread": max(4, os.cpu_count() or 4),
    }
    options.update(extra)
    return options


def warm_eye(base_url, timeout=300):
    """Load the eye model now and keep it loaded. Returns its name or ""."""
    eye = vision_model(base_url)
    if not eye:
        return ""
    payload = {
        "model": eye,
        "prompt": "hi",
        "stream": False,
        "keep_alive": EYE_KEEP,
        "options": _eye_options(num_predict=1),
    }
    req = urllib.request.Request(
        base_url + "/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
    except (urllib.error.URLError, OSError):
        return ""
    return eye


def look(base_url, prompt=None, timeout=300):
    """Screenshot, then ask the vision model what it sees."""
    eye = vision_model(base_url)
    if not eye:
        raise ActionError("The eye model is not on the card. Run: ollama pull "
                          + VISION_CHOICES[0])
    path = capture()
    try:
        image = base64.b64encode(path.read_bytes()).decode("ascii")
    finally:
        path.unlink(missing_ok=True)
    payload = {
        "model": eye,
        "prompt": prompt or (
            "This is a picture of a computer screen. Name the open apps and "
            "read the main words that you can see. Two short sentences."),
        "images": [image],
        "stream": False,
        "keep_alive": EYE_KEEP,
        "options": _eye_options(),
    }
    req = urllib.request.Request(
        base_url + "/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.URLError as exc:
        raise ActionError(f"Cannot reach Ollama: {exc}") from exc
    text = (data.get("response") or "").strip()
    if not text:
        raise ActionError("The eye model said nothing.")
    return text


# -- web ----------------------------------------------------------------
def _html_text(body):
    """Readable words from an HTML page."""
    body = re.sub(r"<(script|style|noscript|svg)\b[^>]*>.*?</\1\s*>",
                  " ", body, flags=re.S | re.I)
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    body = re.sub(r"<[^>]+>", " ", body)
    return " ".join(html.unescape(body).split())


def _real_link(href):
    """The real address behind a search result link."""
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    parts = urllib.parse.urlparse(href)
    if "duckduckgo.com" in parts.netloc:
        target = urllib.parse.parse_qs(parts.query).get("uddg")
        if target:
            href = target[0]
    if not re.match(r"^https?://", href, re.I):
        return ""
    return href


_GOOGLE_RESULT_RE = re.compile(
    r'<a[^>]*href="([^"]+)"[^>]*>(?:(?!</a>).)*?<h3[^>]*>(.*?)</h3>',
    re.S | re.I)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _browser_path():
    """The Chrome or Edge program on this PC, or empty for none."""
    pick = (os.environ.get("HALSEY_BROWSER") or "").strip()
    if pick and Path(pick).is_file():
        return pick
    roots = (os.environ.get("ProgramFiles") or "",
             os.environ.get("ProgramFiles(x86)") or "",
             os.environ.get("LOCALAPPDATA") or "")
    names = (("Google", "Chrome", "Application", "chrome.exe"),
             ("Microsoft", "Edge", "Application", "msedge.exe"))
    # Chrome first in every place, so Edge never wins over Chrome.
    for parts in names:
        for root in roots:
            if not root:
                continue
            path = Path(root).joinpath(*parts)
            if path.is_file():
                return str(path)
    return ""


def _browser_dom(url, timeout=30):
    """The page HTML that Chrome or Edge shows, or empty on a miss."""
    program = _browser_path()
    if not program:
        return ""
    profile = tempfile.mkdtemp(prefix="halsey-google-")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(
            [program, "--headless=new", "--disable-gpu", "--no-first-run",
             "--no-default-browser-check", "--disable-extensions",
             "--user-agent=" + BROWSER_UA, "--lang=en-US",
             "--user-data-dir=" + profile,
             "--virtual-time-budget=8000", "--dump-dom", url],
            capture_output=True, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return ""
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    return done.stdout.decode("utf-8", "replace")


def _google_items(dom):
    """Results in a Google page: [(title, link, snippet, host)]."""
    finds = list(_GOOGLE_RESULT_RE.finditer(dom))
    items = []
    for number, found in enumerate(finds):
        end = finds[number + 1].start() if number + 1 < len(finds) else len(dom)
        tail = dom[found.end():end]
        link = html.unescape(found.group(1))
        if not link.startswith("/") and not re.match(r"^https?://", link, re.I):
            continue
        title = _html_text(found.group(2)) or link
        block = re.search(r'class="[^"]*VwiC3b[^"]*"[^>]*>(.*?)</div>',
                          tail, re.S)
        snippet = _html_text(block.group(1)) if block else ""
        cite = re.search(r"<cite[^>]*>(.*?)</cite>", tail, re.S)
        host = _html_text(cite.group(1)).split(" ")[0] if cite else ""
        items.append((title, link, snippet, host))
    return items


def _google_link(link):
    """The real address behind a Google click link, or empty."""
    if not link.startswith("/"):
        return link
    req = urllib.request.Request(
        "https://www.google.com" + link,
        headers={"User-Agent": BROWSER_UA,
                 "Referer": "https://www.google.com/"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=15):
            return ""
    except urllib.error.HTTPError as exc:
        where = str(exc.headers.get("Location") or "")
        return where if re.match(r"^https?://", where, re.I) else ""
    except (urllib.error.URLError, OSError, ValueError):
        return ""


def _google_search(query, count=6):
    """Google results for the words: [(title, address, snippet)]."""
    words = " ".join(str(query or "").split())
    if not words:
        raise ActionError("There is nothing to look for.")
    address = (GOOGLE_URL + urllib.parse.quote_plus(words)
               + "&num=%d&hl=en&gl=us&pws=0" % count)
    items = _google_items(_browser_dom(address))
    ranked = sorted(
        ((_source_for(host or link)[0], index, title, link, snippet)
         for index, (title, link, snippet, host) in enumerate(items)),
        key=lambda item: (item[0], item[1]))
    found = []
    last = 0.0
    for _rank, _index, title, link, snippet in ranked:
        if len(found) >= min(count, PAGES + 2):
            break
        if link.startswith("/"):
            wait = 1.5 - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
            last = time.monotonic()
            link = _google_link(link)
        if link:
            found.append((title, link, snippet))
    if not found:
        raise ActionError("I found no pages for that.")
    return found


def _ddg_search(query, count=6):
    """DuckDuckGo results for the words: [(title, address, snippet)]."""
    words = " ".join(str(query or "").split())
    if not words:
        raise ActionError("There is nothing to look for.")
    req = urllib.request.Request(
        SEARCH_URL + urllib.parse.quote_plus(words),
        headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise ActionError("I cannot reach the search page.") from exc
    hits = list(re.finditer(
        r"<a\b[^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>",
        body, re.S | re.I))
    snippets = re.findall(
        r"<td class=['\"]result-snippet['\"][^>]*>(.*?)</td>",
        body, re.S | re.I)
    found = []
    for index, hit in enumerate(hits[:count]):
        href = re.search(r"href=['\"]([^'\"]+)['\"]", hit.group(0), re.I)
        if not href:
            continue
        link = _real_link(href.group(1))
        if not link:
            continue
        title = _html_text(hit.group(1)) or link
        snippet = _html_text(snippets[index]) if index < len(snippets) else ""
        found.append((title, link, snippet))
    if not found:
        raise ActionError("I found no pages for that.")
    return found


def web_search(query, count=6):
    """Pages for the words. Google first, then DuckDuckGo Lite."""
    try:
        return _google_search(query, count)
    except ActionError:
        pass
    return _ddg_search(query, count)


def page_text(url, limit=4500):
    """Title and first words of a web page. Read only."""
    url = str(url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        raise ActionError("That is not a web address.")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            kind = (resp.headers.get("Content-Type") or "").lower()
            if "html" not in kind and "text" not in kind:
                raise ActionError("That page is not text.")
            raw = resp.read(700000)
    except ActionError:
        raise
    except (urllib.error.URLError, OSError) as exc:
        raise ActionError("I cannot open that page.") from exc
    body = raw.decode("utf-8", "replace")
    title = ""
    found = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    if found:
        title = _plain_title(_html_text(found.group(1)))
    text = _html_text(body)
    if not text:
        raise ActionError("That page has no words I can read.")
    return title, text[:limit]


def _plain_title(text):
    """Make a title safe to speak: ASCII only, one line, short."""
    text = (text.replace("\u2013", "-").replace("\u2014", "-")
            .replace("\u2011", "-").replace("\u2019", "'"))
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    return " ".join(text.split())[:140]


# -- web notes for biology, anatomy and biomechanics --------------------
SCIENCE_RE = re.compile(
    r"""
    \b(?:
      # biology
      biolog\w*|biochem\w*|cell(?:s|ular)?|dna|rna|genes?|genetic\w*|
      genome|proteins?|enzymes?|metaboli\w*|mitochondri\w*|organelle\w*|
      bacteri\w*|virus(?:es)?|viral|organism\w*|evolution\w*|ecolog\w*|
      photosynthesis|respiration|mitosis|meiosis|chromosome\w*|hormones?|
      immune|immunity|physiolog\w*|microbiolog\w*|zoolog\w*|botany|taxonom\w*
      |
      # anatomy
      anatom\w*|muscles?|muscular|bones?|skeletal|skeleton|joints?|
      tendons?|ligaments?|cartilage|nerves?|neurons?|synapse|organs?|
      tissues?|heart|lungs?|liver|kidneys?|brain|spine|spinal|vertebrae?|
      skull|ribs?|pelvis|shoulder|knees?|hips?|ankles?|elbows?|wrists?|
      neck|rotator\ cuff|acl|mcl|meniscus|patella|femur|tibia|fibula|
      humerus|scapula|clavicle|biceps|triceps|quadriceps|hamstrings?|
      glutes?|gluteus|deltoid|pectoral\w*|latissimus|calf|achilles|
      diaphragm|abdominal\w*|arter(?:y|ies)|veins?|capillar\w*|retina|
      cornea|skin|blood|circulatory|nervous|respiratory|skeletal\ system|
      immune\ system|lymph\w*
      |
      # biomechanics
      biomechanic\w*|kinesiolog\w*|kinematic\w*|kinetic\w*|gait|
      postur\w*|locomot\w*|torque|lever(?:age)?|moment\ arm|
      cent(?:er|re)\ of\ mass|ground\ reaction|force\ plate|electromyograph\w*|
      emg|range\ of\ motion|flexion|abduction|adduction|pronation|supination|
      dorsiflexion|plantarflexion|stride|impulse|momentum|viscoelastic|
      shear\ (?:force|stress|strain)|tendon\ stiffness|stretch[- ]shortening|
      joint\ angle|muscle\ force|squat\w*|jump\w*|landing|sprint\w*|throwing|
      treadmill|ergonomic\w*|anthropometr\w*|musculoskeletal
    )\b
    """,
    re.I | re.X)

TRUSTED_SOURCES = (
    ("medlineplus.gov", "MedlinePlus"),
    ("ncbi.nlm.nih.gov", "NCBI"),
    ("clevelandclinic.org", "Cleveland Clinic"),
    ("mayoclinic.org", "Mayo Clinic"),
    ("hopkinsmedicine.org", "Johns Hopkins Medicine"),
    ("wikipedia.org", "Wikipedia"),
    ("britannica.com", "Britannica"),
    ("openstax.org", "OpenStax"),
    ("teachmeanatomy.info", "TeachMeAnatomy"),
    ("physio-pedia.com", "Physiopedia"),
    ("asbweb.org", "American Society of Biomechanics"),
    ("isbweb.org", "International Society of Biomechanics"),
)

PAGES = 2          # web pages read for one answer
PAGE_CHARS = 1500  # text kept from each page


def science_question(text):
    """True for a biology, anatomy or biomechanics question."""
    phrase = " ".join(str(text or "").split())
    return bool(phrase and SCIENCE_RE.search(phrase))


def _source_for(url):
    """Trust rank and short name for the host of a web address."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    for rank, (domain, name) in enumerate(TRUSTED_SOURCES):
        if host == domain or host.endswith("." + domain):
            return rank, name
    if host.startswith("www."):
        host = host[4:]
    return len(TRUSTED_SOURCES), host or "web"


def _wiki_reference(query):
    """Wikipedia pages for a query. Used when the search page fails."""
    api = ("https://en.wikipedia.org/w/api.php?action=query&list=search"
           "&format=json&srlimit=%d&srsearch=%s"
           % (max(3, PAGES * 2), urllib.parse.quote_plus(query)))
    try:
        req = urllib.request.Request(api, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, ValueError):
        return []
    notes = []
    for item in (data.get("query") or {}).get("search") or []:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        summary = ("https://en.wikipedia.org/api/rest_v1/page/summary/"
                   + urllib.parse.quote(title.replace(" ", "_"), safe=""))
        try:
            req = urllib.request.Request(
                summary, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as resp:
                page = json.loads(resp.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError):
            continue
        extract = " ".join(str(page.get("extract") or "").split())
        if not extract:
            continue
        url = (((page.get("content_urls") or {}).get("desktop") or {})
               .get("page") or summary)
        notes.append({"title": page.get("title") or title, "url": url,
                      "source": "Wikipedia", "snippet": extract[:300],
                      "text": extract[:PAGE_CHARS]})
        if len(notes) >= PAGES:
            break
    return notes


def _blocked_page(title, text):
    """True for a bot check or error page, not the real page."""
    low = (str(title or "") + " " + str(text or "")[:400]).lower()
    return any(mark in low for mark in (
        "checking your browser", "just a moment", "captcha",
        "verify you are human", "access denied", "403 forbidden",
        "enable javascript"))


def web_reference(query):
    """Trusted web pages for a biology, anatomy or biomechanics question."""
    words = " ".join(str(query or "").split())
    if not words:
        raise ActionError("There is nothing to look up.")
    try:
        hits = web_search(words, count=8)
    except ActionError:
        hits = []
    ranked = []
    for index, (title, link, snippet) in enumerate(hits):
        rank, source = _source_for(link)
        ranked.append((rank, index, title, link, snippet, source))
    ranked.sort(key=lambda item: (item[0], item[1]))
    notes = []
    for _rank, _index, title, link, snippet, source in ranked:
        if len(notes) >= PAGES:
            break
        if _blocked_page(title, ""):
            continue
        kept_title, text = title, ""
        try:
            page_title, text = page_text(link, limit=PAGE_CHARS)
            if _blocked_page(page_title, text):
                text = ""
            elif page_title:
                kept_title = page_title
        except ActionError:
            text = ""
        if not text and not snippet:
            continue
        notes.append({"title": kept_title, "url": link, "source": source,
                      "snippet": snippet, "text": text})
    if not notes:
        notes = _wiki_reference(words)
    if not notes:
        raise ActionError("I cannot reach the web right now.")
    return notes


def reference_context(notes):
    """Short numbered web notes for the model, with the source of each."""
    blocks = []
    for number, note in enumerate(notes, 1):
        body = " ".join(str(note.get("text") or note.get("snippet") or "").split())
        blocks.append("[%d] %s (%s)\n%s" % (
            number, note.get("title") or "Web page",
            note.get("source") or "web", body))
    return "\n\n".join(blocks)


def cite_source(text, source):
    """Add the source name when the answer does not name it."""
    body = str(text or "").strip()
    source = str(source or "").strip()
    if not body or not source:
        return body
    if re.search(r"\bsource\s*:", body, re.I) or source.lower() in body.lower():
        return body
    return body + " Source: " + source + "."


def _feed_titles(url):
    """First headlines from one RSS or Atom feed."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Halsey"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        root = ET.fromstring(resp.read())
    nodes = list(root.iter("item")) + list(root.iter(ATOM + "entry"))
    titles = []
    for node in nodes[:HEADLINES]:
        tag = node.find("title")
        if tag is None:
            tag = node.find(ATOM + "title")
        title = _plain_title(tag.text or "") if tag is not None else ""
        if title:
            titles.append(title)
    return titles


def news(kind="ai"):
    """Three fresh headlines, each with its source name."""
    cached = NEWS_CACHE.get(kind)
    if cached and time.time() - cached[0] < NEWS_TTL:
        return cached[1]
    rows = []
    for source, url in FEEDS[kind]:
        try:
            rows.append([(source, title) for title in _feed_titles(url)])
        except Exception:
            continue
    if not rows:
        raise ActionError("I cannot reach the news feeds right now.")
    picked = [row[i] for i in range(HEADLINES) for row in rows if i < len(row)]
    lines = [f"From {source}: {title}." for source, title in picked[:HEADLINES]]
    NEWS_CACHE[kind] = (time.time(), lines)
    return lines


# -- light security -----------------------------------------------------
# Read-only checks. Halsey looks and tells the owner. She changes nothing
# and sends nothing to another computer.

SECURITY_SCRIPT = (
    "$d = Get-MpComputerStatus -ErrorAction SilentlyContinue\n"
    "if ($d) { Write-Output ('defender=' + [int]$d.RealTimeProtectionEnabled) }\n"
    "else { Write-Output 'defender=unknown' }\n"
    "$off = @(Get-NetFirewallProfile -ErrorAction SilentlyContinue | "
    "Where-Object { -not $_.Enabled } | ForEach-Object { $_.Name })\n"
    "Write-Output ('firewall_off=' + ($off -join ','))\n"
    "$open = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
    "Select-Object -ExpandProperty LocalPort -Unique)\n"
    "Write-Output ('ports=' + ($open -join ','))\n"
    "Write-Output 'done'\n"
)

RISKY_PORTS = {21: "file transfer", 23: "telnet", 445: "file sharing",
               1433: "a database", 3306: "a database", 3389: "remote desktop",
               5432: "a database", 5900: "screen sharing",
               8080: "a web server", 27017: "a database"}


def security_check():
    """Lines about Defender, the firewall and the open doors of this PC."""
    out = _ps(SECURITY_SCRIPT, timeout=90)
    data = {}
    for line in out.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip()
    lines = []
    defender = data.get("defender", "unknown")
    if defender == "1":
        lines.append("Windows Defender is on.")
    elif defender == "0":
        lines.append("Windows Defender is off, so turn it back on.")
    else:
        lines.append("I cannot read the Defender state on this PC.")
    off = [name for name in data.get("firewall_off", "").split(",") if name]
    if off:
        lines.append("The firewall is off for the " + ", ".join(off)
                     + " network.")
    else:
        lines.append("The firewall is on for every network.")
    ports = [int(word) for word in data.get("ports", "").split(",")
             if word.strip().isdigit()]
    names = []
    for port in sorted({p for p in ports if p in RISKY_PORTS}):
        if RISKY_PORTS[port] not in names:
            names.append(RISKY_PORTS[port])
    if names:
        lines.append("These services answer from the network: "
                     + ", ".join(names) + ".")
    else:
        lines.append("No remote desktop, file sharing or telnet service "
                     "answers from the network.")
    return lines


REDIRECT_HOSTS = ("bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly",
                  "is.gd", "cutt.ly", "shorturl.at")
RISKY_TLD = {"zip", "mov", "tk", "ml", "ga", "cf", "gq", "top", "click",
             "link", "work", "support", "rest", "buzz", "icu", "monster",
             "cam", "sbs", "quest"}
DANGER_END = (".exe", ".scr", ".msi", ".bat", ".cmd", ".js", ".vbs",
              ".jar", ".iso", ".zip", ".rar")
BRAND_NAMES = ("paypal", "microsoft", "apple", "google", "amazon", "netflix",
               "steam", "coinbase", "binance", "dhl", "fedex", "outlook",
               "instagram", "facebook", "whatsapp", "icloud", "office")


def _url_parts(url):
    """Host, port and the full address for a spoken link. Raises if bad."""
    raw = str(url or "").strip().strip("<>\"'")
    if not raw:
        raise ActionError("Tell me the link to check.")
    guess = raw if re.match(r"^https?://", raw, re.I) else "https://" + raw
    parts = urllib.parse.urlparse(guess)
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or "." not in host:
        raise ActionError("That is not a link I can check.")
    port = parts.port or 443
    return raw, guess, parts, host, port


def link_check(url):
    """Red flags in a link: (verdict, findings). No page is opened."""
    raw, guess, parts, host, _port = _url_parts(url)
    findings = []
    if re.match(r"^http://", raw, re.I):
        findings.append("it does not use a locked connection")
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
        findings.append("it uses a number address instead of a name")
    if "xn--" in host:
        findings.append("its name uses lookalike letters")
    if "@" in parts.netloc:
        findings.append("it hides the real address before the at sign")
    labels = host.split(".")
    if len(labels) > 4:
        findings.append("its name has too many parts")
    if host.count("-") >= 3:
        findings.append("its name has many dashes")
    if any(host == name or host.endswith("." + name)
           for name in REDIRECT_HOSTS):
        findings.append("it is a short link that hides the real page")
    if labels[-1] in RISKY_TLD:
        findings.append("its ending is often used by bad pages")
    for brand in BRAND_NAMES:
        if brand in host and not re.search(
                r"(?:^|\.)" + brand + r"\.(?:com|net|org|co\.uk)$", host):
            findings.append("it uses the name " + brand
                            + " but it is not the real site")
            break
    path = (parts.path or "").lower()
    if path.endswith(DANGER_END):
        findings.append("it points to a file that can run on your PC")
    if re.search(r"/(?:login|verify|secure|account|update|confirm|billing)", path):
        findings.append("it asks you to log in or confirm something")
    if len(guess) > 120:
        findings.append("the address is very long")
    if not findings:
        return "looks safe", []
    return ("looks dangerous" if len(findings) >= 3
            else "is probably not safe"), findings


CERT_REASONS = (
    ("local issuer", "this PC does not know the company that issued it"),
    ("expired", "it has expired"),
    ("hostname mismatch", "it is made for a different name"),
    ("self signed", "it is self signed"),
    ("self-signed", "it is self signed"),
    ("not yet valid", "it is not valid yet"),
    ("revoked", "the issuer has withdrawn it"),
)


def site_cert(url, timeout=12):
    """One line about the lock of a site: the certificate and its end."""
    _raw, _guess, _parts, host, port = _url_parts(url)
    context = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
    except ssl.SSLCertVerificationError as exc:
        reason = str(getattr(exc, "verify_message", "") or "").lower()
        said = "it does not check out"
        for needle, words in CERT_REASONS:
            if needle in reason:
                said = words
                break
        raise ActionError("The certificate for " + host + " is not trusted "
                          "here: " + said + ". I would not type anything "
                          "there.")
    except (ssl.SSLError, OSError):
        raise ActionError("I cannot make a safe connection to " + host + ".")
    who = ""
    for group in cert.get("issuer", ()):
        for key, value in group:
            if key == "organizationName":
                who = value
    try:
        left = int((ssl.cert_time_to_seconds(cert.get("notAfter"))
                    - time.time()) // 86400)
    except (TypeError, ValueError):
        left = None
    note = "The certificate for " + host + " is good"
    if who:
        note += " and comes from " + who
    if left is None:
        return note + "."
    return note + ". It ends in " + str(left) + " days."


# -- control ------------------------------------------------------------
def _app_words(name):
    """Spoken app name with only the extra words removed."""
    words = " ".join(str(name or "").strip().lower().split())
    words = words.strip(" .!?\"'")
    words = re.sub(r"^(?:the|my)\s+", "", words)
    words = re.sub(r"\s+(?:app|application|program|shortcut)$", "", words)
    return words.strip()


def _app_key(name):
    """Plain key for matching a spoken app name."""
    return re.sub(r"[^a-z0-9+#]+", " ", _app_words(name)).strip()


def _installed_apps():
    """Apps listed in the Windows Start menu, with a short cache."""
    if os.name != "nt":
        return []
    now = time.time()
    age = now - APP_CACHE["at"]
    if APP_CACHE["at"] and age < (30 if APP_CACHE["failed"]
                                   else APP_CACHE_SECONDS):
        return APP_CACHE["items"]
    items = []
    try:
        out = _ps("Get-StartApps | ForEach-Object { $_.Name + [char]9 "
                  "+ $_.AppID }\n", timeout=25)
    except ActionError:
        out = ""
    for line in out.splitlines():
        if "\t" not in line:
            continue
        name, appid = line.split("\t", 1)
        name = " ".join(name.split())
        appid = appid.strip()
        key = _app_key(name)
        if name and appid and key:
            items.append({"name": name, "key": key, "appid": appid})
    if not items:
        # Fallback for a PC where Get-StartApps is not there.
        roots = []
        for env_name, parts in (
            ("APPDATA", ("Microsoft", "Windows", "Start Menu", "Programs")),
            ("ProgramData", ("Microsoft", "Windows", "Start Menu", "Programs")),
        ):
            root = os.environ.get(env_name)
            if root:
                roots.append(Path(root).joinpath(*parts))
        seen = set()
        for root in roots:
            if not root.is_dir():
                continue
            try:
                for path in root.rglob("*"):
                    if path.suffix.lower() not in (".lnk", ".url", ".appref-ms"):
                        continue
                    name = path.stem.strip()
                    if re.search(r"\b(?:uninstall|remove|help|readme|website|"
                                 r"manual|release notes)\b", name, re.I):
                        continue
                    key = _app_key(name)
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    items.append({"name": name, "key": key, "path": str(path)})
            except OSError:
                continue
    APP_CACHE.update({"at": now, "items": items, "failed": not items})
    return items


def _find_installed(key):
    """The Start menu entry for a spoken app name, or None."""
    by_key = {}
    for item in _installed_apps():
        by_key.setdefault(item["key"], item)
    names = [key] + list(APP_ALIASES.get(key, ()))
    for wanted in names:
        found = by_key.get(_app_key(wanted))
        if found:
            return found
    return None


def has_app(name):
    """True when the name points to a program we can start on this PC."""
    simple = _app_words(name)
    key = _app_key(name)
    if not simple:
        return False
    if simple in APPS or key in APPS:
        return True
    return _find_installed(key) is not None


def open_app(name):
    """Start a built-in program or an app listed in the Start menu."""
    simple = _app_words(name)
    key = _app_key(name)
    if not simple:
        raise ActionError("Tell me which app to open.")
    target = APPS.get(simple) or APPS.get(key)
    if target:
        _ps(f"Start-Process {_quote(target)}\nWrite-Output 'ok'\n", timeout=20)
        return simple
    found = _find_installed(key)
    if found:
        if found.get("appid"):
            shell_target = "shell:AppsFolder\\" + found["appid"]
            _ps("Start-Process -FilePath 'explorer.exe' -ArgumentList "
                + _quote(shell_target) + "\nWrite-Output 'ok'\n", timeout=20)
        else:
            _ps("Start-Process -FilePath " + _quote(found["path"])
                + "\nWrite-Output 'ok'\n", timeout=20)
        return found["name"]
    shown = " ".join(str(name or "").split()).strip(" .!?")[:60]
    raise ActionError("I cannot find " + (shown or "that app")
                      + " on this PC. Say its name as it shows in the Start menu.")


# -- open an app with a folder, file or link ----------------------------
HOME_FOLDERS = {
    "downloads": "Downloads", "download": "Downloads",
    "documents": "Documents", "document": "Documents", "docs": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures", "photos": "Pictures",
    "music": "Music",
    "videos": "Videos", "video": "Videos",
    "home": "",
}
BROWSER_APPS = {"browser", "web browser", "default browser", "chrome",
                "google chrome", "edge", "microsoft edge", "firefox",
                "mozilla firefox", "brave", "brave browser", "opera",
                "vivaldi"}
APP_TITLES = {
    "files": "File Explorer", "explorer": "File Explorer",
    "file explorer": "File Explorer",
    "chrome": "Chrome", "google chrome": "Chrome",
    "edge": "Edge", "microsoft edge": "Edge",
    "notepad": "Notepad", "paint": "Paint",
    "cmd": "Command Prompt", "command prompt": "Command Prompt",
    "terminal": "Terminal", "powershell": "PowerShell",
    "code": "VS Code", "vs code": "VS Code",
    "visual studio code": "VS Code", "vscode": "VS Code",
    "calculator": "Calculator", "calc": "Calculator",
    "task manager": "Task Manager", "settings": "Settings",
    "freebuff": "Freebuff",
}


def _clean_target(text):
    """A spoken folder, file or link with filler words removed."""
    out = " ".join(str(text or "").strip().split()).strip(" .!?\"'")
    out = re.sub(r"^(?:the|my)\s+", "", out, flags=re.I)
    out = re.sub(r"^file\s+(?=\S)", "", out, flags=re.I)
    return out.strip()


def _is_path_like(text):
    return bool(re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|~[\\/]|\.{1,2}[\\/])", text))


def _known_folder(name):
    low = " ".join(str(name or "").lower().split())
    low = re.sub(r"^(?:folder|directory)\s+", "", low)
    low = re.sub(r"\s+(?:folder|directory)$", "", low).strip()
    if low not in HOME_FOLDERS:
        return None
    sub = HOME_FOLDERS[low]
    home = Path.home()
    tries = [home / sub, home / "OneDrive" / sub] if sub else [home]
    for path in tries:
        if path.is_dir():
            return path
    return None


def _common_folders():
    home = Path.home()
    found = []
    for sub in ("Desktop", "Documents", "Downloads", "Pictures",
                "Music", "Videos"):
        for base in (home, home / "OneDrive"):
            path = base / sub
            if path.is_dir() and path not in found:
                found.append(path)
    return found


def _find_file(name):
    for root in _common_folders():
        path = root / name
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def resolve_target(text):
    """Read a spoken folder, file or link as (kind, value)."""
    raw = _clean_target(text)
    if not raw:
        raise ActionError("Tell me what to open.")
    if re.match(r"^https?://", raw, re.I):
        return "link", raw
    folder = _known_folder(raw)
    if folder is not None:
        return "folder", str(folder)
    if _is_path_like(raw):
        path = Path(os.path.expandvars(os.path.expanduser(raw)))
        if path.is_dir():
            return "folder", str(path)
        if path.is_file():
            return "file", str(path)
        raise ActionError("I cannot find " + raw + " on this PC.")
    if not re.search(r"[\\/]", raw) and "." in raw:
        path = _find_file(raw)
        if path is not None:
            return "file", str(path)
    if re.match(r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:/\S*)?$", raw):
        return "link", "https://" + raw
    if re.search(r"\b(?:folder|directory)\b", raw, re.I):
        raise ActionError("I cannot find the folder " + raw + " on this PC.")
    raise ActionError("I cannot find " + raw + ". Use a folder name, "
                      "a file path or a web address.")


def target_hint(text):
    """Say if a bare open order names a folder, file or path, else None."""
    raw = _clean_target(text)
    if not raw:
        return None
    if _known_folder(raw) is not None:
        return "folder"
    if _is_path_like(raw):
        return "path"
    if not re.search(r"[\\/]", raw) and "." in raw and _find_file(raw):
        return "file"
    return None


def open_item(text):
    """Open a folder, file or link with the normal Windows program."""
    kind, value = resolve_target(text)
    if kind == "link":
        url = open_site(value)
        shown = re.sub(r"^https?://", "", url, flags=re.I).rstrip("/")
        return "Opened " + shown + " in the browser."
    try:
        os.startfile(value)
    except OSError as exc:
        raise ActionError("I cannot open " + Path(value).name + ": "
                          + str(exc)) from exc
    if kind == "folder":
        shown = ("home" if Path(value) == Path.home()
                 else (Path(value).name or value))
        return "Opened " + shown + " in File Explorer."
    return "Opened " + (Path(value).name or value) + "."


def _find_shortcut(name, key):
    """A Start menu shortcut file for this app, or None."""
    names = {key}
    for word in (name, APP_ALIASES.get(key, ())):
        if isinstance(word, str):
            names.add(_app_key(word))
        else:
            for alias in word:
                names.add(_app_key(alias))
    names.discard("")
    for env_name in ("APPDATA", "ProgramData"):
        root = os.environ.get(env_name)
        if not root:
            continue
        folder = Path(root).joinpath("Microsoft", "Windows", "Start Menu",
                                     "Programs")
        if not folder.is_dir():
            continue
        try:
            for path in folder.rglob("*.lnk"):
                if _app_key(path.stem) in names:
                    return path
        except OSError:
            continue
    return None


def _shortcut_target(path):
    """The program a shortcut starts, or "" for a packaged app."""
    try:
        out = _ps("$w = New-Object -ComObject WScript.Shell\n"
                  "$s = $w.CreateShortcut(" + _quote(str(path)) + ")\n"
                  "Write-Output $s.TargetPath\n", timeout=20)
    except ActionError:
        return ""
    exe = out.strip().strip('"')
    return exe if exe and Path(exe).is_file() else ""


def _app_target(name):
    """Program and short label to start an app with an argument."""
    simple = _app_words(name)
    key = _app_key(name)
    target = APPS.get(simple) or APPS.get(key)
    if target:
        low = target.lower()
        if low.startswith(("ms-", "shell:")) or low.endswith(".lnk"):
            raise ActionError("I cannot put something in " + simple + ".")
        label = APP_TITLES.get(simple) or APP_TITLES.get(key) or simple.title()
        return label, target
    found = _find_installed(key)
    if found:
        shortcut = _find_shortcut(found["name"], key)
        exe = _shortcut_target(shortcut) if shortcut else ""
        if exe:
            return found["name"], exe
        raise ActionError("I can open " + found["name"] + ", but I cannot "
                          "put something in it. Try File Explorer, Chrome, "
                          "Edge or Notepad.")
    shown = " ".join(str(name or "").split()).strip(" .!?")[:60]
    raise ActionError("I cannot find " + (shown or "that app")
                      + " on this PC. Say its name as it shows in the Start menu.")


def open_with(name, target):
    """Open an app with a folder, file or link in it. Returns a short line."""
    simple = _app_words(name)
    if not simple:
        raise ActionError("Tell me which app to use.")
    keys = {simple.lower(), _app_key(name)}
    browser = bool(keys & BROWSER_APPS)
    raw = _clean_target(target)
    try:
        kind, value = resolve_target(target)
    except ActionError:
        if browser and re.match(r"^[A-Za-z0-9-]+$", raw):
            kind, value = "link", "https://" + raw.lower() + ".com"
        else:
            raise
    if kind == "link" and not browser:
        raise ActionError("I can open a link in Chrome or Edge.")
    label, program = _app_target(name)
    arg = _quote('"' + value.replace('"', '') + '"')
    _ps("Start-Process -FilePath " + _quote(program)
        + " -ArgumentList " + arg + "\nWrite-Output 'ok'\n", timeout=20)
    if kind == "link":
        shown = re.sub(r"^https?://", "", value, flags=re.I).rstrip("/")
    else:
        shown = Path(value).name or value
    return "Opened " + shown + " in " + label + "."


# -- open windows -------------------------------------------------------
WINDOW_HINTS = {
    "cmd": ("command prompt",),
    "command prompt": ("command prompt",),
    "terminal": ("terminal", "command prompt"),
    "explorer": ("file explorer",),
    "files": ("file explorer",),
    "file explorer": ("file explorer",),
    "calc": ("calculator",),
    "calculator": ("calculator",),
    "code": ("visual studio code",),
    "vs code": ("visual studio code",),
    "vscode": ("visual studio code",),
    "edge": ("microsoft edge",),
    "7 zip": ("7-zip", "7 zip"),
}
OWN_TITLES = {"halsey", "cortana", "program manager"}
SW_RESTORE = 9
SW_MINIMIZE = 6
WM_CLOSE = 0x0010


def _visible_windows():
    """Visible windows with a title, in front-to-back order."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _extra):
            if user32.IsWindowVisible(hwnd):
                size = user32.GetWindowTextLengthW(hwnd)
                if size > 0:
                    buf = ctypes.create_unicode_buffer(size + 1)
                    user32.GetWindowTextW(hwnd, buf, size + 1)
                    title = " ".join(buf.value.split())
                    if title:
                        pid = wintypes.DWORD(0)
                        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        found.append({"hwnd": int(hwnd), "title": title,
                                      "pid": int(pid.value)})
            return True

        user32.EnumWindows(each, 0)
        return found
    except Exception:
        return []


def _window_candidates(name):
    """Spoken app name plus its aliases and window words."""
    simple = _app_words(name)
    key = _app_key(name)
    words = [simple, key]
    for lookup in (simple, key):
        words.extend(APP_ALIASES.get(lookup, ()))
        words.extend(WINDOW_HINTS.get(lookup, ()))
    out = []
    for word in words:
        word = " ".join(str(word or "").lower().split())
        if word and word not in out:
            out.append(word)
    return out


def _window_score(title, candidates):
    """Lower is a better name match for a window title. None is no match."""
    low = title.lower()
    best = None
    for cand in candidates:
        if low == cand:
            score = 0
        elif (low.startswith(cand + " ") or low.endswith(" - " + cand)
              or low.startswith(cand + " - ")):
            score = 4
        elif re.search(r"(?<![a-z0-9_])" + re.escape(cand)
                       + r"(?![a-z0-9_])", low):
            score = 8
        else:
            score = None
            for word in re.findall(r"[a-z0-9+#]+", cand):
                if len(word) < 3:
                    continue
                if re.search(r"(?<![a-z0-9_])" + re.escape(word)
                             + r"(?![a-z0-9_])", low):
                    score = 20
                    break
        if score is not None and (best is None or score < best):
            best = score
    return best


def _find_window(name):
    """The open window for a spoken app name, or None."""
    candidates = _window_candidates(name)
    if not candidates:
        return None
    best, best_score = None, None
    for item in _visible_windows():
        if item["title"].lower() in OWN_TITLES:
            continue
        score = _window_score(item["title"], candidates)
        if score is not None and (best_score is None or score < best_score):
            best, best_score = item, score
    return best


def _no_window(name):
    shown = " ".join(str(name or "").split()).strip(" .!?")[:60]
    return ActionError("I do not see " + (shown or "that app")
                       + " open on this PC.")


def _win32():
    """Windows calls to move, hide or close one window."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.AttachThreadInput.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    return user32, kernel32


def switch_app(name):
    """Bring the open window for this app to the front. Returns its title."""
    found = _find_window(name)
    if not found:
        raise _no_window(name)
    if os.name != "nt":
        raise ActionError("This needs Windows.")
    user32, kernel32 = _win32()
    hwnd = found["hwnd"]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    front = user32.GetForegroundWindow()
    current = kernel32.GetCurrentThreadId()
    owner = user32.GetWindowThreadProcessId(front, None) if front else 0
    attached = False
    if owner and owner != current:
        attached = bool(user32.AttachThreadInput(current, owner, True))
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if attached:
        user32.AttachThreadInput(current, owner, False)
    return found["title"]


def minimise_app(name):
    """Minimise the open window for this app. Returns its title."""
    found = _find_window(name)
    if not found:
        raise _no_window(name)
    if os.name != "nt":
        raise ActionError("This needs Windows.")
    user32, _kernel32 = _win32()
    user32.ShowWindow(found["hwnd"], SW_MINIMIZE)
    return found["title"]


def close_app(name):
    """Ask the open window for this app to close, as its X button does."""
    found = _find_window(name)
    if not found:
        raise _no_window(name)
    if os.name != "nt":
        raise ActionError("This needs Windows.")
    user32, _kernel32 = _win32()
    if not user32.PostMessageW(found["hwnd"], WM_CLOSE, 0, 0):
        raise ActionError("I cannot ask " + found["title"] + " to close.")
    return found["title"]


FREEBUFF_SCRIPT = (
    "Start-Process %(exe)s\n"
    "Start-Sleep -Seconds 8\n"
    "Add-Type -AssemblyName System.Windows.Forms\n"
    "$text = %(task)s\n"
    "$copied = $false\n"
    "for ($i = 0; $i -lt 10 -and -not $copied; $i++) {\n"
    "  try { [System.Windows.Forms.Clipboard]::SetText($text); $copied = $true }\n"
    "  catch { Start-Sleep -Milliseconds 300 }\n"
    "}\n"
    "Write-Output ('copied=' + $copied)\n")


def use_freebuff(task):
    """Open Freebuff so its ads show, and copy the task for its chat box.

    No keys are sent. This process cannot see which window is active,
    so a paste could land in another app.
    """
    task = str(task or "").strip()
    if not task:
        raise ActionError("Tell me the task for Freebuff.")
    if not FREEBUFF.exists():
        raise ActionError("Freebuff is not installed on this PC.")
    out = _ps(FREEBUFF_SCRIPT % {"exe": _quote(str(FREEBUFF)),
                                 "task": _quote(task)}, timeout=60)
    if "copied=True" in out:
        return ("Freebuff is open with its ads. Your task is on the clipboard. "
                "Click the chat box and press Control V.")
    return ("Freebuff is open with its ads. I could not copy your task, "
            "so please type it into Freebuff yourself.")


def open_site(url):
    """Open one web address in Chrome or Edge, else the default browser.

    os.startfile used the default browser (Edge on this PC), while the owner
    uses Chrome. Start the Chrome program with the address, so the window
    really opens in the browser the owner knows.
    """
    url = str(url or "").strip().rstrip(".!?")
    if not url:
        raise ActionError("There is no address to open.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    if not re.match(r"^https?://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(/\S*)?$", url):
        raise ActionError("That is not a web address.")
    program = _browser_path()
    if program:
        try:
            proc = subprocess.Popen([program, url],
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        except OSError:
            proc = None
        if proc is not None:
            # A new window stays open (None). A window handed to a browser
            # that is already running makes this small program exit with 0.
            time.sleep(0.8)
            if proc.poll() in (None, 0):
                return url
    try:
        os.startfile(url)
    except OSError as exc:
        raise ActionError(f"I cannot open the browser: {exc}") from exc
    return url


def search_url(query):
    """Make a Google search address from the words."""
    words = str(query or "").strip()
    if not words:
        raise ActionError("There is nothing to search for.")
    return ("https://www.google.com/search?q="
            + urllib.parse.quote_plus(words))


def type_text(text, window=None):
    """Type the text into the front window, or into a named window."""
    text = str(text or "")
    if not text:
        raise ActionError("There is nothing to type.")
    escaped = "".join("{" + ch + "}" if ch in "+^%~(){}[]" else ch
                      for ch in text)
    script = [
        "Add-Type -AssemblyName System.Windows.Forms",
        "Add-Type -AssemblyName System.Drawing",
    ]
    if window:
        script += [
            "$w = New-Object -ComObject WScript.Shell",
            f"$ok = $w.AppActivate({_quote(window)})",
            "if (-not $ok) { Write-Error 'That window is not open.'; exit 1 }",
            "Start-Sleep -Milliseconds 500",
        ]
    script += [
        f"[System.Windows.Forms.SendKeys]::SendWait({_quote(escaped)})",
        "Write-Output 'ok'",
    ]
    _ps("\n".join(script) + "\n", timeout=30)
    return len(text)


def press_keys(keys, window=None):
    """Press a key or a combination, for example 'enter' or 'ctrl+s'."""
    key = str(keys or "").strip().lower()
    send = KEYS.get(key)
    if send is None:
        if key.startswith("{") and key.endswith("}"):
            send = keys
        else:
            raise ActionError("I do not know that key: " + key)
    script = ["Add-Type -AssemblyName System.Windows.Forms"]
    if window:
        script += [
            "$w = New-Object -ComObject WScript.Shell",
            f"$ok = $w.AppActivate({_quote(window)})",
            "if (-not $ok) { Write-Error 'That window is not open.'; exit 1 }",
            "Start-Sleep -Milliseconds 500",
        ]
    script += [
        f"[System.Windows.Forms.SendKeys]::SendWait({_quote(send)})",
        "Write-Output 'ok'",
    ]
    _ps("\n".join(script) + "\n", timeout=30)
    return key


MOUSE = (
    "Add-Type @\"\n"
    "using System;\n"
    "using System.Runtime.InteropServices;\n"
    "public class M {\n"
    "  [DllImport(\"user32.dll\")] public static extern bool SetCursorPos(int x, int y);\n"
    "  [DllImport(\"user32.dll\")] public static extern void mouse_event(uint f, int x, int y, int d, int e);\n"
    "  [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h);\n"
    "}\n"
    "\"@\n"
)

BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010),
           "middle": (0x0020, 0x0040)}


def click_at(x, y, button="left", clicks=1):
    """Move the mouse to the point and click the button."""
    try:
        x, y = int(x), int(y)
        clicks = max(1, min(3, int(clicks)))
    except (TypeError, ValueError):
        raise ActionError("I need a screen point, like 400 300.")
    down, up = BUTTONS.get(str(button).lower(), BUTTONS["left"])
    script = [MOUSE, f"[M]::SetCursorPos({x}, {y}) | Out-Null",
              "Start-Sleep -Milliseconds 120"]
    for _press in range(clicks):
        script += [f"[M]::mouse_event({hex(down)}, 0, 0, 0, 0)",
                   f"[M]::mouse_event({hex(up)}, 0, 0, 0, 0)",
                   "Start-Sleep -Milliseconds 80"]
    script.append("Write-Output 'ok'")
    _ps("\n".join(script) + "\n", timeout=20)
    return x, y


def scroll(lines=3, x=None, y=None):
    """Turn the mouse wheel. Positive lines go down, negative go up."""
    try:
        lines = int(lines)
    except (TypeError, ValueError):
        raise ActionError("Tell me how far to scroll.")
    lines = max(-30, min(30, lines))
    if lines == 0:
        raise ActionError("Tell me how far to scroll.")
    script = [MOUSE]
    if x is not None and y is not None:
        script += [f"[M]::SetCursorPos({int(x)}, {int(y)}) | Out-Null",
                   "Start-Sleep -Milliseconds 100"]
    # A wheel step away from the user is positive, so down is negative.
    delta = -120 if lines > 0 else 120
    script.append(f"for ($i = 0; $i -lt {abs(lines)}; $i++) {{")
    script.append(f"  [M]::mouse_event(0x0800, 0, 0, {delta}, 0)")
    script.append("  Start-Sleep -Milliseconds 40")
    script.append("}")
    script.append("Write-Output 'ok'")
    _ps("\n".join(script) + "\n", timeout=30)
    return lines


# Windows UI Automation: read the buttons and menus of the open windows.
UIA = (
    "Add-Type -AssemblyName UIAutomationClient\n"
    "Add-Type -AssemblyName UIAutomationTypes\n"
    + MOUSE +
    "$scope = [System.Windows.Automation.AutomationElement]::RootElement\n"
    "%(window)s"
    "$want = %(name)s\n"
    "$all = $scope.FindAll([System.Windows.Automation.TreeScope]::Descendants, "
    "[System.Windows.Automation.Condition]::TrueCondition)\n"
    "# A button beats a pane with the same name. Exact beats partial.\n"
    "$rank = @{ 'Button' = 0; 'MenuItem' = 0; 'TabItem' = 0; 'Hyperlink' = 0;\n"
    "           'RadioButton' = 0; 'CheckBox' = 0; 'ListItem' = 1;\n"
    "           'TreeItem' = 1; 'Edit' = 1; 'ComboBox' = 2 }\n"
    "$hit = $null\n"
    "$best = 9999\n"
    "foreach ($e in $all) {\n"
    "  if (-not $e.Current.Name) { continue }\n"
    "  if ($e.Current.IsOffscreen) { continue }\n"
    "  if (-not $e.Current.IsEnabled) { continue }\n"
    "  $score = 0\n"
    "  if ($e.Current.Name -eq $want) { $score = 0 }\n"
    "  elseif ($e.Current.Name.ToLower().Contains($want.ToLower())) { $score = 20 }\n"
    "  else { continue }\n"
    "  $kind = $e.Current.ControlType.ProgrammaticName -replace 'ControlType.', ''\n"
    "  if ($rank.ContainsKey($kind)) { $score += $rank[$kind] } else { $score += 5 }\n"
    "  if ($score -lt $best) { $best = $score; $hit = $e }\n"
    "}\n"
    "if (-not $hit) { Write-Output 'notfound'; exit 0 }\n"
    "# Bring the window of the control to the front. A mouse click hits\n"
    "# whatever is on top, so the target must be on top first.\n"
    "$top = $hit\n"
    "$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker\n"
    "while ($true) {\n"
    "  $parent = $walker.GetParent($top)\n"
    "  if (-not $parent) { break }\n"
    "  if ($parent -eq "
    "[System.Windows.Automation.AutomationElement]::RootElement) { break }\n"
    "  $top = $parent\n"
    "}\n"
    "$hwnd = $top.Current.NativeWindowHandle\n"
    "if ($hwnd -ne 0) { [M]::SetForegroundWindow([IntPtr]$hwnd) | Out-Null }\n"
    "try { $top.SetFocus() } catch { }\n"
    "Start-Sleep -Milliseconds 250\n"
    "$r = $hit.Current.BoundingRectangle\n"
    "if ($r.IsEmpty -or $r.Width -le 0 -or $r.Height -le 0) "
    "{ Write-Output 'notfound'; exit 0 }\n"
    "$x = [int]($r.X + $r.Width / 2)\n"
    "$y = [int]($r.Y + $r.Height / 2)\n"
    "%(press)s"
    "$label = ($hit.Current.Name -replace '\\|', ' ')\n"
    "$kind = $hit.Current.ControlType.ProgrammaticName -replace 'ControlType.', ''\n"
    "Write-Output ('ok|' + $label + '|' + $kind + '|' + $x + '|' + $y)\n"
)


def _uia(name, window=None, button="left", clicks=1):
    """Find one named control. Clicks it when clicks is more than 0."""
    name = " ".join(str(name or "").split()).strip(" .!?")
    if len(name) > 1 and name[0] == name[-1] and name[0] in "\"'":
        name = name[1:-1].strip()
    if not name:
        raise ActionError("Tell me the name of the thing on the screen.")
    where = ""
    if window:
        where = (
            "$owner = Get-Process | Where-Object { $_.MainWindowTitle -like "
            "%(title)s } | Select-Object -First 1\n"
            "if (-not $owner) { Write-Error 'That window is not open.'; exit 1 }\n"
            "$cond = New-Object System.Windows.Automation.PropertyCondition("
            "[System.Windows.Automation.AutomationElement]::ProcessIdProperty, "
            "$owner.Id)\n"
            "$scope = "
            "[System.Windows.Automation.AutomationElement]::RootElement"
            ".FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)\n"
            "if (-not $scope) { Write-Error 'That window is not open.'; exit 1 }\n"
        ) % {"title": _quote("*" + str(window) + "*")}
    press = ""
    if clicks > 0:
        down, up = BUTTONS.get(str(button).lower(), BUTTONS["left"])
        press = (f"[M]::SetCursorPos($x, $y) | Out-Null\n"
                 "Start-Sleep -Milliseconds 150\n")
        for _press in range(max(1, min(3, int(clicks)))):
            press += (f"[M]::mouse_event({hex(down)}, 0, 0, 0, 0)\n"
                      f"[M]::mouse_event({hex(up)}, 0, 0, 0, 0)\n"
                      "Start-Sleep -Milliseconds 80\n")
    out = _ps(UIA % {"window": where, "name": _quote(name),
                     "press": press}, timeout=40)
    if not out.startswith("ok|"):
        raise ActionError('I cannot find "' + name + '" on the screen.')
    parts = out.split("|")
    if len(parts) < 5:
        raise ActionError('I cannot find "' + name + '" on the screen.')
    return parts[1], parts[2], int(parts[3]), int(parts[4])


def find_control(name, window=None):
    """Name, kind and point of a control on the screen. No click."""
    return _uia(name, window=window, clicks=0)


def click_control(name, window=None, button="left", clicks=1):
    """Click the control with this name. Returns the name it clicked."""
    label, _kind, _x, _y = _uia(name, window=window, button=button,
                                clicks=max(1, int(clicks)))
    return label
