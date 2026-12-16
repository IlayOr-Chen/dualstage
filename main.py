"""DualStage — Dark Obsidian Studio live dual-device showcase application."""

from __future__ import annotations

import math
import sys
from typing import Optional

from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QKeyEvent, QLinearGradient, QPainter, QRadialGradient
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from capture_engine import CaptureWorker, CropMargins, SourceInfo
from device_frames import LaptopFrameWidget, PhoneFrameWidget
from source_picker import SourcePickerDialog
from theme import Palette, build_app_stylesheet, make_font, resolve_ui_font_family


class LiveStatusBadge(QWidget):
    """Sleek translucent top-corner '● LIVE' studio badge with soft pulsing dot."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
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
        self._paused = paused
        self._label.setText("PAUSED" if paused else "LIVE")
        self.adjustSize()
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.14) % (math.tau)
        self.update()

    def paintEvent(self, event) -> None:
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
    """Main Dark Obsidian Studio stage displaying Laptop (~74%) and Phone (~24%) side-by-side."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DualStage")
        self.setMinimumSize(1024, 620)
        self.resize(1480, 880)
        self.setMouseTracking(True)

        self._workers: dict[str, Optional[CaptureWorker]] = {"laptop": None, "phone": None}
        self._crops: dict[str, CropMargins] = {
            "laptop": CropMargins(top=0, bottom=0, left=0, right=0),
            "phone": CropMargins(top=0, bottom=0, left=0, right=0),
        }
        self._paused: bool = False

        self._build_ui()

    def _build_ui(self) -> None:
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

        # Main side-by-side dual-device stage (~74% Laptop | ~24% Phone, ~88% height)
        stage_row = QHBoxLayout()
        stage_row.setContentsMargins(4, 2, 4, 4)
        stage_row.setSpacing(22)

        self.laptop_frame = LaptopFrameWidget("Desktop", self)
        self.phone_frame = PhoneFrameWidget("Mobile", self)

        stage_row.addWidget(self.laptop_frame, 74)
        stage_row.addWidget(self.phone_frame, 24)
        root.addLayout(stage_row, 1)

        self.laptop_frame.pick_source_requested.connect(lambda: self.open_source_picker("laptop"))
        self.phone_frame.pick_source_requested.connect(lambda: self.open_source_picker("phone"))

    # -- Stream Management ------------------------------------------------
    def start_stream(self, slot: str, source: SourceInfo) -> None:
        self.stop_stream(slot)
        frame_widget = self._frame_for_slot(slot)
        frame_widget.set_source(source)
        frame_widget.set_paused(self._paused)

        worker = CaptureWorker(source=source, crop=self._crops[slot], target_fps=45, parent=self)
        worker.set_paused(self._paused)
        worker.frame_ready.connect(frame_widget.set_frame)
        worker.source_lost.connect(lambda reason, s=slot: self._on_source_lost(s, reason))
        self._workers[slot] = worker
        worker.start()

    def stop_stream(self, slot: str, notice: str = "") -> None:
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
        self.stop_stream(slot, notice=f"{reason} — click to share a new source")

    def _frame_for_slot(self, slot: str):
        return self.laptop_frame if slot == "laptop" else self.phone_frame

    def open_source_picker(self, slot: str) -> None:
        """Open the Zoom-style visual source picker modal for the given device slot."""
        frame = self._frame_for_slot(slot)
        active_id = frame.source.source_id if frame.source is not None else None
        dialog = SourcePickerDialog(
            target_label=frame.title,
            active_source_id=active_id,
            parent=self,
        )
        if dialog.exec() == SourcePickerDialog.DialogCode.Accepted and dialog.selected_source is not None:
            self.start_stream(slot, dialog.selected_source)

    # -- Fullscreen & Studio Backdrop ------------------------------------
    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F11:
            self.toggle_fullscreen()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())

        # Dark Obsidian Studio vertical-diagonal gradient
        bg = QLinearGradient(0, 0, w * 0.35, h)
        bg.setColorAt(0.0, QColor(Palette.BG_TOP))
        bg.setColorAt(1.0, QColor(Palette.BG_BOTTOM))
        painter.fillRect(self.rect(), bg)

        # Very soft radial indigo/cyan glow behind the laptop
        laptop_glow = QRadialGradient(QPointF(w * 0.36, h * 0.52), max(w, h) * 0.42)
        laptop_glow.setColorAt(0.0, Palette.GLOW_LAPTOP_PRIMARY)
        laptop_glow.setColorAt(0.52, Palette.GLOW_LAPTOP_SECONDARY)
        laptop_glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), laptop_glow)

        # Very soft radial teal glow behind the smartphone
        phone_glow = QRadialGradient(QPointF(w * 0.85, h * 0.52), max(w, h) * 0.28)
        phone_glow.setColorAt(0.0, Palette.GLOW_PHONE_TEAL)
        phone_glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), phone_glow)

    def closeEvent(self, event) -> None:
        self.stop_stream("laptop")
        self.stop_stream("phone")
        super().closeEvent(event)


def main() -> int:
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
