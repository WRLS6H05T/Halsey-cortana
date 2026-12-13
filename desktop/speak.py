"""Speak on this PC with the Windows voice.

The voice is already on the computer. There is nothing to install and
nothing goes to the cloud. The lines wait in a queue, so the window stays
awake while a line plays.
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

LIMIT = 1200  # characters; a long answer is not read to the end
DEFAULT_VOICE = "Microsoft Hazel Desktop"
FALLBACK_VOICES = ("Microsoft Zira Desktop", "Microsoft Eva Mobile")

_FENCED = re.compile(r"```.*?```", re.S)
_INLINE = re.compile(r"`([^`]*)`")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_HEAD = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+", re.M)
_EMPH = re.compile(r"(\*\*|__|\*|_)")


class VoiceError(RuntimeError):
    """A problem with the speech engine."""


def available():
    """True when Windows can speak for us."""
    return os.name == "nt" and shutil.which("powershell.exe") is not None


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def clean_text(text):
    """Turn a markdown answer into words that sound right."""
    body = str(text or "")
    body = _FENCED.sub(" Code is on the screen. ", body)
    body = _LINK.sub(r"\1", body)
    body = _HEAD.sub("", body)
    body = _BULLET.sub("", body)
    body = _INLINE.sub(r"\1", body)
    body = _EMPH.sub("", body)
    body = re.sub(r"\s+", " ", body).strip()
    if len(body) > LIMIT:
        body = body[:LIMIT] + " More is on the screen."
    return body


class Speaker:
    """A small queue that speaks in the background."""

    def __init__(self, name=None, rate=1, volume=100, enabled=True):
        self.name = (name or os.environ.get("CORTANA_VOICE")
                     or DEFAULT_VOICE).strip()
        self.rate = int(rate)
        self.volume = int(volume)
        self.enabled = bool(enabled)
        self._queue = queue.Queue()
        self._thread = None
        self._proc = None
        self._lock = threading.Lock()

    def say(self, text):
        """Speak one line. Returns False when there is nothing to say."""
        if not self.enabled or not available():
            return False
        words = clean_text(text)
        if not words:
            return False
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="cortana-voice")
            self._thread.start()
        self._queue.put(words)
        return True

    def stop(self):
        """Drop what is waiting and stop the line that is playing."""
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def close(self):
        self.stop()
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(timeout=3)
            self._thread = None

    def _loop(self):
        while True:
            words = self._queue.get()
            if words is None:
                return
            try:
                self._speak(words)
            except (OSError, subprocess.SubprocessError):
                pass

    def _speak(self, text):
        body = ["Add-Type -AssemblyName System.Speech",
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer"]
        body.append("try { $s.SelectVoice(%s) } catch {}"
                    % _ps_quote(self.name or FALLBACK_VOICES[0]))
        body += ["$s.Rate = %d" % self.rate,
                 "$s.Volume = %d" % self.volume]
        with tempfile.TemporaryDirectory(prefix="cortana-voice-") as tmp:
            words = Path(tmp) / "line.txt"
            words.write_text(text, encoding="utf-8")
            body.append("$t = [IO.File]::ReadAllText(%s, "
                        "[Text.Encoding]::UTF8)" % _ps_quote(words))
            body += ["$s.Speak($t)", "$s.Dispose()"]
            script = Path(tmp) / "speak.ps1"
            script.write_text("\n".join(body) + "\n", encoding="utf-8")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            with self._lock:
                self._proc = subprocess.Popen(
                    [shutil.which("powershell.exe") or "powershell.exe",
                     "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(script)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=flags)
            limit = 20 + int(len(text) * 0.6)
            try:
                self._proc.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
