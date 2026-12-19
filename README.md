# Halsey Cortana

[**Download the tablet app (APK)**](https://github.com/WRLS6H05T/Halsey-cortana/releases/download/build-4/Cortana-2.1.apk)

[**Download the PC desktop app (ZIP)**](https://github.com/WRLS6H05T/Halsey-cortana/releases/download/build-4/Halsey-Cortana-Desktop-2.1.zip)

Cortana is a second local voice. She talks with Halsey's brain on the PC and
she can control an Android tablet on the same Wi-Fi. The model, the speech
and the tablet orders run on the PC. No cloud AI and no key. Biology, anatomy
and biomechanics questions also read trusted pages from the open web.

## What is here

| Folder | What it is |
| --- | --- |
| `desktop/` | The PC apps: Halsey's circle (`halsey_chat.py`) and Cortana's window (`cortana.py`), with the model link, the voice and the tablet control. |
| `android/` | A small Android app for the tablet. It shows the page that the PC serves. |
| `apk/` | The built app, ready to install on the tablet. |

The tablet app is a WebView. All answers come from the PC, so the tablet
needs no model and no storage.

## What you need

- Windows 10 or 11.
- Python 3.10 or newer.
- [Ollama](https://ollama.com) on the PC, with a chat model:
  `ollama pull qwen2.5:3b-instruct`
  (optional: `qwen2.5:7b-instruct` for hard questions, `qwen2.5-coder:7b`
  for code).
- Android platform tools for the tablet control. The Android SDK puts them
  at `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`. Set `CORTANA_ADB`
  if adb is somewhere else.

No Python packages are needed. The voice uses the Windows speech engine.

## Run the desktop app

Cortana on the PC:

```
python desktop/cortana.py            the window
python desktop/cortana.py --check    brain, adb and the tablet
python desktop/cortana.py --serve    the page for the tablet
```

Halsey on the PC:

```
python desktop/halsey_chat.py               the floating circle
python desktop/halsey_chat.py "question"    one spoken answer in the terminal
python desktop/halsey_chat.py --check       the server, the model and laptop control
```

Halsey uses `HALSEY_URL` (default `http://127.0.0.1:11434`),
`HALSEY_CHAT_MODEL`, `HALSEY_DEEP_MODEL`, `HALSEY_CODE_MODEL`,
`HALSEY_EMBED_MODEL` when you want to change the models. Both desktop apps can switch models by voice or text. Say
`use qwen 3.5 9b`, `use gemma 4 12b` or `use qwen 2.5 coder 1.5b`. Say
`auto model` to go back to the normal choice. Say `what models do you have`
to hear the list. The newer models on the card are `qwen3.5:4b`,
`qwen3.5:9b`, `gemma4:12b` and `qwen2.5-coder:1.5b`. Both desktop apps
open installed Windows apps by name from the
Start menu, for example `open Discord` or `open Spotify`. Halsey also
switches to, minimises and closes open apps by name, for example
`switch to Discord`, `minimise Chrome` or `close Discord`. Both desktop
apps can open a folder, file or link in an app, for example
`open Downloads in File Explorer`, `open notes.txt in Notepad` or
`open youtube.com in Chrome`. You can also say `open Chrome
with youtube.com` or `open File Explorer at Downloads`. A folder name like
`Downloads` works, and so does a full Windows path.

Halsey does a PC order at once, with no "Shall I ...?" question first.
`open youtube` or `open the internet` opens the site in Chrome (or Edge
when Chrome is not there, then the default browser). Halsey also reads
the screen about every four seconds while she is idle. She uses the OCR
reader built into Windows to read the window in front and the words on
it, and that note goes with every question. So `look at the screen`,
`what is on my screen` and questions about what you pulled up work at
any time. Set `HALSEY_SCREEN_EVERY` to change the number of seconds. A
locked or dark screen has no readable words, and Halsey says so. One
screen reader stays open in the background, so each read is quick and
costs little.

Cortana on the PC also listens through the microphone, like Halsey. The
microphone starts with the window. Speak while it is open, or type in the
text box. The `Mic on` / `Mic off` button turns listening off and on.
While Cortana speaks, say a loud stop word to cut her off: `stop`,
`quiet`, `enough`, `wait`, `cortana` or `no`. Then say your next order.
She ignores her own voice. Voice input uses the same packages and Whisper
model as Halsey (`faster-whisper`, `sounddevice`, `numpy`; set
`HALSEY_WHISPER_DIR` to the folder that holds the model).

Halsey warms the chat model, reads her system prompt once and opens her
ears at the same time when she starts, so the first reply is quick. After
every reply she keeps listening
until you mute her with the top button or the right-click menu. Click the
circle to stop her voice or to start listening again. `error.log` records
`ears ready in ...s` when the microphone is open.

Halsey and Cortana use the models on the card when the `models` folder is
beside the app (for example `D:\ForgeOnCard\Halsey\models`):

- Ears: `whisper-base.en` (about 145 MB). It hears a phrase in about one
second, so replies start with almost no wait. Set `HALSEY_WHISPER_MODEL`
to `small.en` or `large-v3-turbo` for more accuracy and a longer wait.
- Voice: Kokoro-82M in `models\kokoro` (`kokoro-v1.0.onnx` and
`voices-v1.0.bin`). It needs the package `kokoro-onnx`
(`python -m pip install kokoro-onnx`). Set `HALSEY_KOKORO_DIR` for another
folder and `HALSEY_KOKORO_VOICE` for another voice (default `bf_emma`,
British English).
- Memory: `nomic-embed-text` in Ollama finds old notes by meaning.

If `base.en` is not there, they try `small.en`, then `large-v3-turbo`. If
the Kokoro files or package are not there, they speak with the Windows
voice.

Both desktop apps start the tablet page by themselves on port 8756. You do
not need to start a second program. The page listens on all network cards,
so the tablet app can find this PC, for example at
`http://192.168.1.213:8756/`. `--serve` runs only the page with no window.

## ESP32 coding team and terminal

Ask Halsey for ESP32 code, for example `write ESP32 code for a BME280 sensor
on GPIO 21 and 22`. She hands the job to sub agents: the scout reads
datasheets and notes, the pins agent checks the board and the pin rules, the
coder writes the code, and the checker tests it with ESP32 rules. The parts
are looked up in parallel. The coding terminal shows the task, each sub
agent, the datasheet text and the extra context. It opens by itself and
saves a copy to `coding_terminal.log`.

Say `show coding terminal` or `hide coding terminal`, or use the right-click
menu. `open terminal` alone still opens Windows Terminal. Set
`HALSEY_SUBAGENTS` (1 to 4, default 3) to change how many parts load side by
side.

Halsey can update and reset herself:

| Order | What happens |
| --- | --- |
| `update yourself` | Install a newer copy from the `updates` folder and restart. |
| `change your code to ...` | Ask the model for a one-function change to her own code, then restart. |
| `reset yourself` | Clear the talk and the picked model, then restart. |

If `Start Halsey.bat` is missing, a restart starts `halsey_chat.py` again
with Python. A self-edit that does not start is rolled back on the next
start.

## Tablet and PC orders

Type these in the window. Anything else goes to the model.

| Order | What happens |
| --- | --- |
| `tap 300 700` | Touch one spot. |
| `swipe 10 20 30 40` | Drag from one spot to another. |
| `type Hello World` | Type words on the tablet. |
| `open discord` | Start an app on this PC from the Start menu. |
| `open Downloads in File Explorer` | Open a folder, file or link in an app on this PC. |
| `open youtube` | Start an app on the tablet. `open com.spotify.music` also works. |
| `open chrome on pc` | Pick the PC app when the name is on both. |
| `home`, `back`, `wake`, `lock`, `enter` | Press a key. |
| `screenshot` | Save `tablet.png` beside the app. |
| `connect 192.168.1.50` | Join the tablet by Wi-Fi. |
| `status` | Show the tablet state. |

## Web for biology, anatomy and biomechanics

Questions about biology, anatomy or biomechanics use the open web.
Cortana searches with Google first. If Google gives nothing, it uses
DuckDuckGo Lite, then Wikipedia. The Google search uses the Chrome or Edge
browser on the PC in a hidden window. Cortana looks for trusted pages
(MedlinePlus, NCBI, Mayo Clinic, Cleveland Clinic, Wikipedia, OpenStax and
others), reads the top pages, and asks
Halsey's model to answer from those notes. The answer names the source, for
example "Source: Cleveland Clinic." The model still runs on the PC. No cloud
AI service is used. If the web is down, the answer comes from the local
model alone.

## Telemetry

The Cortana page on the tablet shows two cards. They update every two
seconds.

- **Ollama telemetry**: server state, models on the PC, models loaded now,
  last model, prompt and reply tokens, speed, load and total time.
- **Chat telemetry**: turns, errors, last and average reply time, last web
  lookup time, last answer size and uptime.

The page reads the numbers from `/telemetry` on the PC server.

## Tablet setup

1. On the tablet, turn on Developer options, then Wireless debugging.
2. Pair once with the code on the tablet screen:
   `adb pair <ip:port> <code>`
3. In the Cortana window, type `connect <ip>`.

## The Android app

Tap [Cortana-2.1.apk](https://github.com/WRLS6H05T/Halsey-cortana/releases/download/build-4/Cortana-2.1.apk)
to download the app from the
[build-4 release page](https://github.com/WRLS6H05T/Halsey-cortana/releases/tag/build-4).
The same release also holds the PC desktop app as
[Halsey-Cortana-Desktop-2.1.zip](https://github.com/WRLS6H05T/Halsey-cortana/releases/download/build-4/Halsey-Cortana-Desktop-2.1.zip).
The APK is also in the `apk/` folder. You can copy the file to the tablet, or use
a cable:

```
adb install apk/Cortana-2.1.apk
```

The app shows a floating round "C" icon over other apps. Tap it to open
Cortana. Drag it to move it. The top bar has an `Icon on` / `Icon off`
button. On the first start, the app asks for the "display over other apps"
permission.

It is a debug build, so Android may ask you to allow installs from this
source. You do not type an address. The app looks at every address on the
Wi-Fi, opens the first one that serves the Cortana page, and shows it.

- **Find** looks again.
- **Set** types an address by hand, if the search finds nothing.
- **Reload** opens the saved address again.

The saved address stays at the top of the screen. The app tries it first, so
the next start is fast. If the page does not open, the app shows the steps
and the reason, not a black screen.

On the PC, start `python desktop/halsey_chat.py` or `python desktop/cortana.py`.
The desktop app starts the tablet page by itself. If the tablet finds
nothing, let the port through the Windows firewall on the private network:

```
netsh advfirewall firewall add rule name="Cortana page" dir=in action=allow protocol=TCP localport=8756
```

To change the app, open the `android/` folder in Android Studio. It was
built here with JDK 17 and Gradle 8.13. The app was not run on a tablet
yet, because no tablet is connected to this PC.

## Settings

| Name | Default | What it does |
| --- | --- | --- |
| `CORTANA_URL` | `http://127.0.0.1:11434` | The model server. |
| `CORTANA_CHAT_MODEL` | `qwen2.5:3b-instruct` | The normal model. |
| `CORTANA_DEEP_MODEL` | `qwen2.5:7b-instruct` | The model for a hard question. |
| `CORTANA_CODE_MODEL` | `qwen2.5-coder:7b` | The model for code. |
| `CORTANA_VOICE` | `Microsoft Hazel Desktop` | The Windows voice to use. |
| `CORTANA_BARGE_LEVEL` | `0.05` | How loud a stop word must be while Cortana speaks. |
| `CORTANA_PORT` | `8756` | The port of the tablet page. |
| `CORTANA_ADB` | Android SDK path | The adb program. |

## Note

This is a personal project. The name Cortana is used by Microsoft; this
project is not connected to Microsoft.
