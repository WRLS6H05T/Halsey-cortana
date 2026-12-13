"""Drive an Android tablet from this PC with the Android debug bridge.

The tablet sits on the same Wi-Fi and has wireless debugging on. Nothing is
installed on the tablet. All the work runs on the PC.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

PORT = 5555
TIMEOUT = 20


class TabletError(RuntimeError):
    """A tablet problem the owner can act on."""


def adb_path():
    """The adb program: from the setting, the Android folder, or the PATH."""
    want = os.environ.get("CORTANA_ADB")
    if want:
        return want
    local = os.environ.get("LOCALAPPDATA") or ""
    found = Path(local) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    if found.is_file():
        return str(found)
    return shutil.which("adb") or "adb"


def run(*args, timeout=TIMEOUT):
    """Run one adb order and return its text."""
    cmd = [adb_path()] + [str(a) for a in args]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
    except FileNotFoundError as exc:
        raise TabletError("adb is not on this PC. Add the Android platform "
                          "tools, or set CORTANA_ADB.") from exc
    except subprocess.TimeoutExpired as exc:
        raise TabletError("The tablet did not answer in time.") from exc
    if done.returncode != 0:
        msg = (done.stderr or done.stdout).strip()
        raise TabletError(msg or "adb failed.")
    return (done.stdout or "").strip()


def connect(host, port=PORT):
    """Join the tablet by Wi-Fi. host is an IP address or ip:port."""
    host = str(host).strip()
    if ":" not in host:
        host = "%s:%d" % (host, port)
    text = run("connect", host)
    if "connected" not in text.lower():
        raise TabletError(text or "The tablet said no.")
    return host


def devices():
    """The serials of the tablets that are ready."""
    out = []
    for line in run("devices").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            out.append(parts[0])
    return out


def pick():
    """One ready tablet, or a clear error."""
    found = devices()
    if not found:
        raise TabletError("The tablet is not connected. Say: connect 192.168.1.50")
    return found[0]


def shell(*args):
    """Run one shell order on the tablet."""
    return run("-s", pick(), "shell", *args)


def tap(x, y):
    """Touch one spot on the screen."""
    shell("input", "tap", int(x), int(y))


def swipe(x1, y1, x2, y2, ms=300):
    """Drag from one spot to another."""
    shell("input", "swipe", int(x1), int(y1), int(x2), int(y2), int(ms))


def type_text(text):
    """Type words. A space is %s for the tablet shell."""
    words = str(text).replace(" ", "%s").replace("'", "")
    shell("input", "text", words)


def key(name):
    """Press a key: HOME, BACK, ENTER, WAKEUP, POWER."""
    shell("input", "keyevent", name)


def screen():
    """The width and height of the tablet screen, or 0, 0."""
    text = shell("wm", "size")
    for part in text.replace(":", " ").split():
        w, _, h = part.partition("x")
        if w.isdigit() and h.isdigit():
            return int(w), int(h)
    return 0, 0


def open_app(package):
    """Start a package, for example com.android.chrome."""
    run("-s", pick(), "shell", "monkey", "-p", str(package).strip(),
        "-c", "android.intent.category.LAUNCHER", "1")


def screenshot(path):
    """Save a picture of the tablet screen."""
    cmd = [adb_path(), "-s", pick(), "exec-out", "screencap", "-p"]
    try:
        done = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise TabletError("The picture took too long.") from exc
    if done.returncode != 0:
        raise TabletError(done.stderr.decode("utf-8", "replace").strip()
                          or "The picture failed.")
    Path(path).write_bytes(done.stdout)
    return path


def status():
    """One line about the tablet, for the check."""
    try:
        found = devices()
    except TabletError as exc:
        return str(exc)
    if not found:
        return "no tablet is ready"
    w, h = screen()
    return "%s ready, screen %dx%d" % (found[0], w, h)
