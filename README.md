# KillEcho

KillEcho is a Windows companion app for Valve's **Deadlock**. It watches a region of the kill feed for the selected hero's portrait and sends a customizable message in all-chat when it detects a match.

[**Download KillEcho for Windows**](https://github.com/PHPacheco/KillEcho/releases/latest)

![KillEcho main window with a hero selected, detection-region controls, and the event feed](docs/images/main-window.jpg)

## Get started

1. In the latest release, download `KillEcho.exe` and open it on 64-bit Windows 10 or 11. The executable includes Python and the runtime dependencies.
2. In KillEcho, choose your hero. Under **Options**, match **Chat hotkey** to your Deadlock all-chat shortcut. The default is `Shift+Enter`.
3. Set the **Detection Region** around the kill feed. Use **Show Scan Area** to verify the whole portrait fits inside the outline. Keep the region as tight as practical to reduce false matches.
4. Run **Test Scan** with and without the hero portrait visible. If needed, adjust **Template height** and **Detection Confidence** in **Options**.
5. Select **Start Echo**, then return focus to Deadlock. Stop with the **Stop** button or `Ctrl+Shift+F12`.

<img src="docs/images/options-window.jpg" alt="KillEcho Options window showing the chat shortcut, template height, confidence, and message order" width="440">

## Customize messages

Select a hero and choose **Open Message File**. Save one message per line in UTF-8. KillEcho reloads the file after saving, skips blank and duplicate lines, and defaults to a limit of 220 characters per message. In **Options**, choose **Random** to shuffle messages or **Sequential** to follow the file order.

The executable stores settings, editable messages, and logs under `%APPDATA%\KillEcho`. Existing message files survive updates. KillEcho processes screenshots locally and leaves message text out of its logs.

## How it was built

KillEcho grew out of [Meeyatta's Vena-Talk](https://github.com/Meeyatta/Vena-Talk), which sent a chat line when Venator appeared in the kill feed. KillEcho expanded the idea to multiple heroes, editable messages, and a calibration interface. It uses Python and Tkinter for the desktop app, OpenCV template matching for portrait detection, and PyInstaller for the standalone Windows build.

<details>
<summary>Build from source on Windows</summary>

Use 64-bit Python 3.13 with Tcl/Tk. From the repository root in PowerShell, run the following commands.

```powershell
py -3.13 -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install -r requirements-dev.txt
.\build.ps1
```

The resulting executable is `dist\KillEcho.exe`.

</details>

## Credits and terms

KillEcho is an independent project. Check the game's and platform's rules before using chat automation. See [LICENSE](LICENSE) for the project's terms and [NOTICE.md](NOTICE.md) for upstream, font, and game asset credits.
