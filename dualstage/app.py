"""DualStage — Dark Obsidian Studio live dual-device showcase application."""

from __future__ import annotations

import math
import sys
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QKeyEvent, QLinearGradient, QPainter, QRadialGradient
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from .capture_engine import CaptureWorker, SourceInfo
from .control_bar import ConfigStore, CropPopover, DeviceProfile, FloatingControlBar
from .device_frames import LaptopFrameWidget, PhoneFrameWidget
from .source_picker import SourcePickerDialog
from .theme import Palette, build_app_stylesheet, make_font, resolve_ui_font_family


class LiveStatusBadge(QWidget):
    """Translucent top-corner ``LIVE`` / ``PAUSED`` status pill with a pulsing indicator dot."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        """Initialize the status badge and start its 45 ms pulse animation timer.

        Args:
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self._phase: float = 0.0
        self._paused: bool = False
        self.setFixedHeight(28)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 0, 12, 0)
        layout.setSpacing(0)

        self._label = QLabel("LIVE", self)
        self._label.setFont(make_font(9, QFont.Weight.Bold))
        self._label.setStyleSheet(
            "color: rgba(241, 245, 249, 0.90); letter-spacing: 1.6px; background: transparent;"
        )
        layout.addWidget(self._label)
        self.adjustSize()

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_paused(self, paused: bool) -> None:
        """Switch between pulsing ``LIVE`` mode and steady amber ``PAUSED`` mode.

        Args:
            paused: ``True`` to pause animation and display ``PAUSED``, ``False`` for live pulse.
        """
        self._paused = paused
        self._label.setText("PAUSED" if paused else "LIVE")
        if paused:
            # Stop timer while paused to eliminate idle repaints
            self._timer.stop()
            self._phase = 0.0
        else:
            self._timer.start()
        self.adjustSize()
        self.update()

    def _tick(self) -> None:
        """Advance the sinusoidal pulse phase and schedule a repaint while visible."""
        win = self.window()
        if not self.isVisible() or (win is not None and win.isMinimized()):
            return
        self._phase = (self._phase + 0.14) % math.tau
        self.update()

    def paintEvent(self, event) -> None:
        """Paint the rounded pill background, soft halo, and core broadcast indicator dot.

        Args:
            event: Qt paint event.
        """
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setBrush(QColor(13, 20, 36, 185))
        painter.setPen(QColor(148, 163, 184, 48))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

        pulse = 0.5 + 0.5 * math.sin(self._phase)
        dot_color = QColor(Palette.PAUSED_DOT if self._paused else Palette.LIVE_DOT)
        cx = 14.0
        cy = self.height() / 2.0

        # Soft pulsing halo
        halo = QColor(dot_color)
        halo.setAlpha(int(35 + 85 * pulse))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), 4.5 + 2.4 * pulse, 4.5 + 2.4 * pulse)

        # Core indicator dot
        core = QColor(dot_color)
        core.setAlpha(int(195 + 60 * pulse))
        painter.setBrush(core)
        painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)


class DualStageWindow(QWidget):
    """Main application stage hosting side-by-side Laptop (~74%) and Phone (~24%) viewports."""

    def __init__(self) -> None:
        """Initialize saved profiles, device frames, floating overlays, and global event filter."""
        super().__init__()
        self.setWindowTitle("DualStage")
        self.setMinimumSize(1024, 620)
        self.resize(1480, 880)
        self.setMouseTracking(True)

        self._config_store = ConfigStore()
        self._profiles: dict[str, DeviceProfile] = self._config_store.load()
        self._workers: dict[str, Optional[CaptureWorker]] = {"laptop": None, "phone": None}
        self._paused: bool = False

        self._build_ui()
        self._build_overlays()
        self._apply_saved_profiles()

        # App-wide event filter wakes the auto-hiding dock on mouse moves and closes the crop popover on outside clicks
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def _build_ui(self) -> None:
        """Construct the top status header and the 74%/24% side-by-side device stage."""
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 14, 24, 18)
        root.setSpacing(6)

        # Minimal top studio header row
        top_row = QHBoxLayout()
        top_row.setContentsMargins(4, 0, 4, 0)

        self._live_badge = LiveStatusBadge(self)
        top_row.addWidget(self._live_badge, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        top_row.addStretch(1)

        self._wordmark = QLabel("DualStage", self)
        self._wordmark.setFont(make_font(11, QFont.Weight.DemiBold))
        self._wordmark.setStyleSheet(
            "color: rgba(148, 163, 184, 0.48); letter-spacing: 0.8px; background: transparent;"
        )
        top_row.addWidget(self._wordmark, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top_row, 0)

        # Main side-by-side dual-device stage (~74% Laptop | ~24% Phone)
        stage_row = QHBoxLayout()
        stage_row.setContentsMargins(4, 2, 4, 4)
        stage_row.setSpacing(22)

        self.laptop_frame = LaptopFrameWidget(self._profiles["laptop"].label, self)
        self.phone_frame = PhoneFrameWidget(self._profiles["phone"].label, self)

        stage_row.addWidget(self.laptop_frame, 74)
        stage_row.addWidget(self.phone_frame, 24)
        root.addLayout(stage_row, 1)

        self.laptop_frame.pick_source_requested.connect(lambda: self.open_source_picker("laptop"))
        self.phone_frame.pick_source_requested.connect(lambda: self.open_source_picker("phone"))
        self.laptop_frame.title_changed.connect(lambda text: self._on_title_changed("laptop", text))
        self.phone_frame.title_changed.connect(lambda text: self._on_title_changed("phone", text))

    def _build_overlays(self) -> None:
        """Instantiate and wire the floating bottom control bar and crop/aspect popover."""
        self._control_bar = FloatingControlBar(self)
        self._crop_popover = CropPopover(self._profiles, self)

        self._control_bar.pick_laptop_requested.connect(lambda: self.open_source_picker("laptop"))
        self._control_bar.pick_phone_requested.connect(lambda: self.open_source_picker("phone"))
        self._control_bar.toggle_clean_mode_requested.connect(self._toggle_laptop_clean_mode)
        self._control_bar.toggle_crop_popover_requested.connect(self._toggle_crop_popover)
        self._control_bar.toggle_pause_requested.connect(self.toggle_pause)
        self._control_bar.swap_sources_requested.connect(self.swap_sources)
        self._control_bar.clear_all_requested.connect(self.clear_all_sources)
        self._control_bar.toggle_fullscreen_requested.connect(self.toggle_fullscreen)

        self._crop_popover.profile_changed.connect(self._on_profile_changed)
        self._crop_popover.pick_source_requested.connect(self._pick_from_popover)
        self._crop_popover.clear_source_requested.connect(self._clear_from_popover)

        self._control_bar.raise_()
        self._crop_popover.raise_()
        self.reposition_overlays()

    def _apply_saved_profiles(self) -> None:
        """Apply persisted labels, aspect modes, and Clean Mode button state on startup."""
        for slot in ("laptop", "phone"):
            profile = self._profiles[slot]
            frame = self._frame_for_slot(slot)
            frame.set_title(profile.label)
            frame.set_fit_mode(profile.fit_mode)
        self._control_bar.set_clean_mode_active(self._profiles["laptop"].clean_mode)

    def reposition_overlays(self) -> None:
        """Anchor the floating dock at bottom center and position the crop popover above it."""
        self._control_bar.adjustSize()
        bar_w = self._control_bar.width()
        bar_h = self._control_bar.height()
        bar_x = (self.width() - bar_w) // 2
        bar_y = self.height() - bar_h - 20
        self._control_bar.move(bar_x, bar_y)

        self._crop_popover.adjustSize()
        pop_w = self._crop_popover.width()
        pop_h = self._crop_popover.height()
        pop_x = max(16, min(self.width() - pop_w - 16, (self.width() - pop_w) // 2))
        pop_y = max(16, bar_y - pop_h - 12)
        self._crop_popover.move(pop_x, pop_y)

    # -- Stream Management ------------------------------------------------
    def start_stream(self, slot: str, source: SourceInfo) -> None:
        """Start a dedicated 45 FPS ``CaptureWorker`` thread for the given device slot.

        Args:
            slot: Target slot (``"laptop"`` or ``"phone"``).
            source: Selected monitor or window ``SourceInfo``.
        """
        self.stop_stream(slot)
        frame_widget = self._frame_for_slot(slot)
        frame_widget.set_source(source)
        frame_widget.set_paused(self._paused)

        crop = self._profiles[slot].effective_crop()
        worker = CaptureWorker(source=source, crop=crop, target_fps=45, parent=self)
        worker.set_paused(self._paused)
        worker.frame_ready.connect(frame_widget.set_frame)
        worker.source_lost.connect(lambda reason, s=slot: self._on_source_lost(s, reason))
        self._workers[slot] = worker
        worker.start()

    def stop_stream(self, slot: str, notice: str = "") -> None:
        """Stop and clean up any running ``CaptureWorker`` on a slot and reset its viewport.

        Args:
            slot: Slot identifier (``"laptop"`` or ``"phone"``).
            notice: Optional message to show in the empty viewport (e.g. when a window closes).
        """
        worker = self._workers.get(slot)
        if worker is not None:
            try:
                worker.frame_ready.disconnect()
                worker.source_lost.disconnect()
            except Exception:
                pass
            worker.stop()
            worker.deleteLater()
            self._workers[slot] = None
        self._frame_for_slot(slot).set_source(None, notice=notice)

    def _on_source_lost(self, slot: str, reason: str) -> None:
        """Reset a device slot gracefully when its monitor disconnects or target window closes.

        Args:
            slot: Slot identifier whose stream ended.
            reason: Human-readable disconnect reason emitted by ``CaptureWorker``.
        """
        self.stop_stream(slot, notice=f"{reason} — click to share a new source")

    def _frame_for_slot(self, slot: str) -> LaptopFrameWidget | PhoneFrameWidget:
        """Return the device frame widget corresponding to ``slot``.

        Args:
            slot: Either ``"laptop"`` or ``"phone"``.

        Returns:
            ``self.laptop_frame`` for ``"laptop"``, otherwise ``self.phone_frame``.
        """
        return self.laptop_frame if slot == "laptop" else self.phone_frame

    def open_source_picker(self, slot: str) -> None:
        """Open the modal visual source picker and start streaming if a source is chosen.

        Args:
            slot: Target slot (``"laptop"`` or ``"phone"``).
        """
        self._close_crop_popover()
        frame = self._frame_for_slot(slot)
        active_id = frame.source.source_id if frame.source is not None else None
        dialog = SourcePickerDialog(
            target_label=frame.title,
            active_source_id=active_id,
            parent=self,
        )
        if dialog.exec() == SourcePickerDialog.DialogCode.Accepted and dialog.selected_source is not None:
            self.start_stream(slot, dialog.selected_source)

    # -- Control Bar & Crop Actions ---------------------------------------
    def _on_title_changed(self, slot: str, new_title: str) -> None:
        """Persist an inline-edited device label and sync the popover tab text.

        Args:
            slot: Edited slot identifier.
            new_title: Newly committed title string.
        """
        self._profiles[slot].label = new_title
        self._crop_popover.sync_profiles(self._profiles)
        self._config_store.save(self._profiles)

    def _on_profile_changed(self, slot: str, profile: DeviceProfile) -> None:
        """Apply updated crop margins and fit mode to the live worker/frame and persist config.

        Args:
            slot: Modified slot identifier.
            profile: Updated ``DeviceProfile`` instance.
        """
        self._profiles[slot] = profile
        self._frame_for_slot(slot).set_fit_mode(profile.fit_mode)
        worker = self._workers.get(slot)
        if worker is not None:
            worker.set_crop(profile.effective_crop())
        if slot == "laptop":
            self._control_bar.set_clean_mode_active(profile.clean_mode)
        self._config_store.save(self._profiles)

    def _toggle_laptop_clean_mode(self) -> None:
        """Toggle Clean Mode on the Desktop slot from the quick button on the bottom dock."""
        profile = self._profiles["laptop"]
        profile.clean_mode = not profile.clean_mode
        self._crop_popover.sync_profiles(self._profiles)
        self._on_profile_changed("laptop", profile)

    def _toggle_crop_popover(self) -> None:
        """Toggle visibility of the Display & Smart Crop popover anchored above the dock."""
        if self._crop_popover.isVisible():
            self._close_crop_popover()
        else:
            self._crop_popover.sync_profiles(self._profiles)
            self.reposition_overlays()
            self._crop_popover.show()
            self._crop_popover.raise_()
            self._control_bar.set_crop_popover_open(True)

    def _close_crop_popover(self) -> None:
        """Hide the crop popover and release the control bar's pinned-open state."""
        if self._crop_popover.isVisible():
            self._crop_popover.hide()
            self._control_bar.set_crop_popover_open(False)

    def _pick_from_popover(self, slot: str) -> None:
        """Dismiss the popover and open the source picker for ``slot``.

        Args:
            slot: Slot identifier selected in the popover.
        """
        self._close_crop_popover()
        self.open_source_picker(slot)

    def _clear_from_popover(self, slot: str) -> None:
        """Stop the active stream for the slot currently selected in the popover.

        Args:
            slot: Slot identifier to clear.
        """
        self.stop_stream(slot)

    def toggle_pause(self) -> None:
        """Toggle pause/resume state across the status badge, control bar, frames, and workers."""
        self._paused = not self._paused
        self._live_badge.set_paused(self._paused)
        self._control_bar.set_paused(self._paused)
        for slot, worker in self._workers.items():
            self._frame_for_slot(slot).set_paused(self._paused)
            if worker is not None:
                worker.set_paused(self._paused)
        self.reposition_overlays()

    def swap_sources(self) -> None:
        """Swap the active capture sources between the Laptop and Phone viewports."""
        src_laptop = self.laptop_frame.source
        src_phone = self.phone_frame.source
        if src_laptop is None and src_phone is None:
            return
        self.stop_stream("laptop")
        self.stop_stream("phone")
        if src_phone is not None:
            self.start_stream("laptop", src_phone)
        if src_laptop is not None:
            self.start_stream("phone", src_laptop)

    def clear_all_sources(self) -> None:
        """Stop all active capture workers and reset pause state if paused."""
        self.stop_stream("laptop")
        self.stop_stream("phone")
        if self._paused:
            self.toggle_pause()

    # -- Fullscreen, Events & Studio Backdrop -----------------------------
    def toggle_fullscreen(self) -> None:
        """Switch between normal windowed mode and borderless fullscreen."""
        if self.isFullScreen():
            self.showNormal()
            self._control_bar.set_fullscreen(False)
        else:
            self.showFullScreen()
            self._control_bar.set_fullscreen(True)
        self.reposition_overlays()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Wake the floating dock on pointer movement and dismiss the crop popover on outside clicks.

        Args:
            watched: Target ``QObject`` receiving the event.
            event: Intercepted ``QEvent``.

        Returns:
            Result of ``super().eventFilter(watched, event)`` (never consumes the event).
        """
        if event.type() == QEvent.Type.MouseMove and self.isActiveWindow():
            self._control_bar.notify_activity()
        elif event.type() == QEvent.Type.MouseButtonPress and self._crop_popover.isVisible():
            if isinstance(watched, QWidget):
                in_popover = watched is self._crop_popover or self._crop_popover.isAncestorOf(watched)
                in_bar = watched is self._control_bar or self._control_bar.isAncestorOf(watched)
                # Close popover only when clicking inside this window outside both overlays
                if not in_popover and not in_bar and (watched is self or self.isAncestorOf(watched)):
                    self._close_crop_popover()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        """Keep the floating dock and popover centered on window resize.

        Args:
            event: Qt resize event.
        """
        super().resizeEvent(event)
        self.reposition_overlays()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle global stage shortcuts (``F11``, ``Esc``, and ``Space``).

        Args:
            event: Qt key press event.
        """
        if event.key() == Qt.Key.Key_F11:
            self.toggle_fullscreen()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            if self._crop_popover.isVisible():
                self._close_crop_popover()
                event.accept()
                return
            if self.isFullScreen():
                self.toggle_fullscreen()
                event.accept()
                return
        # Ignore Space while editing an inline device label so users can type spaces
        if event.key() == Qt.Key.Key_Space and not isinstance(self.focusWidget(), QLineEdit):
            self.toggle_pause()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        """Paint the Dark Obsidian Studio backdrop gradient and subtle radial device glows.

        Args:
            event: Qt paint event.
        """
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())

        # Dark Obsidian Studio vertical-diagonal gradient
        bg = QLinearGradient(0, 0, w * 0.35, h)
        bg.setColorAt(0.0, QColor(Palette.BG_TOP))
        bg.setColorAt(1.0, QColor(Palette.BG_BOTTOM))
        painter.fillRect(self.rect(), bg)

        # Soft radial indigo/cyan glow behind the laptop viewport
        laptop_glow = QRadialGradient(QPointF(w * 0.36, h * 0.52), max(w, h) * 0.42)
        laptop_glow.setColorAt(0.0, Palette.GLOW_LAPTOP_PRIMARY)
        laptop_glow.setColorAt(0.52, Palette.GLOW_LAPTOP_SECONDARY)
        laptop_glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), laptop_glow)

        # Soft radial teal glow behind the smartphone viewport
        phone_glow = QRadialGradient(QPointF(w * 0.85, h * 0.52), max(w, h) * 0.28)
        phone_glow.setColorAt(0.0, Palette.GLOW_PHONE_TEAL)
        phone_glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), phone_glow)

    def closeEvent(self, event) -> None:
        """Uninstall event filter, persist profiles, and terminate capture workers on exit.

        Args:
            event: Qt close event.
        """
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._config_store.save(self._profiles)
        self.stop_stream("laptop")
        self.stop_stream("phone")
        super().closeEvent(event)


def main() -> int:
    """Launch the DualStage Qt desktop application on Windows.

    Returns:
        Process exit status code (``0`` on clean exit, ``1`` on unsupported platforms).
    """
    if sys.platform != "win32":
        print("DualStage requires Windows (Win32 DWM/GDI capture APIs).", file=sys.stderr)
        return 1

    app = QApplication(sys.argv)
    app.setApplicationName("DualStage")
    app.setOrganizationName("DualStage")

    font_family = resolve_ui_font_family()
    app.setFont(make_font(10, family=font_family))
    app.setStyleSheet(build_app_stylesheet(font_family))

    window = DualStageWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
