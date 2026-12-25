# Pixel Cat

Lightweight, offline, privacy-preserving retro pixel-art desktop companion for Windows 10/11 built with Python 3.13, PySide6, pynput, Pillow, psutil, SQLite, and Windows `ctypes`.

## Demo

<!-- Replace this placeholder once you record a short GIF of Pixel Cat in action -->
> **Demo GIF Placeholder:** Add your recording at `docs/pixel_cat_demo.gif` and embed it here:
> `![Pixel Cat Demo](docs/pixel_cat_demo.gif)`

---

## Current Features

- **Transparent Floating Pet:** Borderless, always-on-top, non-focus-stealing pixel-art cat that lets normal mouse clicks pass through outside its sprite and spans multiple monitors.
- **Expressive Animations & Independent Tail:** Hand-crafted retro sprite states (`idle`, `blinking`, `walking`, `typing`, `sleeping`, `waking`, `happy`, `excited`, `curious`, `playful`, `affectionate`, `relaxed`, `sleepy`, `sad`, `annoyed`, `shy`, `confused`, `surprised`, `concerned`, `grooming`, `stretch`, `yawn`, `peek`, `pounce`, `skid`, `snip`, `drop`, `dizzy`, `dragging`, `settling`, `greeting`), independent tail overlay, and pixel effects (`heart`, `star`, `bolt`, `zzz`, `dust`, etc.).
- **Mood, Energy & 4 Personalities:** Selectable `Friendly`, `Lazy`, `Playful`, and `Sarcastic` personalities with mood transitions, energy recovery, petting, dragging, and context-aware speech bubbles that follow the cat.
- **Autonomous Life & Spatial Memory:** Weighted autonomous scheduler (grooming, edge-peeking, playing, resting) and learned favorite spots across monitors, avoiding fullscreen windows and workstation-lock interruptions.
- **Genuine UI & Window Awareness:** Reacts with messages and animations to actual buttons, links, tabs, tab/window open & close, minimize/maximize/restore, clipboard MIME type (`copy`/`cut`/`paste`), and OS notifications — while ignoring random clicks on empty areas or text.
- **Typing & Caret Companion:** Tracks typing cadence (`very_slow` to `very_fast`), anchors near the active caret/textbox without covering text, and stops within <1s when typing stops.
- **Auto Sleep & Battery Awareness:** Uses Windows `GetLastInputInfo` for idle sleep/wake, plus battery plug-in/plug-out detection and 5% / 10% charging & discharging milestone alerts.
- **Productivity Hub & Digital Wellbeing:**
  - **Pomodoro Timer** with hover floating HUD, monotonic timing, and Windows sleep/resume reconciliation.
  - **Task Manager** with priorities, categories, due dates, overdue tracking, and quick-add dialog.
  - **Local Calendar** with `.ics` import and timed reminders.
  - **Laptop Health Monitor** (battery, CPU, RAM, disk, optional temperature sensors).
  - **Live Statistics** tracking Digital Wellbeing (active screen time, idle/timeout time, active streak, breaks/sleeps), focus minutes, and daily tasks in SQLite.
- **Offline Command Box (`Ctrl+Shift+Space`):** Quick command palette opened via global shortcut (customizable in Settings), tray menu, or the `>_` button near the cat.

---

## Command Box Commands (100% Offline, Pattern-Matched)

Open the Command Box anytime using **`Ctrl+Shift+Space`** (configurable in **Settings → General → Command Box shortcut**), **Tray → Command Box...**, or the **`>_`** button on Pixel Cat (`Enter` runs, `Esc` closes):

| Category | Example Commands |
| --- | --- |
| **Help** | `help`, `?` |
| **Timed Reminders** | `remind me in 15 min to drink water`, `remind me in 1 hr to take a break`, `remind me at 6:30 pm to call home` |
| **Manage Reminders** | `show reminders`, `cancel reminder`, `cancel reminder water` *(always asks Yes/No confirmation)* |
| **Pomodoro Timer** | `start pomodoro`, `start pomodoro 30 min`, `start break`, `pause`, `resume`, `skip`, `stop`, `focus status`, `add 5 min` |
| **Tasks** | `add task revise DSA high`, `show tasks`, `overdue tasks`, `complete task DSA`, `delete task DSA` *(asks Yes/No confirmation)* |
| **Calendar & Reports** | `show my report`, `show stats`, `show calendar`, `add event Demo at 5:00 pm`, `exam countdown`, `laptop status`, `what time is it` |
| **Cat Controls** | `viva`, `chai break`, `personality playful` (`friendly`/`lazy`/`playful`/`sarcastic`), `dnd on`/`dnd off`, `sleep`, `wake up`, `settings` |

> Reminders are saved in SQLite (`custom_reminders`), survive restarts, fire missed alerts once on next startup, and show **`Done`** and **`Snooze`** buttons. Global hotkey registration uses Windows `RegisterHotKey` (`WM_HOTKEY`) — nothing typed outside the Command Box is read or recorded.

---

## Setup & Run (Windows)

```powershell
git clone https://github.com/Keval2347/Pixel-cat.git
cd Pixel-cat
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

### Building a Standalone Windows `.exe`

```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --name PixelCat --icon assets/icons/tray_active.png --add-data "assets;assets" --add-data "config/dialogues.json;config" --hidden-import=pynput.keyboard._win32 --hidden-import=pynput.mouse._win32 main.py
```

Running `dist\PixelCat.exe` stores your settings, mood/spatial memory, SQLite database, and logs separately in `%LOCALAPPDATA%\PixelCat\` (no personal data is bundled in the executable).

### Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

Automated Windows tests also run via GitHub Actions on `push` and `pull_request` (`.github/workflows/tests.yml`).

---

## Privacy Policy (Honest Local-Only Design)

Pixel Cat runs **100% offline** with **zero network calls, telemetry, or screenshots**.

### What the app reads (transiently in memory only)
- **Key timing & standard shortcuts:** Keypress timestamps, special-key category names (`CTRL`, `SHIFT`, `ENTER`, etc.), and shortcuts (`Ctrl+C/X/V/W/T/N`, `Alt+F4`) to drive typing speed animations and tab/clipboard reactions. **Typed characters and passwords are never read, stored, or logged.**
- **Window titles & window states:** Foreground window handle state (`IsIconic`, `IsZoomed`, fullscreen bounds) and transient foreground window titles (checked briefly for `"notification"` or `"new tab"` heuristics, never stored or logged).
- **Clipboard MIME type:** Inspects only whether the clipboard holds an `image`, `files`, or `text` — **never reads or saves clipboard text/contents**.
- **Click target type:** Uses Windows UI Automation (`IUIAutomation`) to read only the numeric `ControlType` (`Button`, `Hyperlink`, `TabItem`) under a click — **never reads button labels, link URLs, or text**.
- **System metrics:** Local CPU, RAM, disk, battery status, and Windows idle duration (`GetLastInputInfo`).

### What the app saves locally on disk (gitignored personal files)
- `config/settings.json` — User preferences and feature toggles.
- `config/memory.json`, `config/spatial_memory.json`, `config/adaptive_prefs.json` — Cat mood, energy, favorite desktop coordinates, and interaction counts.
- `data/pixel_cat.db` — Local SQLite database storing your Pomodoro history, tasks, calendar events, and daily Digital Wellbeing active/idle counters.
- `logs/pixel_cat.log` — Diagnostic lifecycle logs (startup, shutdown, errors, state transitions).

---

## Idle Resource Footprint

Measured locally on **Windows 11** (`Windows-11-10.0.26300-SP0`, 12 logical CPUs) across the full `main.py` process tree (10 samples at 1-second intervals after 4 seconds of startup settle):

| Metric | Idle Measurement |
| --- | --- |
| **CPU Usage (Idle)** | **0.00% avg** (min 0.00%, max 0.00%) |
| **RAM (Working Set / RSS)** | **90.0 MB avg** (89.8–90.1 MB, including PySide6/Qt shared runtime) |
| **Private Memory** | **44.1 MB avg** |

> Adaptive frame rates pause the 60 FPS physics loop when stationary, keeping idle CPU near zero.
