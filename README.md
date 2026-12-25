# Pixel Cat (Phase 1: Basic Life)

Lightweight, privacy-preserving retro pixel-art desktop companion for Windows 10/11 built with Python 3.13, PySide6, pynput, Pillow, and Windows `ctypes`.

## Features (Phase 1)

- **Transparent Floating Pet**: Borderless, always-on-top, non-focus-stealing pixel-art cat that does not block clicks outside its sprite.
- **12 Sprite Animations**: `idle`, `blinking`, `happy`, `confused`, `surprised`, `typing`, `sleeping`, `waking`, `walking`, `dragging`, `greeting`, `concerned`.
- **Local Activity Reactions**: Eye-tracking towards the cursor, occasional playful cursor reactions, and click responses.
- **Privacy-Safe Typing Reactions**: Reacts to typing cadence (`very_slow` to `very_fast`) and shows generic or special key badges (`CTRL`, `SHIFT`, `ALT`, `ENTER`, `SPACE`, etc.) without ever reading or storing typed characters.
- **Automatic Sleep & Wake-Up**: Uses Windows `GetLastInputInfo` to transition through sleepy -> sleeping -> waking and greets you after long absences.
- **Time-Aware Greetings & Reminders**: Morning/afternoon/evening/night greetings and gentle break/water reminders respecting quiet hours and fullscreen apps.
- **System Tray & Settings**: Show/Hide, Settings dialog, and Exit, persisted in `config/settings.json`.

## Setup & Run

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
