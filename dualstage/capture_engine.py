"""Windows real-time monitor and window capture engine for DualStage.

Uses ``mss`` for high-speed monitor capture and Win32 ``PrintWindow``
(``PW_RENDERFULLCONTENT``) with clean fallbacks for hardware-accelerated
windows (Chrome, VS Code, scrcpy, Electron apps, etc.).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

import mss
import numpy as np
import win32con
import win32gui
import win32process
import win32ui
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QImage

# Win32 / DWM API constants
PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002          # Captures DirectComposition / GPU-composited windows
DWMWA_EXTENDED_FRAME_BOUNDS = 9            # Visible window bounds excluding Win10/11 shadow margins
DWMWA_CLOAKED = 14                         # Non-zero for hidden UWP or other-virtual-desktop windows
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_user32 = ctypes.windll.user32
_dwmapi = ctypes.windll.dwmapi
_kernel32 = ctypes.windll.kernel32

# Friendly display names mapped from lowercase executable stems
_FRIENDLY_APP_NAMES: dict[str, str] = {
    "chrome": "Google Chrome",
    "msedge": "Microsoft Edge",
    "firefox": "Firefox",
    "brave": "Brave",
    "opera": "Opera",
    "code": "VS Code",
    "scrcpy": "scrcpy",
    "windowsterminal": "Windows Terminal",
    "powershell": "PowerShell",
    "pwsh": "PowerShell",
    "cmd": "Command Prompt",
    "explorer": "File Explorer",
    "figma": "Figma",
    "slack": "Slack",
    "discord": "Discord",
    "spotify": "Spotify",
    "obs64": "OBS Studio",
    "notion": "Notion",
    "postman": "Postman",
    "pycharm64": "PyCharm",
    "idea64": "IntelliJ IDEA",
    "studio64": "Android Studio",
    "winword": "Word",
    "excel": "Excel",
    "powerpnt": "PowerPoint",
}

# Windows desktop shell and transient system classes that should never appear in the picker
_EXCLUDED_WINDOW_CLASSES: set[str] = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "Windows.UI.Core.CoreWindow",
    "ForegroundStaging",
    "ApplicationManager_DesktopShellWindow",
    "MultitaskingViewFrame",
    "TaskListThumbnailWnd",
    "DV2ControlHost",
    "MsgrIMEWindowClass",
    "SysShadow",
    "Button",
    "tooltips_class32",
}


@dataclass(frozen=True)
class CropMargins:
    """Immutable pixel crop margins applied to captured BGRA frames."""

    top: int = 0
    bottom: int = 0
    left: int = 0
    right: int = 0

    def clamped_for(self, width: int, height: int, min_size: int = 32) -> tuple[int, int, int, int]:
        """Compute safe slice bounds guaranteed to retain at least ``min_size`` pixels.

        Args:
            width: Source frame width in pixels.
            height: Source frame height in pixels.
            min_size: Minimum remaining width and height to preserve after cropping.

        Returns:
            A 4-tuple ``(x0, y0, x1, y1)`` suitable for NumPy slicing ``arr[y0:y1, x0:x1]``.
        """
        left = max(0, min(self.left, max(0, width - min_size)))
        right = max(0, min(self.right, max(0, width - left - min_size)))
        top = max(0, min(self.top, max(0, height - min_size)))
        bottom = max(0, min(self.bottom, max(0, height - top - min_size)))
        return left, top, width - right, height - bottom


@dataclass
class SourceInfo:
    """Metadata describing a selectable physical monitor or open application window."""

    kind: str  # "monitor" or "window"
    source_id: str
    title: str
    width: int
    height: int
    monitor_index: Optional[int] = None
    hwnd: Optional[int] = None
    app_name: str = ""
    is_primary: bool = False
    thumbnail: Optional[QImage] = field(default=None, repr=False)

    @property
    def resolution_text(self) -> str:
        """Format source dimensions as ``"<width> × <height>"``.

        Returns:
            Human-readable resolution string.
        """
        return f"{self.width} × {self.height}"

    @property
    def subtitle(self) -> str:
        """Build a concise secondary label combining source type/app and resolution.

        Returns:
            Formatted subtitle string for display in source picker cards.
        """
        if self.kind == "monitor":
            tag = "Primary Display" if self.is_primary else "External Display"
            return f"{tag} · {self.resolution_text}"
        if self.app_name:
            return f"{self.app_name} · {self.resolution_text}"
        return self.resolution_text


def _get_process_name(hwnd: int) -> str:
    """Resolve a human-readable application name from a window handle's owning process.

    Uses ``PROCESS_QUERY_LIMITED_INFORMATION`` so it succeeds even for elevated
    or restricted processes where ``PROCESS_QUERY_INFORMATION`` would fail.

    Args:
        hwnd: Win32 window handle (``HWND``).

    Returns:
        Friendly application name if known, otherwise the executable stem, or ``""`` on failure.
    """
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return ""
        handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf_size = wintypes.DWORD(512)
            buf = ctypes.create_unicode_buffer(buf_size.value)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_size)):
                exe_name = os.path.splitext(os.path.basename(buf.value))[0]
                return _FRIENDLY_APP_NAMES.get(exe_name.lower(), exe_name)
        finally:
            _kernel32.CloseHandle(handle)
    except Exception:
        return ""
    return ""


def _is_window_cloaked(hwnd: int) -> bool:
    """Check whether Desktop Window Manager (DWM) marks a window as cloaked.

    Cloaked windows include suspended UWP apps and windows residing on other
    Windows virtual desktops that still report ``IsWindowVisible == True``.

    Args:
        hwnd: Win32 window handle (``HWND``).

    Returns:
        ``True`` if DWM reports a non-zero cloaked state, ``False`` otherwise.
    """
    try:
        cloaked = ctypes.c_int(0)
        hr = _dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _get_extended_frame_bounds(hwnd: int) -> Optional[tuple[int, int, int, int]]:
    """Query the visible DWM window bounds without invisible Win10/11 drop-shadow borders.

    Args:
        hwnd: Win32 window handle (``HWND``).

    Returns:
        ``(left, top, right, bottom)`` screen coordinates if available, else ``None``.
    """
    try:
        rect = wintypes.RECT()
        hr = _dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return None


def _is_capturable_window(hwnd: int, exclude_pid: Optional[int] = None) -> bool:
    """Determine whether ``hwnd`` is a real, visible, non-minimized user application window.

    Filters out DualStage itself, untitled windows, shell/system classes,
    floating tool windows, owned popups, cloaked DWM windows, and tiny windows (< 80px).

    Args:
        hwnd: Win32 window handle (``HWND``).
        exclude_pid: Optional process ID to exclude (typically DualStage's own PID).

    Returns:
        ``True`` if the window should be listed in the source picker.
    """
    if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
        return False
    if win32gui.IsIconic(hwnd):
        return False

    if exclude_pid is not None:
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == exclude_pid:
                return False
        except Exception:
            pass

    title = win32gui.GetWindowText(hwnd).strip()
    if not title:
        return False

    try:
        class_name = win32gui.GetClassName(hwnd)
    except Exception:
        return False
    if class_name in _EXCLUDED_WINDOW_CLASSES:
        return False

    ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    is_tool = bool(ex_style & win32con.WS_EX_TOOLWINDOW)
    is_app = bool(ex_style & win32con.WS_EX_APPWINDOW)
    if is_tool and not is_app:
        return False

    # Ignore owned popup dialogs unless explicitly marked as top-level app windows
    if win32gui.GetWindow(hwnd, win32con.GW_OWNER) and not is_app:
        return False

    if _is_window_cloaked(hwnd):
        return False

    try:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    except Exception:
        return False
    if (right - left) < 80 or (bottom - top) < 80:
        return False

    return True


def _create_mss() -> mss.base.MSSBase:
    """Create a thread-local ``mss`` screen-capture instance cleanly across ``mss`` versions.

    ``mss`` instances hold thread-local GDI handles on Windows and must be created
    inside the thread that uses them.

    Returns:
        An active ``mss.base.MSSBase`` context manager instance.
    """
    mss_cls = getattr(mss, "MSS", None)
    if mss_cls is not None:
        return mss_cls()
    return mss.mss()


def enumerate_monitors() -> list[SourceInfo]:
    """List all connected physical monitors exposed by ``mss``.

    Note that ``sct.monitors[0]`` is the combined virtual desktop bounding box,
    so physical monitors start at index 1.

    Returns:
        List of ``SourceInfo`` objects with ``kind="monitor"``.
    """
    monitors: list[SourceInfo] = []
    try:
        with _create_mss() as sct:
            for idx, mon in enumerate(sct.monitors[1:], start=1):
                is_primary = mon["left"] == 0 and mon["top"] == 0
                monitors.append(
                    SourceInfo(
                        kind="monitor",
                        source_id=f"monitor:{idx}",
                        title=f"Screen {idx}" + (" (Primary)" if is_primary else ""),
                        width=int(mon["width"]),
                        height=int(mon["height"]),
                        monitor_index=idx,
                        app_name="Monitor",
                        is_primary=is_primary,
                    )
                )
    except Exception:
        pass
    return monitors


def enumerate_windows(exclude_pid: Optional[int] = None) -> list[SourceInfo]:
    """Enumerate all capturable user windows in Windows Z-order.

    Args:
        exclude_pid: Process ID to skip; defaults to the current process (DualStage).

    Returns:
        List of ``SourceInfo`` objects with ``kind="window"``.
    """
    if exclude_pid is None:
        exclude_pid = os.getpid()

    windows: list[SourceInfo] = []

    def _callback(hwnd: int, _extra: object) -> bool:
        """Win32 ``EnumWindows`` callback collecting valid capturable windows."""
        if _is_capturable_window(hwnd, exclude_pid=exclude_pid):
            try:
                title = win32gui.GetWindowText(hwnd).strip()
                bounds = _get_extended_frame_bounds(hwnd) or win32gui.GetWindowRect(hwnd)
                width = max(1, bounds[2] - bounds[0])
                height = max(1, bounds[3] - bounds[1])
                app_name = _get_process_name(hwnd)
                windows.append(
                    SourceInfo(
                        kind="window",
                        source_id=f"window:{hwnd}",
                        title=title,
                        width=width,
                        height=height,
                        hwnd=hwnd,
                        app_name=app_name,
                    )
                )
            except Exception:
                pass
        return True

    try:
        win32gui.EnumWindows(_callback, None)
    except Exception:
        pass

    return windows


def enumerate_sources(exclude_pid: Optional[int] = None) -> tuple[list[SourceInfo], list[SourceInfo]]:
    """Enumerate both connected monitors and capturable open windows.

    Args:
        exclude_pid: Process ID to exclude from window results (defaults to current PID).

    Returns:
        Tuple ``(monitors, windows)`` of ``SourceInfo`` lists.
    """
    return enumerate_monitors(), enumerate_windows(exclude_pid=exclude_pid)


def _bgra_array_to_qimage(bgra: np.ndarray, crop: Optional[CropMargins] = None) -> Optional[QImage]:
    """Convert an ``(H, W, 4)`` BGRA NumPy buffer to an owned opaque ``QImage``.

    Args:
        bgra: 3D uint8 NumPy array in little-endian BGRA byte order.
        crop: Optional ``CropMargins`` applied via NumPy slicing before conversion.

    Returns:
        Detached ``QImage`` (``Format_RGB32``), or ``None`` if input is empty/invalid.
    """
    if bgra is None or bgra.size == 0 or bgra.ndim != 3 or bgra.shape[2] < 4:
        return None

    h, w, _ = bgra.shape
    if crop is not None and (crop.top or crop.bottom or crop.left or crop.right):
        x0, y0, x1, y1 = crop.clamped_for(w, h)
        bgra = bgra[y0:y1, x0:x1]
        h, w, _ = bgra.shape

    if w <= 0 or h <= 0:
        return None

    contiguous = np.ascontiguousarray(bgra)
    # Little-endian BGRA aligns with QImage.Format_RGB32 (0xffRRGGBB), ignoring zeroed GDI alpha.
    # Calling .copy() detaches QImage memory from the temporary NumPy buffer before returning.
    image = QImage(contiguous.data, w, h, w * 4, QImage.Format.Format_RGB32)
    return image.copy()


def capture_monitor_frame(
    sct: mss.base.MSSBase,
    monitor_index: int,
    crop: Optional[CropMargins] = None,
) -> Optional[QImage]:
    """Capture a single frame from a physical monitor using an active ``mss`` handle.

    Args:
        sct: Thread-local ``mss`` capture handle.
        monitor_index: 1-based monitor index into ``sct.monitors``.
        crop: Optional pixel margins to trim from the captured frame.

    Returns:
        Captured ``QImage``, or ``None`` if the index is out of range or capture fails.
    """
    try:
        if monitor_index < 1 or monitor_index >= len(sct.monitors):
            return None
        mon = sct.monitors[monitor_index]
        raw = sct.grab(mon)
        arr = np.frombuffer(raw.bgra, dtype=np.uint8).reshape((raw.height, raw.width, 4))
        return _bgra_array_to_qimage(arr, crop=crop)
    except Exception:
        return None


def capture_window_frame(
    hwnd: int,
    crop: Optional[CropMargins] = None,
    sct: Optional[mss.base.MSSBase] = None,
) -> Optional[QImage]:
    """Capture a single window frame via Win32 ``PrintWindow`` with multi-stage fallbacks.

    Capture order:
    1. ``PrintWindow(..., PW_RENDERFULLCONTENT)`` for DirectComposition/GPU windows.
    2. Legacy ``PrintWindow(..., 0)``.
    3. GDI ``BitBlt`` from the window DC.
    4. ``mss`` screen-region fallback when ``PrintWindow`` returns a blank black frame.

    Automatically trims invisible Win10/11 DWM drop-shadow borders before applying
    user-configured ``CropMargins``.

    Args:
        hwnd: Target Win32 window handle (``HWND``).
        crop: Optional user crop margins to apply after DWM border trimming.
        sct: Optional thread-local ``mss`` handle used for blank-frame screen-region fallback.

    Returns:
        Captured ``QImage``, or ``None`` if the window is minimized, invalid, or unreadable.
    """
    if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return None

    try:
        win_left, win_top, win_right, win_bottom = win32gui.GetWindowRect(hwnd)
    except Exception:
        return None

    width = win_right - win_left
    height = win_bottom - win_top
    if width <= 0 or height <= 0:
        return None

    hwnd_dc = None
    mfc_dc = None
    save_dc = None
    bitmap = None
    arr: Optional[np.ndarray] = None

    try:
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        if not hwnd_dc:
            return None
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(bitmap)

        hdc = save_dc.GetSafeHdc()
        # PW_RENDERFULLCONTENT captures DirectComposition/GPU windows (Chrome, Electron, scrcpy).
        ok = _user32.PrintWindow(wintypes.HWND(hwnd), wintypes.HDC(hdc), PW_RENDERFULLCONTENT)
        if not ok:
            ok = _user32.PrintWindow(wintypes.HWND(hwnd), wintypes.HDC(hdc), 0)
        if not ok:
            try:
                save_dc.BitBlt((0, 0), (width, height), mfc_dc, (0, 0), win32con.SRCCOPY)
                ok = 1
            except Exception:
                ok = 0

        if ok:
            bmp_info = bitmap.GetInfo()
            bmp_bytes = bitmap.GetBitmapBits(True)
            bw = bmp_info["bmWidth"]
            bh = bmp_info["bmHeight"]
            if bw > 0 and bh > 0 and len(bmp_bytes) == bw * bh * 4:
                arr = np.frombuffer(bmp_bytes, dtype=np.uint8).reshape((bh, bw, 4))
                # Fast strided check (~256x cheaper than full scan) for blank black frames
                if sct is not None and not arr[::16, ::16, :3].any():
                    arr = None
    except Exception:
        arr = None
    finally:
        # Release all Win32 GDI objects in reverse creation order to avoid handle leaks at 45 FPS
        try:
            if bitmap is not None:
                win32gui.DeleteObject(bitmap.GetHandle())
        except Exception:
            pass
        try:
            if save_dc is not None:
                save_dc.DeleteDC()
        except Exception:
            pass
        try:
            if mfc_dc is not None:
                mfc_dc.DeleteDC()
        except Exception:
            pass
        try:
            if hwnd_dc:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass

    # Trim invisible Win10/11 DWM drop-shadow margins by comparing GetWindowRect vs DWM bounds
    if arr is not None:
        ext = _get_extended_frame_bounds(hwnd)
        if ext is not None:
            ex_l, ex_t, ex_r, ex_b = ext
            dx0 = max(0, ex_l - win_left)
            dy0 = max(0, ex_t - win_top)
            dx1 = min(arr.shape[1], arr.shape[1] - max(0, win_right - ex_r))
            dy1 = min(arr.shape[0], arr.shape[0] - max(0, win_bottom - ex_b))
            if (dx1 - dx0) >= 32 and (dy1 - dy0) >= 32:
                arr = arr[dy0:dy1, dx0:dx1]

    # Fallback: capture the window's visible on-screen rectangle via mss if PrintWindow failed/blank
    if arr is None and sct is not None:
        try:
            bounds = _get_extended_frame_bounds(hwnd) or (win_left, win_top, win_right, win_bottom)
            region = {
                "left": bounds[0],
                "top": bounds[1],
                "width": max(1, bounds[2] - bounds[0]),
                "height": max(1, bounds[3] - bounds[1]),
            }
            raw = sct.grab(region)
            arr = np.frombuffer(raw.bgra, dtype=np.uint8).reshape((raw.height, raw.width, 4))
        except Exception:
            return None

    return _bgra_array_to_qimage(arr, crop=crop) if arr is not None else None


def capture_source_thumbnail(
    source: SourceInfo,
    max_width: int = 440,
    max_height: int = 250,
    sct: Optional[mss.base.MSSBase] = None,
) -> Optional[QImage]:
    """Capture and smoothly downscale a preview thumbnail for the source picker dialog.

    Args:
        source: Monitor or window ``SourceInfo`` descriptor.
        max_width: Maximum thumbnail width in pixels.
        max_height: Maximum thumbnail height in pixels.
        sct: Optional existing thread-local ``mss`` handle to reuse across multiple captures.

    Returns:
        Aspect-preserving scaled ``QImage``, or ``None`` if capture fails.
    """
    own_sct = sct is None
    if own_sct:
        sct = _create_mss()
    try:
        if source.kind == "monitor" and source.monitor_index is not None:
            img = capture_monitor_frame(sct, source.monitor_index)
        elif source.kind == "window" and source.hwnd is not None:
            img = capture_window_frame(source.hwnd, sct=sct)
        else:
            img = None

        if img is None or img.isNull():
            return None

        return img.scaled(
            max_width,
            max_height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    finally:
        if own_sct and sct is not None:
            sct.close()


class ThumbnailLoaderWorker(QThread):
    """Background worker thread that enumerates sources and streams preview thumbnails."""

    sources_enumerated = Signal(list, list)  # (monitors, windows)
    thumbnail_ready = Signal(str, QImage)    # (source_id, thumbnail)
    finished_all = Signal()

    def __init__(self, exclude_pid: Optional[int] = None, parent=None) -> None:
        """Initialize the thumbnail loader worker.

        Args:
            exclude_pid: Process ID to exclude from window enumeration (defaults to current PID).
            parent: Optional Qt parent ``QObject``.
        """
        super().__init__(parent)
        self._exclude_pid = exclude_pid if exclude_pid is not None else os.getpid()
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Signal the worker thread to abort enumeration or remaining thumbnail captures."""
        self._cancel_event.set()

    def run(self) -> None:
        """Enumerate monitors and windows, then emit preview thumbnails sequentially."""
        monitors, windows = enumerate_sources(exclude_pid=self._exclude_pid)
        if self._cancel_event.is_set():
            return
        self.sources_enumerated.emit(monitors, windows)

        with _create_mss() as sct:
            for src in monitors + windows:
                if self._cancel_event.is_set():
                    return
                thumb = capture_source_thumbnail(src, sct=sct)
                if self._cancel_event.is_set():
                    return
                if thumb is not None and not thumb.isNull():
                    self.thumbnail_ready.emit(src.source_id, thumb)

        if not self._cancel_event.is_set():
            self.finished_all.emit()


class CaptureWorker(QThread):
    """Dedicated background capture thread streaming live ``QImage`` frames at target FPS."""

    frame_ready = Signal(QImage)
    source_lost = Signal(str)

    def __init__(
        self,
        source: SourceInfo,
        crop: Optional[CropMargins] = None,
        target_fps: int = 45,
        parent=None,
    ) -> None:
        """Initialize a per-device live capture worker.

        Args:
            source: Monitor or window ``SourceInfo`` to stream.
            crop: Initial ``CropMargins`` applied to each captured frame.
            target_fps: Desired capture cadence, clamped to ``[10, 60]`` FPS.
            parent: Optional Qt parent ``QObject``.
        """
        super().__init__(parent)
        self.source = source
        self._target_fps = max(10, min(60, target_fps))
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._crop = crop or CropMargins()
        self._paused = False

    def set_crop(self, crop: CropMargins) -> None:
        """Update active crop margins thread-safely while streaming.

        Args:
            crop: New ``CropMargins`` to apply on subsequent frames.
        """
        with self._lock:
            self._crop = crop

    def set_paused(self, paused: bool) -> None:
        """Pause or resume frame capture without tearing down the worker thread.

        Args:
            paused: ``True`` to pause capture and hold the last frame, ``False`` to resume.
        """
        with self._lock:
            self._paused = paused

    def is_paused(self) -> bool:
        """Return whether the capture worker is currently paused.

        Returns:
            ``True`` if paused, ``False`` if actively capturing.
        """
        with self._lock:
            return self._paused

    def stop(self) -> None:
        """Signal the capture loop to exit immediately and wait up to 1.5 s for termination."""
        self._stop_event.set()
        if self.isRunning():
            self.wait(1500)

    def run(self) -> None:
        """Execute the paced capture loop until stopped or the underlying source disappears."""
        frame_interval = 1.0 / float(self._target_fps)
        consecutive_failures = 0

        with _create_mss() as sct:
            while not self._stop_event.is_set():
                with self._lock:
                    paused = self._paused
                    crop = self._crop

                if paused:
                    # Event.wait wakes immediately on stop() instead of blocking like time.sleep
                    self._stop_event.wait(0.05)
                    continue

                t0 = time.perf_counter()

                if self.source.kind == "monitor":
                    if self.source.monitor_index is None or self.source.monitor_index >= len(sct.monitors):
                        self.source_lost.emit("Monitor disconnected")
                        break
                    frame = capture_monitor_frame(sct, self.source.monitor_index, crop=crop)
                else:
                    hwnd = self.source.hwnd
                    if hwnd is None or not win32gui.IsWindow(hwnd):
                        self.source_lost.emit("Window closed")
                        break
                    if win32gui.IsIconic(hwnd):
                        # Hold the last rendered frame while the target window is minimized
                        self._stop_event.wait(0.12)
                        continue
                    frame = capture_window_frame(hwnd, crop=crop, sct=sct)

                if self._stop_event.is_set():
                    break

                if frame is not None and not frame.isNull():
                    consecutive_failures = 0
                    self.frame_ready.emit(frame)
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= 30:
                        self.source_lost.emit("Source unavailable")
                        break

                elapsed = time.perf_counter() - t0
                remaining = frame_interval - elapsed
                if remaining > 0.001:
                    self._stop_event.wait(remaining)
