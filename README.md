# DualStage

## Overview

DualStage is a Windows desktop application built with PySide6 that displays a live desktop screen or window alongside a live mobile screen (such as a `scrcpy` window) inside frameless laptop and smartphone device viewports. It captures monitors and individual windows at up to 45 FPS on background worker threads, supports live edge cropping to hide browser chrome and the Windows taskbar, and runs in borderless fullscreen for live technical demos and recordings.

![DualStage application interface](assets/preview.png)

## Technical Architecture

The application separates Win32/DWM screen capture from Qt GUI painting using dedicated `QThread` workers that emit `QImage` frames across Qt queued signals.

```mermaid
flowchart LR
    Picker["SourcePickerDialog (source_picker.py)"] -->|Spawn on open| ThumbWorker["ThumbnailLoaderWorker (QThread)"]
    ThumbWorker -->|Monitor/Window snapshots| WinAPI["Win32 / DWM / mss"]
    Picker -->|Selected SourceInfo| App["DualStageWindow (app.py)"]

    App -->|Per-slot worker| CapWorker["CaptureWorker (QThread)"]
    WinAPI -->|BGRA buffers ~45 FPS| CapWorker
    CapWorker -->|CropMargins slice + Format_RGB32| Frames["LaptopFrameWidget & PhoneFrameWidget (device_frames.py)"]

    Controls["FloatingControlBar & CropPopover (control_bar.py)"] -->|Crop, Fit Mode, Pause, Swap| App
    Controls <-->|Load/Save JSON| Config[("config.json")]
```

### Module Layout

| Path | Responsibility |
| --- | --- |
| `main.py` | Thin entry point (`python main.py`) |
| `dualstage/__main__.py` | Module entry point (`python -m dualstage`) |
| `dualstage/app.py` | Main window (`DualStageWindow`), stream lifecycle, global event filter, keyboard shortcuts, and studio backdrop rendering |
| `dualstage/capture_engine.py` | Monitor/window enumeration, Win32 `PrintWindow` + `mss` capture pipeline, DWM border trimming, NumPy cropping, and `QThread` workers |
| `dualstage/device_frames.py` | Custom-painted laptop and smartphone widgets, `QPainterPath` rounded viewport clipping, cover/contain scaling, and inline-editable labels |
| `dualstage/source_picker.py` | Frameless source picker dialog with asynchronous thumbnail loading and live text filtering |
| `dualstage/control_bar.py` | Auto-hiding bottom control bar (`QPropertyAnimation`), per-device crop/aspect popover, and `ConfigStore` JSON persistence |
| `dualstage/theme.py` | Color tokens, cached system font resolution, drop shadow helpers, and global QSS stylesheet |

## Key Features / Challenges Solved

- **Hardware-accelerated window capture with multi-stage fallback**: Captures GPU-composited windows (Chrome, Edge, VS Code, Electron, `scrcpy`) via Win32 `PrintWindow` with `PW_RENDERFULLCONTENT`, falling back through legacy `PrintWindow`, GDI `BitBlt`, and `mss` screen-region capture whenever a strided pixel check (`arr[::16, ::16, :3]`) detects a blank frame.
- **DWM shadow border trimming and window filtering**: Queries `DwmGetWindowAttribute` (`DWMWA_EXTENDED_FRAME_BOUNDS` and `DWMWA_CLOAKED`) to strip invisible Windows 10/11 drop-shadow margins from captured bitmaps and exclude shell windows, tool windows, and cloaked UWP/virtual-desktop windows.
- **Non-blocking multi-threaded capture and clean shutdown**: Runs each active stream in an isolated `CaptureWorker(QThread)` paced to ~45 FPS and loads picker previews asynchronously via `ThumbnailLoaderWorker`. Both workers use `threading.Event` for immediate cancellation, hold the last frame while a target window is minimized, and reset the slot cleanly if a window closes or a monitor disconnects.
- **Live edge cropping (Clean Mode) and aspect rendering**: Applies clamped `CropMargins` slices directly on the BGRA NumPy buffer prior to `QImage.Format_RGB32` conversion (avoiding GDI zero-alpha transparency artifacts), paired with live `cover` / `contain` scaling inside anti-aliased `QPainterPath` rounded viewports.
- **Auto-hiding overlay and local state persistence**: Fades the floating control bar out after 2.5 s of pointer inactivity via `QGraphicsOpacityEffect` + `QPropertyAnimation`, and persists custom device labels, crop margins, and fit modes in a gitignored `config.json`.

## Tech Stack

- **Language**: Python 3.10+
- **UI Framework**: PySide6 (Qt 6 Widgets, `QPainter`, `QThread`, QSS)
- **Capture & OS Integration**: `mss` (monitor capture and region fallback), `pywin32` + `ctypes` (`user32`, `dwmapi`, `kernel32` Win32/DWM APIs)
- **Frame Processing**: NumPy (zero-copy buffer views, clamped margin slicing, strided blank-frame detection)

## How to Run

### Requirements

- Windows 10 or 11 (64-bit) — relies on Win32 GDI/DWM APIs
- Python 3.10 or newer
- Optional: [`scrcpy`](https://github.com/Genymobile/scrcpy) for mirroring an Android device (recommended: `scrcpy --window-borderless`)

### Setup

```powershell
git clone https://github.com/IlayOr-Chen/dualstage.git
cd dualstage
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Launch

```powershell
python main.py
```

Alternatively, run as a Python module or install in editable mode:

```powershell
python -m dualstage
```

```powershell
pip install -e .
dualstage
```

### Controls

| Input | Action |
| --- | --- |
| Click empty device / hover -> `Change Source` | Open the source picker modal for that slot |
| Double-click `Desktop` / `Mobile` label | Edit device header label inline (saved to `config.json`) |
| `Clean Mode` (bottom dock) | Toggle desktop top/bottom crop preset (default: `85 px` top, `48 px` bottom) |
| `Crop & Fit` (bottom dock) | Adjust per-device `Top/Bottom/Left/Right` crop sliders and `Fill`/`Fit` mode |
| `Space` | Pause or resume active capture streams |
| `F11` | Toggle borderless fullscreen |
| `Esc` | Close active popover or exit fullscreen |

## License

MIT — see [LICENSE](LICENSE).
