# Claude Reader

A compact Windows player that reads Claude Code responses and selected browser text aloud in Swedish. The floating controls stay above other windows. Playback starts as soon as the first audio clip is ready.

The interface is in Swedish. This is an independent community project.

## What you can do

- Hover over the arrow to pick a Windows Terminal tab, or click it to cycle through sources.
- Pause and resume, jump ten seconds in either direction, and adjust playback from 0.75× to 2×.
- Right-click Play to see elapsed time. Once the full recording is ready, click or drag the timeline to seek without changing the pause state.
- Switch Claude tabs and press Play to continue the same answer. The player remembers your position for this session. A new answer starts at the beginning.
- Enable prefetch per source or turn on autoplay for the selected source.
- Select text in Edge or Chrome and choose **Läs markering**. Return to the previous source to resume paused audio.

## Privacy and voices

The default voice is Swedish NST through Piper on your computer. If synthesis fails for a Claude response, the app sends the failed clip and remaining clips to Microsoft through edge-tts. This also applies to background prefetch and autoplay. For browser selections, Microsoft fallback is **off by default** and can be enabled in the extension settings.

The Claude Code Stop hook reads the latest answer and may read the session transcript locally. It writes plain text under `%USERPROFILE%\Desktop\Uppläsning`. The app stores preferences, logs and tab associations under `%USERPROFILE%\.claude\hooks`. Prefetched audio and the temporary browser queue live under `%LOCALAPPDATA%\Claude-uppläsning`. The browser extension passes the selection and page title through a Windows Native Messaging host. The widget removes a queued file when it receives it.

## Build on Windows

Tested with Windows 11 x64, Windows Terminal, PowerShell 7 and Python 3.13 with Tcl/Tk. The build uses the 64-bit .NET Framework 4.x C# compiler and WPF assemblies supplied with Windows. Install [FFmpeg](https://ffmpeg.org/download.html) and make sure `ffmpeg.exe` is on PATH.

Run these commands from the repository root in PowerShell 7.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\build.ps1
```

The build produces `dist\Claude-reader.exe`, `las_upp_terminal.exe` and `webb\LasMarkering.exe`. The app bundles the Python runtime for the player. The Claude hook still uses your Python installation.

## Set up local speech

Download [Piper for Windows x64, release 2023.11.14-2](https://github.com/rhasspy/piper/releases/tag/2023.11.14-2) and the two [Swedish NST medium model files](https://huggingface.co/rhasspy/piper-voices/tree/main/sv/sv_SE/nst/medium). Keep the DLLs and language data from the Piper archive alongside the executable.

```text
%LOCALAPPDATA%\Claude-uppläsning\piper-nst\
  piper\
    piper.exe
    espeak-ng-data\
    ...
  sv_SE-nst-medium.onnx
  sv_SE-nst-medium.onnx.json
```

## Install the player

For a fresh installation, copy the built player and hook files to your user profile. For an update, close the player and back up your existing hook files first.

```powershell
$app = Join-Path $env:LOCALAPPDATA 'Claude-uppläsning\app'
$hooks = Join-Path $env:USERPROFILE '.claude\hooks'
New-Item -ItemType Directory -Force -Path $app,$hooks | Out-Null
Copy-Item dist\Claude-reader.exe -Destination $app
Copy-Item las_upp.py,las_upp_terminal.py,las_upp_terminal.exe -Destination $hooks
Start-Process (Join-Path $app 'Claude-reader.exe')
```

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
            "command": "py -3.13 \"C:/Users/YOU/.claude/hooks/las_upp.py\""
          }
        ]
      }
    ]
  }
}
```

Open an interactive Claude Code session in Windows Terminal and complete a prompt. Pick the tab in the widget and press play. The terminal bridge uses Windows UI Automation to track tab names and assign colors. See the [Claude Code hooks reference](https://code.claude.com/docs/en/hooks).

### Edge and Chrome

1. Run `.\webb\installera.ps1` in PowerShell 7. It copies the extension files and registers the Native Messaging host for the current Windows user in Edge and Chrome.
2. Open `edge://extensions` or `chrome://extensions`, enable developer mode and select **Load unpacked**.
3. Choose `%LOCALAPPDATA%\Claude-uppläsning\webb\tillagg`. Select text on a webpage and right-click **Läs markering**.

The public key in the extension manifest keeps its ID stable for the local host registration.

## Keyboard controls

Press **Ctrl+Alt+U** to bring up the player, then use these keys.

| Key | Action |
| --- | --- |
| Space | Play or pause |
| ← / → | Back or forward ten seconds |
| Home | Return to the start of the current recording |
| − / + | Change speed |
| ↓, ↑, Enter | Open the source list, navigate and select |
| Delete | Remove the focused browser selection in the source list |
| Shift+F10 | Open all controls |
| F1 / Esc | Show help or close the menu |

To add the optional global stop shortcut, assign **Ctrl+Alt+Q** to a Windows Start menu shortcut running `py -3.13 "C:/Users/YOU/.claude/hooks/las_upp.py" --stopp`.

## Tests

With the virtual environment activated, build the two helpers and run the test suite. Tests use synthetic text, mocked speech and hidden windows.

```powershell
.\build.ps1 -TestsOnly
python -B tests/prova_app_dolt.py
```

## License

The project's source code is available under the [MIT License](LICENSE). Piper, the voice model, FFmpeg and Python dependencies have their own licenses. This repository distributes source code and app icons. Check the upstream terms before redistributing binaries or voices.
