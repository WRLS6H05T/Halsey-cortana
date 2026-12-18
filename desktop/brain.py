"""The brain: Halsey's model server on this PC, and web notes for science.

Ollama runs on the same computer. No cloud and no key. This file is the
small link to it, so Cortana needs nothing from Halsey's own code.
For biology, anatomy and biomechanics questions, it reads trusted web
pages and gives short notes to the local model.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CHAT_MODEL = "qwen2.5:3b-instruct"   # small and fast for talk
DEEP_MODEL = "qwen2.5:7b-instruct"   # a hard question
CODE_MODEL = "qwen2.5-coder:7b"      # writes code

DEEP_ASK = re.compile(
    r"\b(?:think (?:hard|carefully|again)|take your time|in detail|"
    r"step by step|analy[sz]e|compare|prove|work (?:it )?out|solve|"
    r"make a plan|plan (?:for|out))\b", re.I)
CODE_ASK = re.compile(
    r"\b(?:code|script|program|function|sketch|python|arduino|c\+\+|ino)\b",
    re.I)
MODEL_ASK = re.compile(
    r"\b(?:what|which|list|tell me)\b.*\bmodels?\b|"
    r"\bmodels? (?:do you|can you) (?:have|use)\b", re.I)


class BrainError(RuntimeError):
    """A model server problem the owner can act on."""


def base_url():
    """The server address. CORTANA_URL may point at another PC."""
    url = (os.environ.get("CORTANA_URL") or "http://127.0.0.1:11434").strip()
    if not url.startswith("http"):
        url = "http://" + url
    return url.rstrip("/")


def _setting(name, default):
    return (os.environ.get(name) or default).strip()


def chat_model():
    return _setting("CORTANA_CHAT_MODEL", CHAT_MODEL)


def deep_model():
    return _setting("CORTANA_DEEP_MODEL", DEEP_MODEL)


def code_model():
    return _setting("CORTANA_CODE_MODEL", CODE_MODEL)


def list_models():
    """The names of the models on the server."""
    req = urllib.request.Request(base_url() + "/api/tags",
                                 headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.URLError as exc:
        raise BrainError(
            "The model server is not running. Start Ollama on this PC."
        ) from exc
    return [m.get("name", "?") for m in data.get("models", [])]


def _same(left, right):
    """True when two model names point at the same model."""
    def norm(name):
        text = str(name).strip().lower()
        return text if ":" in text else text + ":latest"
    return norm(left) == norm(right)


def has_model(name):
    """True when this model is on the server. A bad server means no."""
    try:
        return any(_same(n, name) for n in list_models())
    except BrainError:
        return False


USE_MODEL = re.compile(
    r"^(?:cortana[,\s]+)?(?:please\s+)?(?:use|"
    r"switch\s+(?:the\s+)?model\s+to|change\s+(?:the\s+)?model\s+to|"
    r"set\s+(?:the\s+)?model\s+to|talk\s+(?:with|using))\s+"
    r"(?:the\s+)?(?:model\s+)?(.+?)(?:\s+model)?[.!?]*$", re.I | re.S)
AUTO_MODEL = re.compile(
    r"^(?:cortana[,\s]+)?(?:please\s+)?(?:"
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
        except BrainError:
            return []
    return [n for n in names if n and "embed" not in n.lower()]


def resolve_model(phrase, names=None):
    """Match a spoken or typed model name to a model on the server. Else ''."""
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
                if _same(name, pick):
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
    found = USE_MODEL.match(text)
    if not found:
        return None
    names = _chat_models()
    if not names:
        return "I cannot reach the models on this PC right now."
    phrase = found.group(1).strip(" .!?\"'")
    name = resolve_model(phrase, names)
    if not name:
        return ("I do not have that model on this PC. "
                "Say what models do you have.")
    CHOSEN_MODEL["name"] = name
    return "Using " + name + " now."


def models_reply(text):
    """Read 'what models do you have'. Return a reply to speak, or None."""
    if not MODEL_ASK.search(text) or re.search(r"\bollama\b", text, re.I):
        return None
    try:
        names = _chat_models(list_models())
    except BrainError:
        return "I cannot reach the models on this PC right now."
    if not names:
        return "I do not see the models on this PC."
    chosen = CHOSEN_MODEL["name"]
    if chosen:
        return ("I use " + chosen + " now. Models on the PC: "
                + ", ".join(names) + ".")
    return "Models on the PC: " + ", ".join(names) + "."


def pick_model(text):
    """The model for this request, its token cap and its keep time.

    Code goes to the coder. A hard question goes to the big model. A normal
    reply stays on the small fast one. A model that is not there is skipped,
    so the answer still starts. 'Use <model>' picks one by voice.
    """
    if CHOSEN_MODEL["name"]:
        return CHOSEN_MODEL["name"], 400, "10m"
    if CODE_ASK.search(text) and has_model(code_model()):
        return code_model(), 400, "10m"
    if DEEP_ASK.search(text) and has_model(deep_model()):
        return deep_model(), 400, "10m"
    return chat_model(), 62, "30m"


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


def chat(messages, model=None, temperature=0.6, num_predict=80,
         keep_alive="30m", num_ctx=2048):
    """Send the chat to the model and yield the answer in pieces."""
    payload = {
        "model": model or chat_model(),
        "messages": messages,
        "stream": True,
        "keep_alive": keep_alive,
        "think": False,  # answer only; no long thinking block
        "options": {
            "temperature": temperature,
            "num_predict": num_predict,
            "num_thread": max(4, os.cpu_count() or 4),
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
        with urllib.request.urlopen(req, timeout=900) as resp:
            for raw in resp:
                line = raw.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if data.get("error"):
                    raise BrainError(str(data["error"]))
                piece = (data.get("message") or {}).get("content") or ""
                if piece:
                    yield piece
                if data.get("done"):
                    _save_ollama(data, model or chat_model())
                    return
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        hint = ""
        if exc.code == 404:
            hint = "\nThe model is not on the PC. Run: ollama pull " + str(
                model or chat_model())
        raise BrainError("HTTP %d from the model server.%s\n%s"
                         % (exc.code, hint, body)) from exc
    except urllib.error.URLError as exc:
        raise BrainError("Cannot reach the model server. Start Ollama on "
                         "this PC.") from exc


def speakable(text):
    """Cut an answer short at its last full sentence."""
    body = str(text or "").strip()
    if not body or body[-1] in ".!?\"')]}":
        return body
    cut = max(body.rfind("."), body.rfind("!"), body.rfind("?"))
    return body[:cut + 1] if cut >= 15 else body


# -- web notes for biology, anatomy and biomechanics --------------------
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Halsey"
SEARCH_URL = "https://lite.duckduckgo.com/lite/?q="
GOOGLE_URL = "https://www.google.com/search?q="
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")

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


class WebError(RuntimeError):
    """A web lookup problem that Cortana can skip."""


def science_question(text):
    """True for a biology, anatomy or biomechanics question."""
    phrase = " ".join(str(text or "").split())
    return bool(phrase and SCIENCE_RE.search(phrase))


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


def _ddg_search(query):
    """DuckDuckGo results for the words: [(title, address, snippet)]."""
    words = " ".join(str(query or "").split())
    if not words:
        raise WebError("There is nothing to look up.")
    req = urllib.request.Request(
        SEARCH_URL + urllib.parse.quote_plus(words),
        headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise WebError("I cannot reach the search page.") from exc
    hits = list(re.finditer(
        r"<a\b[^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>",
        body, re.S | re.I))
    snippets = re.findall(
        r"<td class=['\"]result-snippet['\"][^>]*>(.*?)</td>",
        body, re.S | re.I)
    found = []
    for index, hit in enumerate(hits[:8]):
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
        raise WebError("I found no pages for that.")
    return found


_GOOGLE_RESULT_RE = re.compile(
    r'<a[^>]*href="([^"]+)"[^>]*>(?:(?!</a>).)*?<h3[^>]*>(.*?)</h3>',
    re.S | re.I)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _browser_path():
    """The Chrome or Edge program on this PC, or empty for none."""
    pick = (os.environ.get("CORTANA_BROWSER") or "").strip()
    if pick and Path(pick).is_file():
        return pick
    roots = (os.environ.get("ProgramFiles") or "",
             os.environ.get("ProgramFiles(x86)") or "",
             os.environ.get("LOCALAPPDATA") or "")
    names = (("Google", "Chrome", "Application", "chrome.exe"),
             ("Microsoft", "Edge", "Application", "msedge.exe"))
    for root in roots:
        if not root:
            continue
        for parts in names:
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


def _google_search(query, count=8):
    """Google results for the words: [(title, address, snippet)]."""
    words = " ".join(str(query or "").split())
    if not words:
        raise WebError("There is nothing to look for.")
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
        raise WebError("I found no pages for that.")
    return found


def _web_search(query):
    """Pages for the words. Google first, then DuckDuckGo Lite."""
    try:
        return _google_search(query)
    except WebError:
        pass
    return _ddg_search(query)


def _page_text(url):
    """Title and first words of a web page. Read only."""
    url = str(url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        raise WebError("That is not a web address.")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            kind = (resp.headers.get("Content-Type") or "").lower()
            if "html" not in kind and "text" not in kind:
                raise WebError("That page is not text.")
            raw = resp.read(700000)
    except WebError:
        raise
    except (urllib.error.URLError, OSError) as exc:
        raise WebError("I cannot open that page.") from exc
    body = raw.decode("utf-8", "replace")
    title = ""
    found = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    if found:
        title = _html_text(found.group(1))[:140]
    text = _html_text(body)
    if not text:
        raise WebError("That page has no words I can read.")
    return title, text[:PAGE_CHARS]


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
        raise WebError("There is nothing to look up.")
    try:
        hits = _web_search(words)
    except WebError:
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
            page_title, text = _page_text(link)
            if _blocked_page(page_title, text):
                text = ""
            elif page_title:
                kept_title = page_title
        except WebError:
            text = ""
        if not text and not snippet:
            continue
        notes.append({"title": kept_title, "url": link, "source": source,
                      "snippet": snippet, "text": text})
    if not notes:
        notes = _wiki_reference(words)
    if not notes:
        raise WebError("I cannot reach the web right now.")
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


def web_context(text):
    """Trusted web notes for a science question: (context, source name)."""
    if not science_question(text):
        return "", ""
    try:
        notes = web_reference(text)
    except WebError:
        return "", ""
    if not notes:
        return "", ""
    source = notes[0].get("source") or "web"
    context = (
        "Web notes from the open web. Use them to answer the owner. "
        "If they do not answer, say so. Keep one or two short sentences for "
        "speaking. Name the source briefly, for example: Source: "
        + source + ". Do not read a link aloud.\n\n"
        + reference_context(notes))
    return context, source
