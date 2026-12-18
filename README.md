# Claude Reader

A compact Windows player that reads selected text and Claude Code responses aloud in Swedish and English. The floating controls stay above other windows. Playback starts as soon as the first audio clip is ready.

The interface, source code and developer documentation are in English. Speech rules live in `speech_sv.json` and `speech_en.json`. This is an independent community project.

## Read from another app

Select text and press **Ctrl+Alt+R** while the player is running. Keep the source app in focus. The player reads the selection locally without changing the clipboard. Each new selection replaces **Selection** in the source list. You can return to your previous source to resume playback.

If another app has claimed the shortcut, the player tries **Ctrl+Alt+Shift+R**. Press **F1** in the player to check which shortcut is active.

The app must expose selected text through Windows UI Automation. Password fields, images and some custom editors are unavailable. If a selection is readable only by copying, press **Ctrl+C**, then **Ctrl+Alt+U** and **Ctrl+V** to use the player’s separate Clipboard source.

## What you can do

- Hover over the arrow to pick a source, or click it to cycle through sources. Select **…** in the list to show or hide tools. Right-click the arrow to open the list with tools visible.
- Pause and resume, jump ten seconds in either direction, and adjust playback from 0.75× to 2× while preserving voice pitch. A ring around Play shows progress once the duration is known.
- Right-click Play to pause, resume, skip or change speed. Scroll over the speed wheel, drag it sideways or click a neighboring speed. Click the center to reset to 1×. Click or drag the timeline to seek within the available audio, even while paused. A time such as **0:20+** means the first 20 seconds are ready and more audio is coming.
- Choose **Auto**, **SV** or **EN** in the same menu. Auto looks for common words and abbreviations locally and picks one voice per response or selection. Ambiguous text defaults to Swedish. Override it for short or mixed text. Overrides apply to the current source, and browser overrides last only for that selection. Switching voices keeps the pause state and elapsed time, though the spoken words at that time may differ.
- Switch Claude tabs or quit and reopen the player. Press Play to resume one of the last 16 unfinished Claude responses. Bookmarks store a source ID, timestamp, text hash and playback position. A changed answer starts at the beginning. Browser positions last only until you quit.
- Enable prefetch per source or turn on autoplay for the selected source. In the download column, a clock means preparing, a play symbol means playback can start, a check means ready and an exclamation mark indicates a failure. Hover for details.
- Select text in Edge or Chrome and choose **Read selection**. Return to the previous source to resume paused audio.
- Copy text from any app, press **Ctrl+Alt+U**, then **Ctrl+V**. The clipboard button under **…** does the same. Each paste replaces the previous Clipboard selection. Empty or oversized pastes leave playback alone. To remove a temporary selection and its audio, select it and use the trash icon under **…** or press **Delete** on its row.

## Playback speed

Drag left for faster speech or right for slower speech. Release to apply the speed in the center. The wheel stops at 0.75× and 2×. Scrolling over the main Play button still skips ten seconds.

Press **−** or **+** in the player to change tempo and **0** to return to 1×. The player runs FFmpeg's `atempo` filter locally on the original recording. It keeps playing while the new tempo loads. Changing speed does not request new speech. Seeking and bookmarks use the original timeline.

If FFmpeg or the Windows streaming device is unavailable, the player returns to 1× at the current position. Check that `ffmpeg.exe` is on PATH and restart the player.

## Privacy and voices

The global shortcut queries the focused app only on request. It accepts up to 200,000 UTF-16 code units and discards results if the foreground window or focused control changes during capture. The player reads the clipboard only on a separate paste request. Both sources use local speech only, even when Microsoft fallback is enabled in the browser. The player keeps the text in memory and uses temporary audio files. Delete a source from the list or quit to clear it.

Piper runs locally with NST for Swedish and Lessac for US English. The player can keep one local voice loaded for 30 seconds after a Claude response to speed up the next one. Browser selections use separate processes that close after synthesis.

If local synthesis fails for a Claude response, including when its model is missing, the app sends the failed clip and remaining clips to Microsoft through edge-tts (Sofie for Swedish, Jenny for English). This also applies to background prefetch and autoplay. For browser selections, Microsoft fallback is **off by default** and can be enabled in the extension settings.

The Claude Code Stop hook reads the latest answer and may read the session transcript locally. It writes plain text under `%USERPROFILE%\Desktop\Claude Reader`. The app stores preferences, logs and tab associations under `%USERPROFILE%\.claude\hooks`. Prefetched audio and the temporary browser queue live under `%LOCALAPPDATA%\Claude Reader`. The browser extension passes the selection and page title through a Windows Native Messaging host. The widget removes a queued file when it receives it.

## Build on Windows

Tested with Windows 11 x64, Windows Terminal, PowerShell 7 and Python 3.13 with Tcl/Tk. The build uses the 64-bit .NET Framework 4.x C# compiler and WPF assemblies supplied with Windows. Install [FFmpeg](https://ffmpeg.org/download.html) and make sure `ffmpeg.exe` is on PATH.

Run these commands from the repository root in PowerShell 7.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\build.ps1
```

The build produces `dist\Claude-reader.exe`, `TerminalBridge.exe`, `SelectionBridge.exe` and `browser\ReadSelection.exe`. The player bundles its Python runtime and `SelectionBridge.exe`. The Claude hook still uses your Python installation.

## Set up local speech

Download [Piper for Windows x64, release 2023.11.14-2](https://github.com/rhasspy/piper/releases/tag/2023.11.14-2). Download both the `.onnx` model and `.onnx.json` configuration for [Swedish NST medium](https://huggingface.co/rhasspy/piper-voices/tree/main/sv/sv_SE/nst/medium) and [US English Lessac medium](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium). Keep the DLLs and language data from the Piper archive alongside the executable.

```text
%LOCALAPPDATA%\Claude Reader\piper-nst\
  piper\
    piper.exe
    espeak-ng-data\
    ...
  sv_SE-nst-medium.onnx
  sv_SE-nst-medium.onnx.json
  en_US-lessac-medium.onnx
  en_US-lessac-medium.onnx.json
```

## Install the player

For a fresh installation, copy the player, hook, speech rules and terminal bridge to your profile.

```powershell
$app = Join-Path $env:LOCALAPPDATA 'Claude Reader\app'
$hooks = Join-Path $env:USERPROFILE '.claude\hooks'
New-Item -ItemType Directory -Force -Path $app,$hooks | Out-Null
Copy-Item dist\Claude-reader.exe -Destination $app
Copy-Item reader_hook.py,reader_paths.py,speech_sv.json,speech_en.json,terminal_tabs.py,TerminalBridge.exe -Destination $hooks
Start-Process (Join-Path $app 'Claude-reader.exe')
```

### Updating an existing installation

Close the player and back up the existing app and hook files. To upgrade from 1.5 or later, replace the player executable, including any desktop copy. The browser extension and Claude hook are unchanged. If running from source, keep `tempo_audio.py`, `desktop_selection.py`, `speed_wheel.py` and the compiled `SelectionBridge.exe` beside `reader_widget.pyw`.

For versions before 1.5, also copy both updated speech rule files and `reader_hook.py` to the hooks directory. Previously cached audio uses the old timing. The player regenerates it once for sources with prefetch enabled.

For versions before 1.3, place both Lessac files beside your existing NST model. Old text files may already contain expanded Swedish abbreviations. New responses are formatted for speech when the player chooses a voice.

When upgrading from version 1.1 or earlier, keep the original app directory under `%LOCALAPPDATA%\Claude-uppläsning`. Copy the hook files listed above. Update the Stop hook and any stop shortcut to use `reader_hook.py`. Run the browser installer again and reload the extension in your browser.

The player imports older preferences and tab bindings without changing the original files. It reuses existing response, voice and cache directories. The browser installer preserves the original extension path and ID.

### Claude Code

Merge this Stop hook into your existing Claude Code hook configuration. Replace `C:/Users/YOU` with your profile path. Keep any existing hooks. The command uses the Windows Python launcher.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "py -3.13 \"C:/Users/YOU/.claude/hooks/reader_hook.py\""
          }
        ]
      }
    ]
  }
}
```

Open an interactive Claude Code session in Windows Terminal and complete a prompt. Pick the tab in the widget and press play. The terminal bridge uses Windows UI Automation to track tab names and assign colors. See the [Claude Code hooks reference](https://code.claude.com/docs/en/hooks).

### Edge and Chrome

1. Run `.\browser\install.ps1` in PowerShell 7. It copies the extension files and registers the Native Messaging host for the current Windows user in Edge and Chrome.
2. Open `edge://extensions` or `chrome://extensions`, enable developer mode and select **Load unpacked**.
3. Choose the directory printed by the installer, normally `%LOCALAPPDATA%\Claude Reader\browser\extension`. Select text on a webpage and right-click **Read selection**.

The public key in the extension manifest keeps its ID stable for the local host registration.

## Keyboard controls

Press **Ctrl+Alt+R** in another app to read selected text, or **Ctrl+Alt+U** to bring up the player and use these keys.

| Key | Action |
| --- | --- |
| Space | Play or pause |
| Ctrl+V | Read copied text locally |
| R or click the duration | Show time left at the current speed once the full recording is ready |
| ← / → | Back or forward ten seconds |
| Home | Return to the start of the current recording |
| End | Stop playback and clear the current position |
| A / S / E | Automatic language detection / Swedish / English |
| − / + | Change speed |
| 0 | Reset speed to 1× |
| Tab to the speed wheel | Use ← / → to change speed and Enter or Space to reset it |
| ↓, ↑, Enter | Pick a source and return to the player. Press Space to play. |
| Type a name | Focus a matching source in the list without changing playback |
| Home / End, PgUp / PgDn in list | Move to the first or last source, or move by eight rows |
| ← / → in list | Move between a source and its prefetch control |
| Delete | Remove the focused temporary selection in the source list |
| Shift+F10 | Open sources and tools, or toggle tools while in the list |
| F1 / Esc | Show help or close the menu |

To add the optional global stop shortcut, assign **Ctrl+Alt+Q** to a Windows Start menu shortcut running `py -3.13 "C:/Users/YOU/.claude/hooks/reader_hook.py" --stop`.

## Tests

With the virtual environment activated, build the three helpers and run the test suite. Tests use synthetic text, mocked speech and hidden windows. The selection test uses an invisible WPF window and a private Windows message queue. It never registers global shortcuts. The pitch test uses FFmpeg to process a 440 Hz tone at all six speeds without playing it through the speakers.

```powershell
.\build.ps1 -TestsOnly
python -B tests/run_hidden.py
```

## License

The project's source code is available under the [MIT License](LICENSE). Piper, the voice model, FFmpeg and Python dependencies have their own licenses. This repository distributes source code and app icons. Check the upstream terms before redistributing binaries or voices.
