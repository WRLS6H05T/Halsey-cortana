#!/usr/bin/env python3
"""ESP32 coding team for Halsey: sub agents share one coding job.

An ESP32 coding order is split across sub agents:
  scout   - reads datasheets and technical notes for the parts
  pins    - checks the board, the pins and the ESP32 rules
  coder   - writes the code with that context
  checker - tests the code with local ESP32 rules

The scout distributes the parts over worker threads, so the datasheets for
two parts load side by side. Halsey shows every step, the datasheets and the
extra context in the coding terminal.

No cloud AI. The model runs on the card through Ollama. Web pages are only
read for datasheets and technical context.
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE = Path(__file__).resolve().parent
KNOWLEDGE_DIRS = (BASE / "knowledge", BASE.parent / "knowledge")
MAX_PAGES = 2          # pages kept for each part
PAGE_CHARS = 1200      # text kept from each page
NOTE_CHARS = 700       # text kept from each local note file

# Roles of the team: (tag, what the sub agent does).
AGENTS = (
    ("scout", "reads datasheets and technical notes"),
    ("pins", "checks the board, pins and ESP32 rules"),
    ("coder", "writes the code with the context"),
    ("checker", "checks the code for ESP32 faults"),
)

# Local rules that are always with the team, even without knowledge/.
RULES = """ESP32 rules (always with the team):
- GPIO 6 to 11 are wired to flash: never use them.
- GPIO 34 to 39 are input only, no pull-up. Classic ESP32 strapping pins: 0, 2, 5, 12, 15.
- 3.3 V logic only. Never put 5 V on a GPIO.
- Arduino core 3.x: setup() and loop(); LEDC uses ledcAttach(pin, freq, res) and ledcWrite(pin, duty). Use millis() timers, not long delay().
- ESP-IDF 5: app_main(void); driver/gpio.h gpio_config() and gpio_set_level(); log with ESP_LOGI and a TAG.
- Common I2C pins on ESP32 boards: SDA 21, SCL 22. SPI: SCK 18, MISO 19, MOSI 23, CS 5. Check the board.
- Build Arduino: arduino-cli compile --fqbn esp32:esp32:esp32s3 .
- Build ESP-IDF: idf.py set-target esp32s3; idf.py build; idf.py -p PORT flash monitor.
"""

_BOARDS = (
    (re.compile(r"\b(?:esp32[-\s]?s3|esp32s3)\b", re.I), "ESP32-S3",
     "esp32:esp32:esp32s3"),
    (re.compile(r"\b(?:esp32[-\s]?s2|esp32s2)\b", re.I), "ESP32-S2",
     "esp32:esp32:esp32s2"),
    (re.compile(r"\b(?:esp32[-\s]?c3|esp32c3)\b", re.I), "ESP32-C3",
     "esp32:esp32:esp32c3"),
    (re.compile(r"\b(?:esp32[-\s]?c6|esp32c6)\b", re.I), "ESP32-C6",
     "esp32:esp32:esp32c6"),
    (re.compile(r"\b(?:esp32[-\s]?c2|esp32c2)\b", re.I), "ESP32-C2",
     "esp32:esp32:esp32c2"),
    (re.compile(r"\b(?:esp32[-\s]?wrover|wrover)\b", re.I), "ESP32-WROVER",
     "esp32:esp32:esp32wrover"),
    (re.compile(r"\b(?:esp32[-\s]?wroom|wroom|devkit|dev kit|esp32)\b", re.I),
     "ESP32", "esp32:esp32:esp32"),
)

_PART_RE = re.compile(r"\b[A-Za-z]{2,}[0-9]{2,}[A-Za-z0-9-]*\b")
_PART_STOP = ("ESP32", "ESP8266", "GPIO", "ADC", "I2C", "SPI", "UART", "USB",
              "PWM", "LEDC", "HTTP", "HTTPS", "JSON", "MQTT", "WIFI", "BLE",
              "OTA", "NVS", "RTC", "COM", "JTAG", "SWD", "CPU", "MCU", "RAM",
              "ROM", "HTML", "CSS", "API", "IDF", "SDK", "DMA", "PWM")
_BAD_HOSTS = ("youtube.", "youtu.be", "reddit.", "pinterest.", "facebook.",
              "instagram.", "tiktok.", "amazon.", "ebay.", "aliexpress.",
              "twitter.", "x.com")

CODE_NOUN = re.compile(
    r"\b(?:code|program|firmware|sketch|script|driver|example|project|"
    r"function|app)\b", re.I)
CODE_VERB = re.compile(
    r"\b(?:write|make|create|build|code|develop|generate|give|show|need|"
    r"want|add|design|program|flash)\b", re.I)
QUESTION_START = re.compile(
    r"^(?:halsey[,\s]+)?(?:please\s+)?(?:what|why|how|which|when|who|where|"
    r"explain|tell)\b", re.I)


def _workers():
    """How many sub agent workers may run side by side."""
    try:
        count = int(os.environ.get("HALSEY_SUBAGENTS", "3"))
    except ValueError:
        count = 3
    return max(1, min(4, count))


def wants(text):
    """Return the coding task when the order asks for ESP32 code, else ''."""
    phrase = " ".join(str(text or "").split())
    if not phrase:
        return ""
    low = phrase.lower()
    if not re.search(r"\b(?:esp32|esp-idf|espressif)\b", low):
        return ""
    if not CODE_NOUN.search(low) or not CODE_VERB.search(low):
        return ""
    if QUESTION_START.match(low):
        return ""
    if re.search(r"\b(?:remove|delete|erase|forget)\b", low):
        return ""
    if re.search(r"\b(?:update yourself|reset yourself|self[- ]?update|"
                 r"what models?|switch the model)\b", low):
        return ""
    if re.search(r"\b(?:datasheets?|data\s*sheets?)\b", low) and not \
            re.search(r"\b(?:write|make|create|build|code|develop|"
                      r"generate|program)\b", low):
        return ""
    return phrase


def find_parts(task):
    """Part numbers in the task, for example BME280 or SSD1306."""
    found = []
    for raw in _PART_RE.findall(str(task or "")):
        word = raw.upper().rstrip("-")
        if len(word) < 4 or any(word.startswith(stop) for stop in _PART_STOP):
            continue
        if not re.match(r"^[A-Z]{2,}[0-9]{2,}[A-Z0-9]*$", word):
            continue
        if word not in found:
            found.append(word)
    return found


def board_name(task):
    """(board name, Arduino FQBN) read from the task. ESP32 by default."""
    text = str(task or "")
    for pattern, name, fqbn in _BOARDS:
        if pattern.search(text):
            return name, fqbn
    return "ESP32", "esp32:esp32:esp32"


def pin_notes(task, board):
    """Local board and pin checks for the pins agent."""
    name, fqbn = board
    lines = ["Board: %s. Arduino FQBN: %s." % (name, fqbn)]
    pins = []
    # "GPIO 21 and 22" and "pins 21, 22" list two pins after one word.
    for found in re.finditer(
            r"\b(?:gpio|pin|io)s?\s*((?:-?\d{1,2})"
            r"(?:\s*(?:,|and|/|&)\s*(?:gpio|pin)?\s*-?\d{1,2})*)",
            str(task or ""), re.I):
        for number in re.findall(r"\d{1,2}", found.group(1)):
            pin = int(number)
            if pin <= 48 and pin not in pins:
                pins.append(pin)
    if pins:
        lines.append("Pins in the task: "
                     + ", ".join("GPIO %d" % p for p in pins) + ".")
    else:
        lines.append("No pins in the task, so the coder picks safe pins.")
    for pin in pins:
        if 6 <= pin <= 11:
            lines.append("PROBLEM: GPIO %d is wired to the flash on ESP32. "
                         "Pick another pin." % pin)
        elif 34 <= pin <= 39:
            lines.append("GPIO %d is input only, with no pull-up." % pin)
        elif pin in (0, 2, 5, 12, 15):
            lines.append("GPIO %d is a strapping pin. Check its level at "
                         "boot." % pin)
    lines += [
        "Rules: GPIO 6 to 11 are flash pins; 34 to 39 are input only; "
        "strapping pins 0, 2, 5, 12, 15.",
        "Rules: 3.3 V logic only. Use millis() timers or a FreeRTOS task, "
        "not long delay().",
        "Rules: Arduino core 3.x LEDC: ledcAttach(pin, freq, res), "
        "ledcWrite(pin, duty).",
        "Rules: ESP-IDF 5: app_main(), driver/gpio.h gpio_config(), "
        "ESP_LOGI with a TAG.",
    ]
    return "\n".join(lines)


def local_notes():
    """The local knowledge notes, limited in size."""
    notes = []
    seen = set()
    for folder in KNOWLEDGE_DIRS:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if path.name in seen:
                continue
            try:
                text = path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if text:
                seen.add(path.name)
                notes.append((path.name, text[:NOTE_CHARS]))
    return notes


def lookup_part(part, search, page):
    """Search and read datasheet pages for one part. Returns found pages."""
    items = []
    seen = set()
    queries = (part + " datasheet", part + " pinout i2c address datasheet")
    for query in queries:
        if len(items) >= MAX_PAGES:
            break
        try:
            hits = search(query, count=5)
        except Exception:
            continue
        for title, url, _snippet in hits or []:
            if len(items) >= MAX_PAGES:
                break
            if not url or url in seen:
                continue
            low_url = str(url).lower()
            if any(bad in low_url for bad in _BAD_HOSTS):
                continue
            seen.add(url)
            try:
                page_title, text = page(url, limit=PAGE_CHARS)
            except Exception:
                continue
            text = " ".join(str(text or "").split())
            if not text:
                continue
            head = (page_title or title or "") + " " + url
            if part.upper() not in head.upper() and \
                    part.upper() not in text.upper():
                continue
            items.append({"part": part, "title": page_title or title or url,
                          "url": url, "text": text[:PAGE_CHARS]})
            if len(items) >= MAX_PAGES:
                break
    return items


def build_context(notes, datasheets, pins_text):
    """The extra context for the coder and the terminal."""
    parts = [RULES]
    for name, text in notes:
        parts.append("Local notes (" + name + "):\n" + text)
    for item in datasheets:
        parts.append("Datasheet notes for " + item["part"] + " ("
                     + item["title"] + ", " + item["url"] + "):\n"
                     + item["text"])
    parts.append("Board and pin check:\n" + pins_text)
    return "\n\n".join(parts)


def coder_prompt(task, board, context_text):
    """Messages for the coder sub agent."""
    name, fqbn = board
    system = (
        "You are the coder sub-agent on Halsey's ESP32 team. "
        "Write complete, correct ESP32 code for the owner's task. "
        "Use the datasheet notes and rules below. Never invent pin numbers, "
        "part addresses or register values; if a value is missing, name a "
        "constant and say so in one short line. "
        "Use Arduino ESP32 core 3.x unless the task asks for ESP-IDF; for "
        "ESP-IDF use app_main and ESP-IDF 5 APIs. "
        "Reply with one code block, then one short sentence. "
        "Put the file name on the first line of the block as: "
        "// file: name.ino")
    user = ("Task: " + task + "\nBoard: " + name + " (" + fqbn + ")\n\n"
            + context_text)
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


def extract_code(text):
    """The code in a model reply, or ''.

    Handles a fenced block, a block cut off by the token cap, and raw code
    with no opening fence.
    """
    body = str(text or "")
    blocks = re.findall(r"```[^\n]*\r?\n(.*?)```", body, re.S)
    if blocks:
        return blocks[0].strip("\n").rstrip()
    opened = re.search(r"```[^\n]*\r?\n(.*)$", body, re.S)
    if opened:
        return opened.group(1).strip("\n").rstrip()
    plain = re.sub(r"^\s*```[^\n]*\n?", "", body, flags=re.M)
    plain = re.sub(r"\n?```\s*$", "", plain).strip("\n")
    if re.search(r"(?m)^\s*#include\b|\bvoid\s+setup\s*\(|\bapp_main\s*\("
                 r"|\bvoid\s+loop\s*\(", plain):
        return plain.rstrip()
    return ""


def check_code(code, board, task):
    """Local checks on the ESP32 code. Returns a list of messages."""
    issues = []
    if not str(code or "").strip():
        return ["Error: no code block was found."]
    low = code.lower()
    pins = set()
    for found in re.finditer(
            r"(?:pinmode|digitalwrite|digitalread|analogread|ledcattach|"
            r"ledcwrite|gpio_set_level|gpio_config)\s*\([^)]*?\b(\d{1,2})\b",
            code, re.I):
        pins.add(int(found.group(1)))
    for found in re.finditer(
            r"(?:#define|(?:static\s+)?(?:const\s+)?int)\s+(\w+)\s+(?:=)?\s*"
            r"(\d{1,2})\b", code, re.I):
        if re.search(r"pin|gpio", found.group(1), re.I):
            pins.add(int(found.group(2)))
    for pin in sorted(pins):
        if 6 <= pin <= 11:
            issues.append("Error: GPIO %d is a flash pin. Move it." % pin)
        elif 34 <= pin <= 39:
            issues.append("Note: GPIO %d is input only, with no pull-up." % pin)
    arduino = (("setup" in low and "loop" in low)
               or ".ino" in code[:300].lower())
    idf = "app_main" in low
    if not (arduino or idf):
        issues.append("Error: no setup/loop or app_main entry point found.")
    if "serial." in low and "serial.begin" not in low:
        issues.append("Error: Serial is used but Serial.begin(...) is missing.")
    if "ledcsetup" in low or "ledcattachpin" in low:
        if "#if" not in code:
            issues.append("Error: ledcSetup/ledcAttachPin are Arduino core 2.x "
                          "calls. Core 3.x uses ledcAttach/ledcWrite. Add a "
                          "version guard or switch.")
    if "gpio_pad_select_gpio" in low:
        issues.append("Error: gpio_pad_select_gpio() was removed in ESP-IDF 5. "
                      "Use gpio_config().")
    if "delay(" in low and "millis(" not in low and not idf:
        issues.append("Note: delay() blocks the loop. Use a millis() timer "
                      "if the board must stay responsive.")
    if len(low) > 60 and "#include" not in low and "import " not in low:
        issues.append("Note: no #include line found.")
    return issues


def _safe_emit(emit, agent, text):
    try:
        emit(agent, text)
    except Exception:
        pass


def run(task, emit, chat, model, search=None, page=None):
    """Run the ESP32 team and report every step through emit(agent, text).

    chat is a function like halsey_chat.chat_stream: it takes messages and
    keyword arguments model, num_predict, keep_alive and num_ctx, and yields
    text pieces. The result dict holds the context, code and checks.
    """
    if search is None or page is None:
        import pc_actions
        search = search or pc_actions.web_search
        page = page or pc_actions.page_text
    task = " ".join(str(task or "").split()).strip()
    say = lambda agent, text: _safe_emit(emit, agent, text)

    say("team", "ESP32 coding team for: " + task)
    parts = find_parts(task)
    board = board_name(task)
    say("plan", "Distributing the work to %d sub agents: %s."
        % (len(AGENTS), ", ".join(tag + " (" + job + ")" for tag, job in AGENTS)))
    say("plan", "Parts found: "
        + (", ".join(parts) if parts else "none named; local ESP32 notes only."))
    say("plan", "Board: %s (%s)" % board)

    # 1. Scout and pins agents.
    notes = local_notes()
    say("scout", "Local notes: "
        + (", ".join(name for name, _ in notes) if notes else "built-in rules only."))
    pins_text = pin_notes(task, board)
    datasheets = []
    jobs = {}
    if parts:
        with ThreadPoolExecutor(max_workers=_workers()) as pool:
            for part in parts:
                jobs[pool.submit(lookup_part, part, search, page)] = part
            for future in as_completed(jobs):
                part = jobs[future]
                try:
                    found = future.result()
                except Exception as exc:
                    say("scout", part + ": no datasheet (" + str(exc) + ").")
                    continue
                if not found:
                    say("scout", part + ": no readable datasheet page found. "
                        "The coder will name the gap.")
                    continue
                for item in found:
                    datasheets.append(item)
                    say("scout", part + ": " + item["title"] + " - "
                        + item["url"])
                    say("context", item["text"])
    else:
        say("scout", "No part numbers in the task, so no web datasheet "
            "lookup. I use the ESP32 rules and local notes.")
    say("pins", pins_text)
    context_text = build_context(notes, datasheets, pins_text)
    say("context", "Context ready: %d datasheet page(s), %d local note "
        "file(s)." % (len(datasheets), len(notes)))

    # 2. Coder agent.
    say("coder", "Writing the code with " + str(model) + " ...")
    try:
        raw = "".join(chat(coder_prompt(task, board, context_text),
                           model=model, num_predict=1000,
                           keep_alive="10m", num_ctx=8192)).strip()
    except Exception as exc:
        say("coder", "The model failed: " + str(exc))
        return {"task": task, "parts": parts, "board": board,
                "datasheets": datasheets, "notes": [n for n, _ in notes],
                "context": context_text, "code": "", "checks": [],
                "answer": "", "error": str(exc)}
    code = extract_code(raw)
    if code:
        say("coder", "Code ready (%d lines)." % len(code.splitlines()))
        say("code", code)
    else:
        say("coder", "No code block came back from the model.")
        say("code", raw or "(empty reply)")

    # 3. Checker agent.
    checks = check_code(code, board, task)
    if checks:
        for line in checks:
            say("checker", line)
    else:
        say("checker", "All local checks passed.")

    if code:
        lang = "c" if ("app_main" in code and ".ino" not in code.lower()) \
            else "cpp"
        answer = "```" + lang + "\n" + code + "\n```"
    else:
        answer = raw
    if answer:
        if checks:
            answer += "\n\nChecks:\n" + "\n".join("- " + c for c in checks)
        else:
            answer += "\n\nChecks: all local checks passed."
    say("plan", "Done. The code and checks are in the chat and the projects "
        "folder.")
    return {"task": task, "parts": parts, "board": board,
            "datasheets": datasheets, "notes": [n for n, _ in notes],
            "context": context_text, "code": code, "checks": checks,
            "answer": answer}
