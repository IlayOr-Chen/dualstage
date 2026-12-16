# DualStage

A sleek, lightweight Windows desktop application built with **PySide6** that showcases a live **Laptop** screen alongside a **Smartphone** screen side-by-side inside realistic dark-titanium device frames.

Designed with a distraction-free **"Dark Obsidian Studio"** aesthetic for live demos, classroom presentations, product walkthroughs, and screen recordings — zero browser toolbars, zero "Stop sharing" banners, and zero Windows taskbar clutter.

---

## Key Features

- **Dark Obsidian Studio Stage** — Deep dark-slate studio backdrop (`#070B14` → `#0F172A`) with subtle radial ambient glow (indigo/cyan behind the Ultrabook, soft teal behind the Smartphone) and realistic ultra-thin anodized bezels.
- **Maximized Screen Real Estate (~74% / ~24% Split)** — Generous Ultrabook display (with webcam dot and slim bottom lip, no bulky keyboard base) paired with a flagship Smartphone frame (with Dynamic Island), occupying ~85–90% of viewport height.
- **Zoom-Style Visual Source Picker** — Click inside any empty screen or click **Change Source** to browse live snapshot thumbnail cards of all connected **Screens / Monitors** and **Open Windows** (Chrome, `scrcpy`, VS Code, etc.) with instant search and single-click sharing.
- **Smart Crop / Clean Mode** — One-click **Clean Mode** automatically trims top browser tabs/title bars (`85 px`) and the Windows taskbar (`48 px`) on the Desktop display, plus collapsible `Top / Bottom / Left / Right` fine-tuning sliders and **Fill (Cover)** / **Fit (Contain)** aspect modes.
- **Smooth Multi-Threaded Windows Capture** — Dedicated `QThread` capture workers keep the UI responsive at ~45 FPS using `mss` for monitors and Win32 `PrintWindow` (`PW_RENDERFULLCONTENT`) with clean fallbacks for hardware-accelerated apps like Chrome and `scrcpy`.
- **Auto-Hiding Glass Control Bar & Borderless Fullscreen** — Floating translucent pill dock fades out after 2.5 seconds of mouse inactivity and wakes smoothly on movement; toggle distraction-free borderless fullscreen with `F11`.
- **Inline Editable Labels & Local Config** — Double-click **Desktop** or **Mobile** to rename them inline; custom labels, crop presets, and fit modes persist automatically in a local `config.json`.

---

## Architecture & Live Data Flow

```mermaid
flowchart LR
    User(["Presenter"]) -->|Click screen or Change Source| Picker["SourcePickerDialog\n(source_picker.py)"]
    Picker -->|Async snapshots| ThumbWorker["ThumbnailLoaderWorker\n(QThread)"]
    ThumbWorker -->|Monitors: mss\nWindows: PrintWindow| WinAPI["Windows Display &\nDWM / GDI APIs"]
    Picker -->|Single-click selection| Stage["DualStageWindow\n(main.py)"]

    Stage -->|Spawn per-slot thread| CapWorker["CaptureWorker\n(capture_engine.py)"]
    WinAPI -->|BGRA frames ~45 FPS| CapWorker
    CapWorker -->|Apply live CropMargins\n& RGB32 QImage| Frames["LaptopFrameWidget &\nPhoneFrameWidget\n(device_frames.py)"]

    Controls["FloatingControlBar &\nCropPopover\n(control_bar.py)"] -->|Clean Mode, Sliders,\nFit Mode, Pause, Swap| Stage
    Controls <-->|Persist labels & presets| Config[("config.json")]
```

---

## Installation & Virtual Environment Setup (Windows)

### Prerequisites
- **Windows 10 / 11** (64-bit)
- **Python 3.10+** installed and available on `PATH`

### 1. Clone the repository
```powershell
git clone https://github.com/IlayOr-Chen/dualstage.git
cd dualstage
```

### 2. Create and activate a virtual environment (`.venv`)

**PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> **Tip:** If PowerShell blocks script execution, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or run Python directly via `.\.venv\Scripts\python.exe`.

**Command Prompt (CMD):**
```bat
python -m venv .venv
.venv\Scripts\activate.bat
```

### 3. Install dependencies
```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 4. Launch DualStage
```powershell
python main.py
```

---

## Usage & Controls

| Action / Control | Shortcut / Trigger | Description |
|---|---|---|
| **Borderless Fullscreen** | `F11` (or **Fullscreen** button) | Hides window title bar & Windows taskbar completely |
| **Exit Fullscreen / Close Popover** | `Esc` | Closes open popover first, or exits fullscreen |
| **Pause / Resume Streams** | `Space` (or **Pause** button) | Freezes/resumes live capture on both devices |
| **Pick a Source** | Click empty screen or hover → **Change Source** | Opens Zoom-style visual picker modal |
| **Rename Device Label** | Double-click **Desktop** / **Mobile** | Inline edit saved automatically to `config.json` |
| **Clean Mode** | **Clean Mode** pill on bottom dock | Toggles smart crop (`Top: 85px`, `Bottom: 48px` default on Desktop) |
| **Fine-Tune Crop & Aspect** | **Crop & Fit** button on bottom dock | Opens per-device `Top/Bottom/Left/Right` sliders & `Fill`/`Fit` toggle |
| **Swap Devices** | **Swap** button on bottom dock | Swaps active streams between Laptop and Phone |
| **Clear Streams** | **Clear** button (dock or popover) | Stops active capture and returns to empty state |

### Recommended Live Demo Setup (`Chrome` + `scrcpy`)
1. Open your web app or slide deck in Chrome/Edge (or VS Code) and connect your phone via [`scrcpy`](https://github.com/Genymobile/scrcpy) (tip: `scrcpy --window-borderless` looks razor-sharp inside the Phone frame).
2. Run `python main.py` and press **`F11`** for borderless fullscreen.
3. Click the **Desktop** mockup → single-click your browser/monitor → ensure **Clean Mode** is **On** to hide tabs & taskbar.
4. Click the **Mobile** mockup → single-click the `scrcpy` window.
5. Move the mouse away — after 2.5 seconds the floating glass dock smoothly fades out for a pure studio presentation.

---

## Project Structure

| File | Purpose |
|---|---|
| `main.py` | Application entry point, Dark Obsidian Studio stage, stream lifecycle, and shortcuts |
| `theme.py` | Color palette tokens, font resolution, shadow helpers, and global QSS stylesheet |
| `device_frames.py` | Custom `LaptopFrameWidget` and `PhoneFrameWidget` with painted bezels, rounded `QPainterPath` clipping, hover overlay, and inline editable labels |
| `source_picker.py` | Zoom-style glassmorphic modal with live monitor & window thumbnails, search filter, and one-click sharing |
| `capture_engine.py` | Threaded Windows capture (`mss` + Win32 `PrintWindow`), DWM border trimming, window filtering, thumbnails, and live cropping |
| `control_bar.py` | Auto-hiding floating glass dock, collapsible **Crop & Fit** popover, and `config.json` persistence |
| `requirements.txt` | Exact Python package dependencies (`PySide6`, `mss`, `pywin32`, `numpy`) |

---

## Troubleshooting

- **Target window looks cropped or still shows a title bar:** Click **Crop & Fit → Fine-Tune Crop (px)** and adjust the `Top` / `Bottom` / `Left` / `Right` sliders live — changes take effect immediately and save automatically to `config.json`.
- **Window minimized:** DualStage safely holds the last frame while a captured window is minimized and resumes automatically when restored. If the window is closed, the slot gracefully returns to the empty state.
- **Resetting saved settings:** Click **Reset Crop** inside the **Crop & Fit** popover, or delete the local `config.json` file.
