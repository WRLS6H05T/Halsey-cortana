# Halsey Cortana

[**Download the tablet app (APK)**](https://github.com/WRLS6H05T/Halsey-cortana/releases/download/build-2/Cortana-1.1.apk)

Cortana is a second local voice. She talks with Halsey's brain on the PC and
she can control an Android tablet on the same Wi-Fi. All the work runs on the
PC: the model, the speech and the tablet orders. No cloud and no key.

## What is here

| Folder | What it is |
| --- | --- |
| `desktop/` | The Cortana window on the PC, the model link, the voice and the tablet control. |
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

```
python desktop/cortana.py            the window
python desktop/cortana.py --check    brain, adb and the tablet
python desktop/cortana.py --serve    the page for the tablet browser
```

`--serve` prints the address to open on the tablet, for example
`http://192.168.1.213:8756/`.

## Tablet orders

Type these in the window. Anything else goes to the model.

| Order | What happens |
| --- | --- |
| `tap 300 700` | Touch one spot. |
| `swipe 10 20 30 40` | Drag from one spot to another. |
| `type Hello World` | Type words on the tablet. |
| `open youtube` | Start an app. `open com.spotify.music` also works. |
| `home`, `back`, `wake`, `lock`, `enter` | Press a key. |
| `screenshot` | Save `tablet.png` beside the app. |
| `connect 192.168.1.50` | Join the tablet by Wi-Fi. |
| `status` | Show the tablet state. |

## Tablet setup

1. On the tablet, turn on Developer options, then Wireless debugging.
2. Pair once with the code on the tablet screen:
   `adb pair <ip:port> <code>`
3. In the Cortana window, type `connect <ip>`.

The tablet app asks for the PC address on the first start. Long press the
screen to change the address.

## The Android app

Tap [Cortana-1.1.apk](https://github.com/WRLS6H05T/Halsey-cortana/releases/download/build-2/Cortana-1.1.apk)
to download the app. It is also in the
[release page](https://github.com/WRLS6H05T/Halsey-cortana/releases/tag/build-2)
and in the `apk/` folder. You can copy the file to the tablet, or use a cable:

```
adb install apk/Cortana-1.1.apk
```

It is a debug build, so Android may ask you to allow installs from this
source. Start it, type the PC address, and press Open.

The address stays at the top of the screen. Press **Set** to change it and
**Reload** to try again. If the page does not load, the app shows the steps
and the reason, not a black screen.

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
| `CORTANA_PORT` | `8756` | The port of the tablet page. |
| `CORTANA_ADB` | Android SDK path | The adb program. |

## Note

This is a personal project. The name Cortana is used by Microsoft; this
project is not connected to Microsoft.
