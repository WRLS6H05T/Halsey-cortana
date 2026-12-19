#!/usr/bin/env python3
"""Voice for Forge. Speaks replies with a calm, exact voice.

The voice is the one already on the Windows computer. Nothing to install.
The default is a British female voice, close to Dr. Halsey from Halo.

    python voice.py --list                show the voices on this computer
    python voice.py --listen              record one sentence from the microphone
    python voice.py "text"                speak one line
    python voice.py --wav out.wav "text"  write a WAV file, do not play it

Settings in .env:
    FORGE_VOICE=on|off
    FORGE_VOICE_NAME=Microsoft Hazel Desktop
    FORGE_VOICE_RATE=2

Optional models on the card (used when present):
    HALSEY_WHISPER_MODEL=small.en   the Whisper model for hearing
                                    (default: base.en, the fastest)
    HALSEY_KOKORO_VOICE=bf_emma     the Kokoro voice for speaking
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# en-GB female, the closest stock Windows voice to Dr. Halsey.
DEFAULT_NAME = "Microsoft Hazel Desktop"
# Same idea, if the British voice is not installed.
FALLBACK_NAMES = ("Microsoft Zira Desktop", "Microsoft Eva Mobile")

SPEAK_LIMIT = 1400  # characters; a long answer is not read to the end


class VoiceError(RuntimeError):
    """A problem with the microphone or the speech engine."""


# -- platform -----------------------------------------------------------
def available():
    """True when this computer can speak through Windows voices."""
    return os.name == "nt" and shutil.which("powershell.exe") is not None


def powershell():
    return shutil.which("powershell.exe") or "powershell.exe"


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def _run_script(body, timeout=180):
    """Write a PowerShell script to a temp file and run it."""
    with tempfile.TemporaryDirectory(prefix="forge-voice-") as tmp:
        path = Path(tmp) / "speak.ps1"
        path.write_text(body, encoding="utf-8")
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run(
            [powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(path)],
            capture_output=True, text=True, timeout=timeout,
            creationflags=flags,
        )


# -- voices -------------------------------------------------------------
_voice_cache = None


def list_voices(refresh=False):
    """Return [{'name', 'culture', 'gender'}] for the voices on this computer."""
    global _voice_cache
    if _voice_cache is not None and not refresh:
        return _voice_cache
    if not available():
        return []
    body = (
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$s.GetInstalledVoices() | ForEach-Object {\n"
        "  $i = $_.VoiceInfo\n"
        "  \"$($i.Name)|$($i.Culture)|$($i.Gender)\"\n"
        "}\n"
    )
    try:
        done = _run_script(body, timeout=40)
    except (OSError, subprocess.SubprocessError):
        return []
    voices = []
    for line in done.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and parts[0]:
            voices.append({"name": parts[0], "culture": parts[1],
                           "gender": parts[2]})
    _voice_cache = voices
    return voices


def pick_voice(preferred=None):
    """Choose the best voice. An exact name wins, then en-GB, then female."""
    wanted = (preferred or os.environ.get("FORGE_VOICE_NAME") or "").strip()
    voices = list_voices()
    if not voices:
        return ""
    names = [v["name"] for v in voices]
    if wanted:
        for name in names:
            if name.lower() == wanted.lower():
                return name
    for name in (DEFAULT_NAME,) + FALLBACK_NAMES:
        for voice in names:
            if voice.lower() == name.lower():
                return voice
    for voice in voices:
        if voice["culture"].lower().startswith("en-gb") and \
                voice["gender"].lower() == "female":
            return voice["name"]
    for voice in voices:
        if voice["gender"].lower() == "female":
            return voice["name"]
    return names[0]


def describe():
    """One line for the doctor command."""
    if kokoro_ready():
        return f"Kokoro {KOKORO_VOICE} (from {KOKORO_DIR})"
    if not available():
        return "not available (Windows voices only)"
    voices = list_voices()
    if not voices:
        return "no voices found on this computer"
    return f"{pick_voice()} (from {len(voices)} voice(s))"


# -- microphone permission ----------------------------------------------
MIC_SETTINGS = "ms-settings:privacy-microphone"


def mic_permission():
    """Return 'allow', 'deny' or 'unknown' for microphone access."""
    if os.name != "nt":
        return "unknown"
    try:
        import winreg
    except ImportError:
        return "unknown"
    value = None
    for root, path in (
        (winreg.HKEY_CURRENT_USER,
         r"Software\Microsoft\Windows\CurrentVersion"
         r"\CapabilityAccessManager\ConsentStore\microphone"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\Microsoft\Windows\CurrentVersion"
         r"\CapabilityAccessManager\ConsentStore\microphone"),
    ):
        try:
            with winreg.OpenKey(root, path) as key:
                value, _ = winreg.QueryValueEx(key, "Value")
        except OSError:
            continue
    return str(value).strip().lower() if value else "unknown"


def open_mic_settings():
    """Open the Windows page where microphone access is allowed."""
    try:
        os.startfile(MIC_SETTINGS)
        return True
    except OSError:
        return False


# -- hearing (Whisper) --------------------------------------------------
RATE = 16000
HERE = Path(__file__).resolve().parent
MODEL_DIR = Path(os.environ.get("HALSEY_WHISPER_DIR") or (HERE / "models"))
# base.en hears one phrase in about one second. small.en and large-v3-turbo
# are slower and more accurate. Set HALSEY_WHISPER_MODEL to pick one.
DEFAULT_WHISPER = "base.en"
# Hugging Face cache folders for the models that live on the card.
WHISPER_CACHES = {
    "large-v3-turbo": ("models--mobiuslabsgmbh--faster-whisper-large-v3-turbo",
                       "models--deepdml--faster-whisper-large-v3-turbo-ct2"),
    "turbo": ("models--mobiuslabsgmbh--faster-whisper-large-v3-turbo",
              "models--deepdml--faster-whisper-large-v3-turbo-ct2"),
    "base.en": ("models--Systran--faster-whisper-base.en",),
    "small.en": ("models--Systran--faster-whisper-small.en",),
}
WHISPER_MODEL = os.environ.get("HALSEY_WHISPER_MODEL", "").strip() \
    or DEFAULT_WHISPER


def _local_whisper(name):
    """The folder of a Whisper model on this computer, or ''."""
    path = Path(name)
    if path.is_dir() and (path / "model.bin").is_file():
        return str(path)
    for cache in (name,) + WHISPER_CACHES.get(name, ()):
        folder = MODEL_DIR / cache
        if (folder / "model.bin").is_file():
            return str(folder)
        for snap in sorted(folder.glob("snapshots/*")):
            if (snap / "model.bin").is_file():
                return str(snap)
    return ""


def whisper_source():
    """The model folder when it is here; else the name to load or fetch."""
    if os.environ.get("HALSEY_WHISPER_MODEL", "").strip():
        return _local_whisper(WHISPER_MODEL) or WHISPER_MODEL
    # Fast first. A slow model makes the owner wait after every phrase.
    for name in ("base.en", "small.en", "large-v3-turbo"):
        found = _local_whisper(name)
        if found:
            return found
    return "base.en"


def _whisper_model():
    try:
        import types
        import numpy  # noqa: F401
        import sounddevice  # noqa: F401
    except ImportError as exc:
        raise VoiceError(
            "Hearing needs three packages. Run:\n"
            "  python -m pip install faster-whisper sounddevice numpy") from exc
    # faster-whisper loads PyAV for file decoding. We send it raw audio, and
    # Windows blocks the PyAV DLL here, so a small stand-in is enough.
    sys.modules.setdefault("av", types.ModuleType("av"))
    try:
        from faster_whisper import WhisperModel
        return WhisperModel(whisper_source(), device="cpu", compute_type="int8",
                            cpu_threads=max(4, min(8, os.cpu_count() or 4)),
                            num_workers=1, download_root=str(MODEL_DIR))
    except Exception as exc:
        raise VoiceError(f"The Whisper model did not load: {exc}") from exc


class Listener:
    """Keep the microphone open and turn each phrase into text.

    Records with sounddevice and hears the words with Whisper on this
    computer. No cloud, no key. Start it once and talk at any time.
    """

    def __init__(self, on_phrase=None, on_level=None, on_end=None,
                 on_drop=None):
        self.on_phrase = on_phrase or (lambda text: None)
        self.on_level = on_level
        self.on_end = on_end or (lambda: None)
        self.on_drop = on_drop or (lambda reason, level: None)
        self.min_level = float(os.environ.get("HALSEY_MIC_LEVEL", "0.010"))
        self._stop_at = 0.0
        self.recording = False
        self.muted = False  # the owner turned the microphone off
        self.is_ready = False  # the model is loaded and the mic is open
        self.model = None
        self._thread = None
        self._closing = False
        self._ready = threading.Event()
        self._error = None

    def alive(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.alive():
            return
        self._closing = False
        self._error = None
        self.is_ready = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="forge-ears")
        self._thread.start()
        self._ready.wait(timeout=90)
        if self._error:
            raise VoiceError(self._error)

    def stop_phrase(self):
        """End the phrase now, even if the speaker has not gone quiet."""
        self._stop_at = time.time()

    def stop(self):
        self._closing = True
        self.is_ready = False
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self):
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            self._error = ("Hearing needs three packages. Run:\n"
                           "  python -m pip install faster-whisper "
                           "sounddevice numpy")
            self._ready.set()
            return
        try:
            self.model = _whisper_model()
        except VoiceError as exc:
            self._error = str(exc)
            self._ready.set()
            return
        except Exception as exc:
            self._error = f"The Whisper model did not load: {exc}"
            self._ready.set()
            return
        self._ready.set()
        self._np = np

        block = int(RATE * 0.03)
        # Wait for a real pause, so a short breath does not cut a sentence.
        quiet = int(RATE * float(os.environ.get("HALSEY_END_SILENCE", "1.2")))
        limit = int(RATE * 30)
        pre = []
        frames = []
        silence = 0
        speaking = False
        floor = 0.008
        start_floor = 0.008
        hot = 0
        try:
            with sd.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                blocksize=block) as stream:
                self.is_ready = True
                off = False
                while not self._closing:
                    if self.muted != off:
                        off = self.muted
                        if off:
                            # Stop capture, so the microphone is really off,
                            # and drop the phrase that was in progress.
                            stream.stop()
                            pre, frames = [], []
                            speaking, silence, hot = False, 0, 0
                            self.recording = False
                        else:
                            stream.start()
                    if off:
                        time.sleep(0.05)
                        continue
                    data, _ = stream.read(block)
                    chunk = np.ascontiguousarray(data[:, 0])
                    level = float(np.sqrt((chunk ** 2).mean()))
                    if self.on_level is not None:
                        try:
                            self.on_level(level)
                        except Exception:
                            pass
                    if not speaking:
                        # Follow the room noise, so a fan or a hum does not
                        # look like a voice. Three loud blocks in a row are
                        # needed, so a single click does not start a phrase.
                        floor = 0.99 * floor + 0.01 * level
                        gate = max(self.min_level, floor * 1.8)
                        hot = hot + 1 if level >= gate else 0
                        pre.append(chunk)
                        if len(pre) > 20:
                            pre.pop(0)
                        if hot >= 3:
                            speaking = True
                            self.recording = True
                            # A stop click just before the voice started still
                            # counts. An old one does not.
                            if self._stop_at and time.time() - self._stop_at > 1.5:
                                self._stop_at = 0.0
                            start_floor = floor
                            frames = list(pre)
                            pre = []
                            silence = 0
                            hot = 0
                            if os.environ.get("HALSEY_DEBUG"):
                                print(f"Halsey ears: speech at {level:.3f} "
                                      f"(gate {gate:.3f})", file=sys.stderr)
                        continue
                    frames.append(chunk)
                    # End after 1.5 s under the room level at the start, so
                    # a quiet voice still counts as speech and a pause does
                    # not cut the sentence. A second click ends it at once.
                    end_gate = max(self.min_level * 1.5, start_floor * 1.6)
                    silence = silence + len(chunk) if level < end_gate else 0
                    if self._stop_at:
                        self._stop_at = 0.0
                        silence = quiet
                    size = sum(len(x) for x in frames)
                    if silence >= quiet or size >= limit:
                        audio = np.concatenate(frames)
                        frames, pre, speaking, silence = [], [], False, 0
                        self.recording = False
                        if size < int(RATE * 0.3):
                            try:
                                self.on_drop("phrase too short", self.min_level)
                            except Exception:
                                pass
                            continue
                        if os.environ.get("HALSEY_DEBUG"):
                            print(f"Halsey ears: phrase end, {len(audio) / RATE:.1f}s",
                                  file=sys.stderr)
                        try:
                            self.on_end()
                        except Exception:
                            pass
                        self._transcribe(audio)
        except Exception as exc:
            self.is_ready = False
            self._error = f"The microphone stopped: {exc}"
            if os.environ.get("HALSEY_DEBUG"):
                print(f"Halsey ears: {exc}", file=sys.stderr)

    def _transcribe(self, audio):
        debug = os.environ.get("HALSEY_DEBUG")
        np = self._np
        # Trim the quiet ends. Whisper invents words when it hears silence.
        step = int(RATE * 0.03)
        count = len(audio) // step
        margin = max(self.min_level * 1.2, 0.008)
        voiced = [i for i in range(count)
                  if float(np.sqrt((audio[i * step:(i + 1) * step] ** 2).mean()))
                  >= margin]
        if len(voiced) < 9:
            if debug:
                print("Halsey ears: too little voice, dropped", file=sys.stderr)
            try:
                self.on_drop("too little voice", self.min_level)
            except Exception:
                pass
            return
        start = max(0, voiced[0] - 6) * step
        stop = min(count, voiced[-1] + 7) * step
        audio = audio[start:stop]
        if debug:
            print(f"Halsey ears: {len(audio) / RATE:.1f}s of voice",
                  file=sys.stderr)
        try:
            segments, _info = self.model.transcribe(
                audio, language="en", beam_size=1, vad_filter=True,
                condition_on_previous_text=False, temperature=0.0,
                without_timestamps=True,
                initial_prompt="ESP-IDF, Arduino, ESP32, PCB, KiCad, GPIO, "
                               "UART, Halsey, Cortana.")
            text = " ".join(s.text.strip() for s in segments).strip()
        except Exception as exc:
            if debug:
                print(f"Halsey ears: {exc}", file=sys.stderr)
            try:
                self.on_drop("whisper failed: " + str(exc), self.min_level)
            except Exception:
                pass
            return
        if debug:
            print(f"Halsey ears: heard {text!r}", file=sys.stderr)
        if len(text) < 2:
            try:
                self.on_drop("empty words", self.min_level)
            except Exception:
                pass
            return
        try:
            self.on_phrase(text)
        except Exception:
            pass


def listen_once(timeout=15):
    """Wait for one phrase and return the words. Empty means nothing heard."""
    heard = []
    listener = Listener(on_phrase=heard.append)
    listener.start()
    try:
        end = time.time() + timeout
        while time.time() < end and not heard:
            time.sleep(0.1)
    finally:
        listener.stop()
    return heard[0] if heard else ""


# -- text for the ear ---------------------------------------------------
_FENCED = re.compile(r"```.*?```", re.S)
_INLINE = re.compile(r"`([^`]*)`")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_HEAD = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+", re.M)
_EMPH = re.compile(r"(\*\*|__|\*|_)")
_TABLE = re.compile(r"^\s*\|.*\|\s*$", re.M)


def clean_text(text):
    """Turn a markdown reply into words that sound right through a speaker."""
    body = str(text or "")
    body = _FENCED.sub(" Code is on the screen. ", body)
    body = _TABLE.sub("", body)
    body = _LINK.sub(r"\1", body)
    body = _HEAD.sub("", body)
    body = _BULLET.sub("", body)
    body = _INLINE.sub(r"\1", body)
    body = _EMPH.sub("", body)
    body = body.replace("->", " gives ").replace("=>", " gives ")
    body = re.sub(r"\s+", " ", body).strip()
    if len(body) > SPEAK_LIMIT:
        cut = body[:SPEAK_LIMIT]
        dot = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        body = (cut[:dot + 1] if dot > 200 else cut) + " More is on the screen."
    return body


def _ssml(text, pitch="-8%"):
    """Wrap the words so SAPI lowers the pitch. Halsey speaks low and level."""
    body = (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
        'xml:lang="en-US"><prosody pitch="' + str(pitch) + '">'
        + body + '</prosody></speak>'
    )


# -- Kokoro voice (on the card) -----------------------------------------
KOKORO_DIR = Path(os.environ.get("HALSEY_KOKORO_DIR")
                  or (HERE / "models" / "kokoro"))
KOKORO_VOICE = (os.environ.get("HALSEY_KOKORO_VOICE") or "bf_emma").strip()
KOKORO_LANG = (os.environ.get("HALSEY_KOKORO_LANG") or "en-gb").strip()

_kokoro_voice = None
_kokoro_lock = threading.Lock()
_kokoro_bad = False


def kokoro_files():
    """Paths of the Kokoro model and the voice list on this computer."""
    folder = Path(KOKORO_DIR)
    chosen = os.environ.get("HALSEY_KOKORO_MODEL", "").strip()
    if chosen:
        model = Path(chosen)
        if not model.is_absolute():
            model = folder / model
    else:
        # kokoro-v1.0.onnx is about 8 times faster than the int8 copy here.
        model = folder / "kokoro-v1.0.onnx"
        if not model.is_file() and (folder / "kokoro-v1.0.int8.onnx").is_file():
            model = folder / "kokoro-v1.0.int8.onnx"
    chosen = os.environ.get("HALSEY_KOKORO_VOICES", "").strip()
    voices = Path(chosen) if chosen else (folder / "voices-v1.0.bin")
    if chosen and not voices.is_absolute():
        voices = folder / voices
    return model, voices


def kokoro_ready():
    """True when the Kokoro voice files and package are here."""
    model, voices = kokoro_files()
    if not (model.is_file() and voices.is_file()):
        return False
    try:
        import kokoro_onnx  # noqa: F401
    except Exception:
        return False
    return True


def _kokoro():
    """Load the Kokoro voice once. None when it is not here."""
    global _kokoro_voice, _kokoro_bad
    with _kokoro_lock:
        if _kokoro_voice is not None:
            return _kokoro_voice
        if _kokoro_bad:
            return None
        model, voices = kokoro_files()
        if not (model.is_file() and voices.is_file()):
            return None
        try:
            from kokoro_onnx import Kokoro
            _kokoro_voice = Kokoro(str(model), str(voices))
        except Exception:
            _kokoro_bad = True
            return None
        return _kokoro_voice


def _kokoro_write(text, path):
    """Write one line of speech with Kokoro. False means try Windows."""
    kokoro = _kokoro()
    if kokoro is None:
        return False
    try:
        import wave
        import numpy as np
        try:
            speed = float(os.environ.get("HALSEY_KOKORO_SPEED", "1.0"))
        except ValueError:
            speed = 1.0
        samples, rate = kokoro.create(text, voice=KOKORO_VOICE, speed=speed,
                                      lang=KOKORO_LANG)
        body = np.asarray(samples, dtype="float32")
        try:
            volume = max(0, min(100, int(os.environ.get("FORGE_VOICE_VOLUME",
                                                       "100"))))
        except ValueError:
            volume = 100
        body = (np.clip(body * (volume / 100.0), -1.0, 1.0) * 32767)
        body = body.astype("<i2")
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(int(rate))
            wav.writeframes(body.tobytes())
        return True
    except Exception:
        return False


# -- speaking -----------------------------------------------------------
class Speaker:
    """A small queue that speaks in the background, so the app stays awake."""

    def __init__(self, name=None, rate=None, volume=None, enabled=None):
        self.name = name or os.environ.get("FORGE_VOICE_NAME") or DEFAULT_NAME
        self.rate = int(rate if rate is not None
                        else os.environ.get("FORGE_VOICE_RATE", "2"))
        self.volume = int(volume if volume is not None
                          else os.environ.get("FORGE_VOICE_VOLUME", "100"))
        self.pitch = os.environ.get("FORGE_VOICE_PITCH", "-8%")
        self.enabled = self.default_enabled() if enabled is None else bool(enabled)
        self._queue = queue.Queue()
        self._thread = None
        self._proc = None
        self._kokoro = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._pending = 0
        self._free = threading.Event()
        self._free.set()

    @staticmethod
    def default_enabled():
        return (os.environ.get("FORGE_VOICE", "on").strip().lower()
                not in ("off", "0", "no", "false", "none"))

    def say(self, text):
        """Speak a reply. Returns False when there is nothing to say."""
        if not self.enabled or not available():
            return False
        words = clean_text(text)
        if not words:
            return False
        self._start()
        self._stop.clear()
        with self._lock:
            self._pending += 1
            self._free.clear()
        self._queue.put(words)
        return True

    def stop(self):
        """Drop what is waiting and stop the line that is playing."""
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        self._stop.set()
        with self._lock:
            proc = self._proc
            self._pending = 0
        self._free.set()
        if self._kokoro:
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except Exception:
                pass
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

    def wait(self, timeout=None):
        """Wait until everything that was asked for has been said."""
        return self._free.wait(timeout)

    def busy(self):
        """True while a line is waiting or playing."""
        with self._lock:
            if self._pending > 0:
                return True
            proc = self._proc
        return proc is not None and proc.poll() is None

    # -- internals ------------------------------------------------------
    def _start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="forge-voice")
        self._thread.start()

    def _loop(self):
        while True:
            text = self._queue.get()
            if text is None:
                return
            if self._stop.is_set():
                self._finish()
                continue
            try:
                self._speak(text)
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                self._finish()

    def _finish(self):
        with self._lock:
            self._pending = max(0, self._pending - 1)
            idle = self._pending == 0
        if idle:
            self._free.set()

    def _speak_kokoro(self, text):
        """Speak with the Kokoro voice on the card. False means use Windows."""
        if not kokoro_ready():
            return False
        with tempfile.TemporaryDirectory(prefix="forge-voice-") as tmp:
            path = Path(tmp) / "line.wav"
            if not _kokoro_write(text, path):
                return False
            if self._stop.is_set():
                return True
            try:
                import winsound
            except ImportError:
                return False
            self._kokoro = True
            try:
                winsound.PlaySound(str(path), winsound.SND_FILENAME
                                   | winsound.SND_NODEFAULT)
            except Exception:
                return False
            finally:
                self._kokoro = False
            return True

    def _speak(self, text):
        if self._speak_kokoro(text):
            return
        voice = pick_voice(self.name)
        body = [
            "Add-Type -AssemblyName System.Speech",
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        ]
        if voice:
            body.append(f"$s.SelectVoice({_ps_quote(voice)})")
        body += [f"$s.Rate = {self.rate}", f"$s.Volume = {self.volume}"]
        with tempfile.TemporaryDirectory(prefix="forge-voice-") as tmp:
            words = Path(tmp) / "line.txt"
            words.write_text(_ssml(text, self.pitch), encoding="utf-8")
            body.append("$t = [IO.File]::ReadAllText("
                        + _ps_quote(words) + ", [Text.Encoding]::UTF8)")
            body.append("$s.SpeakSsml($t)")
            body.append("$s.Dispose()")
            script = Path(tmp) / "speak.ps1"
            script.write_text("\n".join(body) + "\n", encoding="utf-8")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            with self._lock:
                self._proc = subprocess.Popen(
                    [powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(script)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
            # A stalled audio device must not hold the app. Stop after a
            # generous limit for the length of the line.
            limit = 20 + int(len(text) * 0.6)
            try:
                self._proc.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            finally:
                with self._lock:
                    self._proc = None


def to_wav(text, path):
    """Write speech to a WAV file. Used to test the voice without sound."""
    words = clean_text(text)
    if words and _kokoro_write(words, Path(path)):
        return Path(path)
    voice = pick_voice()
    body = [
        "Add-Type -AssemblyName System.Speech",
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
    ]
    if voice:
        body.append(f"$s.SelectVoice({_ps_quote(voice)})")
    body += [
        f"$s.Rate = {int(os.environ.get('FORGE_VOICE_RATE', '2'))}",
        f"$s.SetOutputToWaveFile({_ps_quote(path)})",
        f"$s.SpeakSsml({_ps_quote(_ssml(text))})",
        "$s.Dispose()",
    ]
    done = _run_script("\n".join(body) + "\n")
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "speech failed").strip())
    return Path(path)


# -- command line -------------------------------------------------------
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if argv[0] == "--listen":
        try:
            heard = listen_once()
        except VoiceError as exc:
            print("error: " + str(exc))
            return 1
        print("heard: " + (heard or "(no words)"))
        return 0 if heard else 1
    if argv[0] == "--list":
        if not available():
            print("Voice needs Windows. Nothing to list on this computer.")
            return 1
        voices = list_voices(refresh=True)
        if not voices:
            print("No voices found.")
            return 1
        chosen = pick_voice()
        for voice in voices:
            mark = "*" if voice["name"] == chosen else " "
            print(f" {mark} {voice['name']:<34} {voice['culture']:<8} {voice['gender']}")
        print("\n* is the voice Forge uses. Set FORGE_VOICE_NAME to change it.")
        return 0

    wav = None
    if argv[0] == "--wav":
        if len(argv) < 3:
            print("Usage: python voice.py --wav out.wav \"text\"")
            return 2
        wav = argv[1]
        argv = argv[2:]

    text = " ".join(argv).strip()
    if not text:
        print("Nothing to say.")
        return 2

    if wav:
        path = to_wav(text, wav)
        print(f"Wrote {path} ({path.stat().st_size} bytes). Not played.")
        return 0

    speaker = Speaker(enabled=True)
    if not speaker.say(text):
        print("Voice is not available on this computer.")
        return 1
    speaker.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
