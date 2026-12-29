"""Custom PySide6 device mockup widgets (Ultrabook & Smartphone) for DualStage.

Features painted dark-titanium bezels, anti-aliased QPainterPath rounded screen
clipping, Cover/Contain scaling, empty-state one-click share triggers, hover
quick-switch overlay, and inline double-click editable labels.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QImage,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .capture_engine import SourceInfo
from .theme import Palette, make_font


class EditableDeviceLabel(QWidget):
    """Subtle studio header label above a device that edits inline on double-click."""

    title_changed = Signal(str)

    def __init__(self, initial_text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._text = initial_text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(28)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._stack = QStackedWidget(self)
        self._stack.setFixedHeight(28)
        layout.addWidget(self._stack)

        self._label = QLabel(initial_text, self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setFont(make_font(11, QFont.Weight.DemiBold))
        self._label.setToolTip("Double-click to rename")
        self._label.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._label.setStyleSheet(
            """
            QLabel {
                color: rgba(226, 232, 240, 0.84);
                letter-spacing: 0.6px;
                padding: 2px 12px;
                border-radius: 6px;
                background: transparent;
            }
            QLabel:hover {
                color: #FFFFFF;
                background: rgba(148, 163, 184, 0.10);
            }
            """
        )

        self._editor = QLineEdit(initial_text, self)
        self._editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._editor.setFont(make_font(11, QFont.Weight.DemiBold))
        self._editor.setMaxLength(36)
        self._editor.setFixedWidth(210)
        self._editor.setStyleSheet(
            """
            QLineEdit {
                color: #F8FAFC;
                background: rgba(15, 23, 42, 0.90);
                border: 1px solid rgba(99, 102, 241, 0.75);
                border-radius: 6px;
                padding: 2px 10px;
            }
            """
        )
        self._editor.editingFinished.connect(self._commit_edit)

        self._stack.addWidget(self._label)
        self._stack.addWidget(self._editor)

    @property
    def title(self) -> str:
        return self._text

    def set_title(self, text: str) -> None:
        cleaned = text.strip() or self._text
        self._text = cleaned
        self._label.setText(cleaned)
        self._editor.setText(cleaned)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_edit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if self._stack.currentIndex() == 1 and event.key() == Qt.Key.Key_Escape:
            self._editor.setText(self._text)
            self._stack.setCurrentIndex(0)
            event.accept()
            return
        super().keyPressEvent(event)

    def _start_edit(self) -> None:
        self._editor.setText(self._text)
        self._stack.setCurrentIndex(1)
        self._editor.setFocus()
        self._editor.selectAll()

    def _commit_edit(self) -> None:
        if self._stack.currentIndex() != 1:
            return
        new_text = self._editor.text().strip()
        if new_text and new_text != self._text:
            self._text = new_text
            self._label.setText(new_text)
            self.title_changed.emit(new_text)
        else:
            self._editor.setText(self._text)
        self._stack.setCurrentIndex(0)


class _DeviceDisplayCanvas(QWidget):
    """Base painted hardware bezel + anti-aliased rounded live-video viewport."""

    pick_source_requested = Signal()

    def __init__(self, device_kind: str, accent_color: QColor, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._device_kind = device_kind  # "laptop" or "phone"
        self._accent = accent_color
        self._frame: Optional[QImage] = None
        self._source: Optional[SourceInfo] = None
        self._fit_mode: str = "cover"  # "cover" or "contain"
        self._paused: bool = False
        self._status_notice: str = ""
        self._hovered_screen: bool = False
        self._screen_rect = QRectF()
        self._screen_radius: float = 12.0

        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Hover quick-switch button shown only while streaming & hovered
        self._hover_bar = QWidget(self)
        self._hover_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._hover_bar.setStyleSheet(
            """
            QWidget {
                background: rgba(10, 15, 28, 0.78);
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 16px;
            }
            """
        )
        hb_layout = QHBoxLayout(self._hover_bar)
        hb_layout.setContentsMargins(10, 5, 6, 5)
        hb_layout.setSpacing(8)

        self._hover_source_lbl = QLabel("", self._hover_bar)
        self._hover_source_lbl.setFont(make_font(9, QFont.Weight.Medium))
        self._hover_source_lbl.setStyleSheet(
            "color: rgba(226, 232, 240, 0.85); background: transparent; border: none;"
        )
        hb_layout.addWidget(self._hover_source_lbl)

        self._change_btn = QPushButton("Change Source", self._hover_bar)
        self._change_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._change_btn.setFont(make_font(9, QFont.Weight.DemiBold))
        self._change_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: rgba(99, 102, 241, 0.85);
                color: #FFFFFF;
                border: none;
                border-radius: 11px;
                padding: 4px 11px;
            }}
            QPushButton:hover {{
                background: {Palette.ACCENT_HOVER};
            }}
            """
        )
        self._change_btn.clicked.connect(self.pick_source_requested.emit)
        hb_layout.addWidget(self._change_btn)
        self._hover_bar.hide()

    # -- Public API -------------------------------------------------------
    @property
    def source(self) -> Optional[SourceInfo]:
        return self._source

    @property
    def fit_mode(self) -> str:
        return self._fit_mode

    def set_frame(self, image: QImage) -> None:
        self._frame = image
        self.update()

    def set_source(self, source: Optional[SourceInfo], notice: str = "") -> None:
        self._source = source
        self._status_notice = notice
        if source is None:
            self._frame = None
            self._paused = False
            self._hover_bar.hide()
        else:
            title = source.title
            if len(title) > 26:
                title = title[:24] + "…"
            self._hover_source_lbl.setText(title)
            self._hover_bar.adjustSize()
            self._reposition_hover_bar()
        self._update_cursor()
        self.update()

    def set_fit_mode(self, mode: str) -> None:
        if mode in ("cover", "contain") and mode != self._fit_mode:
            self._fit_mode = mode
            self.update()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        self.update()

    # -- Layout & Geometry (implemented by subclasses) --------------------
    def _compute_geometry(self) -> tuple[QRectF, QRectF, float, float]:
        """Return ``(outer_rect, screen_rect, outer_radius, screen_radius)``."""
        raise NotImplementedError

    def _paint_hardware_details(self, painter: QPainter, outer_rect: QRectF, screen_rect: QRectF) -> None:
        """Paint device-specific hardware elements (webcam, lip, Dynamic Island, buttons)."""
        raise NotImplementedError

    def _reposition_hover_bar(self) -> None:
        if self._screen_rect.isEmpty():
            return
        self._hover_bar.adjustSize()
        bar_w = min(self._hover_bar.width(), int(self._screen_rect.width() - 24))
        bar_h = self._hover_bar.height()
        x = int(self._screen_rect.center().x() - bar_w / 2)
        y = int(self._screen_rect.top() + (36 if self._device_kind == "phone" else 14))
        self._hover_bar.setGeometry(x, y, bar_w, bar_h)

    def _update_cursor(self) -> None:
        if self._source is None and self._hovered_screen:
            self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        else:
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))

    # -- Events -----------------------------------------------------------
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        _, self._screen_rect, _, self._screen_radius = self._compute_geometry()
        self._reposition_hover_bar()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        inside = self._screen_rect.contains(event.position())
        if inside != self._hovered_screen:
            self._hovered_screen = inside
            self._update_cursor()
            if self._source is not None:
                if inside:
                    self._reposition_hover_bar()
                    self._hover_bar.show()
                else:
                    self._hover_bar.hide()
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered_screen = False
        self._hover_bar.hide()
        self._update_cursor()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._source is None
            and self._screen_rect.contains(event.position())
        ):
            self.pick_source_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    # -- Painting ---------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )

        outer_rect, screen_rect, outer_r, screen_r = self._compute_geometry()
        self._screen_rect = screen_rect
        self._screen_radius = screen_r

        # 1. Soft studio drop shadow behind device chassis
        self._paint_chassis_shadow(painter, outer_rect, outer_r)

        # 2. Dark anodized titanium bezel body
        self._paint_bezel(painter, outer_rect, outer_r)

        # 3. Screen viewport (clipped strictly with anti-aliased QPainterPath)
        screen_path = QPainterPath()
        screen_path.addRoundedRect(screen_rect, screen_r, screen_r)

        painter.save()
        painter.setClipPath(screen_path)
        if self._frame is not None and not self._frame.isNull():
            self._paint_live_frame(painter, screen_rect)
        else:
            self._paint_empty_state(painter, screen_rect)

        if self._paused and self._source is not None:
            self._paint_paused_badge(painter, screen_rect)
        painter.restore()

        # Subtle inner screen glass rim
        painter.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(screen_path)

        # 4. Device-specific hardware details (webcam/lip or Dynamic Island/buttons)
        self._paint_hardware_details(painter, outer_rect, screen_rect)

    def _paint_chassis_shadow(self, painter: QPainter, outer_rect: QRectF, outer_r: float) -> None:
        for i, alpha in enumerate((26, 18, 10), start=1):
            expand = i * 5.0
            shadow_rect = outer_rect.adjusted(-expand * 0.7, expand * 0.4, expand * 0.7, expand * 1.15)
            path = QPainterPath()
            path.addRoundedRect(shadow_rect, outer_r + expand * 0.4, outer_r + expand * 0.4)
            painter.fillPath(path, QColor(2, 6, 18, alpha))

    def _paint_bezel(self, painter: QPainter, outer_rect: QRectF, outer_r: float) -> None:
        body_path = QPainterPath()
        body_path.addRoundedRect(outer_rect, outer_r, outer_r)

        bezel_grad = QLinearGradient(outer_rect.topLeft(), outer_rect.bottomRight())
        bezel_grad.setColorAt(0.0, QColor(Palette.BEZEL_TOP))
        bezel_grad.setColorAt(0.45, QColor(Palette.BEZEL_MID))
        bezel_grad.setColorAt(1.0, QColor(Palette.BEZEL_BOTTOM))
        painter.fillPath(body_path, bezel_grad)

        # Metallic outer edge highlight
        edge_grad = QLinearGradient(outer_rect.topLeft(), outer_rect.bottomLeft())
        edge_grad.setColorAt(0.0, QColor(226, 232, 240, 68))
        edge_grad.setColorAt(0.35, QColor(148, 163, 184, 28))
        edge_grad.setColorAt(1.0, QColor(71, 85, 105, 36))
        painter.setPen(QPen(QBrush(edge_grad), 1.25))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(body_path)

    def _paint_live_frame(self, painter: QPainter, screen_rect: QRectF) -> None:
        painter.fillRect(screen_rect, QColor(Palette.SCREEN_BG))
        frame = self._frame
        if frame is None or frame.isNull():
            return

        fw = float(frame.width())
        fh = float(frame.height())
        sw = screen_rect.width()
        sh = screen_rect.height()
        if fw <= 0 or fh <= 0 or sw <= 0 or sh <= 0:
            return

        if self._fit_mode == "cover":
            scale = max(sw / fw, sh / fh)
            target_w = fw * scale
            target_h = fh * scale
            dx = screen_rect.x() + (sw - target_w) * 0.5
            dy = screen_rect.y() + (sh - target_h) * 0.5
            painter.drawImage(QRectF(dx, dy, target_w, target_h), frame)
        else:
            scale = min(sw / fw, sh / fh)
            target_w = fw * scale
            target_h = fh * scale
            dx = screen_rect.x() + (sw - target_w) * 0.5
            dy = screen_rect.y() + (sh - target_h) * 0.5
            painter.drawImage(QRectF(dx, dy, target_w, target_h), frame)

    def _paint_empty_state(self, painter: QPainter, screen_rect: QRectF) -> None:
        # Matte dark glass surface with delicate ambient sheen
        bg_grad = QLinearGradient(screen_rect.topLeft(), screen_rect.bottomRight())
        bg_grad.setColorAt(0.0, QColor(Palette.SCREEN_EMPTY_TOP))
        bg_grad.setColorAt(1.0, QColor(Palette.SCREEN_EMPTY_BOTTOM))
        painter.fillRect(screen_rect, bg_grad)

        glow_alpha = 38 if self._hovered_screen else 18
        radial = QRadialGradient(screen_rect.center(), max(screen_rect.width(), screen_rect.height()) * 0.55)
        c = QColor(self._accent)
        c.setAlpha(glow_alpha)
        radial.setColorAt(0.0, c)
        radial.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(screen_rect, radial)

        cx = screen_rect.center().x()
        cy = screen_rect.center().y()
        compact = screen_rect.width() < 320

        # Minimal vector monitor/screen icon above CTA
        icon_y = cy - (48 if not compact else 42)
        icon_pen = QPen(QColor(148, 163, 184, 150 if not self._hovered_screen else 220), 1.6)
        painter.setPen(icon_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self._device_kind == "laptop":
            painter.drawRoundedRect(QRectF(cx - 22, icon_y - 14, 44, 28), 5, 5)
            painter.drawLine(QPointF(cx - 28, icon_y + 18), QPointF(cx + 28, icon_y + 18))
            # Subtle share arrow inside icon
            painter.drawLine(QPointF(cx, icon_y + 5), QPointF(cx, icon_y - 6))
            painter.drawLine(QPointF(cx - 5, icon_y - 1), QPointF(cx, icon_y - 6))
            painter.drawLine(QPointF(cx + 5, icon_y - 1), QPointF(cx, icon_y - 6))
        else:
            painter.drawRoundedRect(QRectF(cx - 13, icon_y - 21, 26, 42), 6, 6)
            painter.drawLine(QPointF(cx - 4, icon_y - 16), QPointF(cx + 4, icon_y - 16))
            painter.drawLine(QPointF(cx, icon_y + 6), QPointF(cx, icon_y - 5))
            painter.drawLine(QPointF(cx - 4, icon_y - 1), QPointF(cx, icon_y - 5))
            painter.drawLine(QPointF(cx + 4, icon_y - 1), QPointF(cx, icon_y - 5))

        # Sleek "Share Screen or Window" pill button
        btn_text = "Share Screen or Window" if not compact else "Share Window"
        btn_w = min(screen_rect.width() - 32, 256 if not compact else 184)
        btn_h = 42 if not compact else 36
        btn_rect = QRectF(cx - btn_w / 2, cy - 4, btn_w, btn_h)

        btn_path = QPainterPath()
        btn_path.addRoundedRect(btn_rect, btn_h / 2, btn_h / 2)

        if self._hovered_screen:
            btn_grad = QLinearGradient(btn_rect.topLeft(), btn_rect.topRight())
            btn_grad.setColorAt(0.0, QColor(99, 102, 241, 235))
            btn_grad.setColorAt(1.0, QColor(14, 165, 233, 225))
            painter.fillPath(btn_path, btn_grad)
            painter.setPen(QPen(QColor(224, 231, 255, 110), 1.0))
        else:
            painter.fillPath(btn_path, QColor(30, 41, 59, 175))
            painter.setPen(QPen(QColor(148, 163, 184, 75), 1.0))
        painter.drawPath(btn_path)

        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(make_font(10 if not compact else 9, QFont.Weight.DemiBold))
        painter.drawText(btn_rect, Qt.AlignmentFlag.AlignCenter, btn_text)

        # Subtle helper caption / source-lost notice underneath
        caption = self._status_notice or "Click anywhere to pick a monitor or window"
        caption_rect = QRectF(screen_rect.x() + 18, btn_rect.bottom() + 14, screen_rect.width() - 36, 36)
        painter.setPen(QColor(248, 113, 113, 200) if self._status_notice else QColor(148, 163, 184, 155))
        painter.setFont(make_font(8 if compact else 9, QFont.Weight.Normal))
        painter.drawText(
            caption_rect,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            caption,
        )

    def _paint_paused_badge(self, painter: QPainter, screen_rect: QRectF) -> None:
        badge_rect = QRectF(screen_rect.left() + 14, screen_rect.bottom() - 36, 84, 24)
        path = QPainterPath()
        path.addRoundedRect(badge_rect, 12, 12)
        painter.fillPath(path, QColor(15, 23, 42, 215))
        painter.setPen(QPen(QColor(245, 158, 11, 140), 1.0))
        painter.drawPath(path)

        painter.setBrush(QColor(Palette.PAUSED_DOT))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(badge_rect.left() + 14, badge_rect.center().y()), 3.5, 3.5)

        painter.setPen(QColor("#FDE68A"))
        painter.setFont(make_font(8, QFont.Weight.Bold))
        painter.drawText(
            badge_rect.adjusted(22, 0, -6, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            "PAUSED",
        )


class _LaptopCanvas(_DeviceDisplayCanvas):
    """Ultra-thin anodized Ultrabook display frame with webcam dot and slim bottom lip."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("laptop", QColor(99, 102, 241), parent)

    def _compute_geometry(self) -> tuple[QRectF, QRectF, float, float]:
        margin_x = 14.0
        margin_top = 4.0
        lip_height = 11.0
        lip_overhang = 18.0
        margin_bottom = lip_height + 10.0

        avail_w = max(240.0, self.width() - (margin_x + lip_overhang) * 2)
        avail_h = max(160.0, self.height() - margin_top - margin_bottom)

        # Keep an ultra-generous modern Ultrabook 16:10 display aspect ratio
        # while expanding smoothly to fill ~85-90% of viewport height.
        target_aspect = 16.0 / 10.0
        if avail_w / avail_h > target_aspect * 1.12:
            frame_h = avail_h
            frame_w = min(avail_w, frame_h * target_aspect * 1.06)
        elif avail_w / avail_h < 1.38:
            frame_w = avail_w
            frame_h = frame_w / 1.48
        else:
            frame_w = avail_w
            frame_h = avail_h

        x = (self.width() - frame_w) * 0.5
        y = margin_top + (avail_h - frame_h) * 0.5

        outer_rect = QRectF(x, y, frame_w, frame_h)
        bezel_side = max(9.0, min(13.0, frame_w * 0.010))
        bezel_top = max(13.0, min(17.0, frame_h * 0.022))
        bezel_bottom = max(12.0, min(16.0, frame_h * 0.020))

        screen_rect = outer_rect.adjusted(bezel_side, bezel_top, -bezel_side, -bezel_bottom)
        return outer_rect, screen_rect, 16.0, 9.0

    def _paint_hardware_details(self, painter: QPainter, outer_rect: QRectF, screen_rect: QRectF) -> None:
        # 1. Tiny top-center webcam dot
        cam_cx = outer_rect.center().x()
        cam_cy = outer_rect.top() + (screen_rect.top() - outer_rect.top()) * 0.5
        painter.setPen(QPen(QColor(71, 85, 105, 120), 1.0))
        painter.setBrush(QColor("#090D16"))
        painter.drawEllipse(QPointF(cam_cx, cam_cy), 3.2, 3.2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(56, 189, 248, 110))
        painter.drawEllipse(QPointF(cam_cx - 0.7, cam_cy - 0.7), 1.0, 1.0)

        # 2. Ultra-slim minimalist metallic bottom lip (NO bulky keyboard base)
        lip_overhang = min(22.0, outer_rect.width() * 0.024)
        lip_h = 10.0
        lip_rect = QRectF(
            outer_rect.left() - lip_overhang,
            outer_rect.bottom() - 2.0,
            outer_rect.width() + lip_overhang * 2,
            lip_h,
        )

        # Subtle bottom bevel path (flat top, smoothly tapered bottom corners)
        lip_path = QPainterPath()
        lip_path.moveTo(lip_rect.left() + 4, lip_rect.top())
        lip_path.lineTo(lip_rect.right() - 4, lip_rect.top())
        lip_path.quadTo(lip_rect.right(), lip_rect.top(), lip_rect.right(), lip_rect.top() + 3)
        lip_path.lineTo(lip_rect.right() - 5, lip_rect.bottom() - 2)
        lip_path.quadTo(lip_rect.right() - 9, lip_rect.bottom(), lip_rect.right() - 18, lip_rect.bottom())
        lip_path.lineTo(lip_rect.left() + 18, lip_rect.bottom())
        lip_path.quadTo(lip_rect.left() + 9, lip_rect.bottom(), lip_rect.left() + 5, lip_rect.bottom() - 2)
        lip_path.lineTo(lip_rect.left(), lip_rect.top() + 3)
        lip_path.quadTo(lip_rect.left(), lip_rect.top(), lip_rect.left() + 4, lip_rect.top())
        lip_path.closeSubpath()

        lip_grad = QLinearGradient(lip_rect.topLeft(), lip_rect.topRight())
        lip_grad.setColorAt(0.0, QColor("#182030"))
        lip_grad.setColorAt(0.08, QColor("#334155"))
        lip_grad.setColorAt(0.50, QColor("#475569"))
        lip_grad.setColorAt(0.92, QColor("#334155"))
        lip_grad.setColorAt(1.0, QColor("#182030"))
        painter.fillPath(lip_path, lip_grad)

        # Top specular hairline on the lip
        painter.setPen(QPen(QColor(226, 232, 240, 65), 0.9))
        painter.drawLine(
            QPointF(lip_rect.left() + 6, lip_rect.top() + 0.6),
            QPointF(lip_rect.right() - 6, lip_rect.top() + 0.6),
        )

        # Minimal centered thumb-notch recess
        notch_w = min(92.0, outer_rect.width() * 0.11)
        notch_rect = QRectF(lip_rect.center().x() - notch_w * 0.5, lip_rect.top(), notch_w, 4.2)
        notch_path = QPainterPath()
        notch_path.addRoundedRect(notch_rect, 2.1, 2.1)
        painter.fillPath(notch_path, QColor(15, 23, 42, 175))


class _PhoneCanvas(_DeviceDisplayCanvas):
    """Flagship Smartphone frame with rounded dark-titanium bezel & Dynamic Island pill."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("phone", QColor(20, 184, 166), parent)

    def _compute_geometry(self) -> tuple[QRectF, QRectF, float, float]:
        margin_x = 10.0
        margin_top = 4.0
        margin_bottom = 14.0

        avail_w = max(140.0, self.width() - margin_x * 2)
        avail_h = max(260.0, self.height() - margin_top - margin_bottom)

        # Modern flagship aspect ratio (~9:19.5) filling ~85-90% viewport height
        phone_aspect = 9.0 / 19.5
        if avail_w / avail_h > phone_aspect:
            frame_h = avail_h
            frame_w = frame_h * phone_aspect
        else:
            frame_w = avail_w
            frame_h = frame_w / phone_aspect

        x = (self.width() - frame_w) * 0.5
        y = margin_top + (avail_h - frame_h) * 0.5

        outer_rect = QRectF(x, y, frame_w, frame_h)
        bezel = max(7.5, min(11.0, frame_w * 0.032))
        outer_r = max(26.0, min(42.0, frame_w * 0.145))
        screen_r = max(20.0, outer_r - bezel * 0.82)

        screen_rect = outer_rect.adjusted(bezel, bezel, -bezel, -bezel)
        return outer_rect, screen_rect, outer_r, screen_r

    def _paint_hardware_details(self, painter: QPainter, outer_rect: QRectF, screen_rect: QRectF) -> None:
        # 1. Delicate anodized side buttons (volume left, power right)
        painter.setPen(Qt.PenStyle.NoPen)
        btn_color = QColor("#334155")
        painter.setBrush(btn_color)
        h = outer_rect.height()
        # Left volume buttons
        painter.drawRoundedRect(QRectF(outer_rect.left() - 2.4, outer_rect.top() + h * 0.18, 2.4, h * 0.055), 1.2, 1.2)
        painter.drawRoundedRect(QRectF(outer_rect.left() - 2.4, outer_rect.top() + h * 0.255, 2.4, h * 0.055), 1.2, 1.2)
        # Right power button
        painter.drawRoundedRect(QRectF(outer_rect.right(), outer_rect.top() + h * 0.22, 2.4, h * 0.085), 1.2, 1.2)

        # 2. Sleek top Dynamic Island / camera pill
        pill_w = max(62.0, min(92.0, screen_rect.width() * 0.27))
        pill_h = max(16.0, min(22.0, pill_w * 0.25))
        pill_rect = QRectF(
            screen_rect.center().x() - pill_w * 0.5,
            screen_rect.top() + max(8.0, screen_rect.height() * 0.013),
            pill_w,
            pill_h,
        )
        pill_path = QPainterPath()
        pill_path.addRoundedRect(pill_rect, pill_h * 0.5, pill_h * 0.5)
        painter.fillPath(pill_path, QColor("#04060B"))
        painter.setPen(QPen(QColor(148, 163, 184, 34), 0.8))
        painter.drawPath(pill_path)

        # Tiny camera lens inside Dynamic Island (right side of pill)
        lens_cx = pill_rect.right() - pill_h * 0.52
        lens_cy = pill_rect.center().y()
        lens_r = pill_h * 0.24
        painter.setPen(QPen(QColor(51, 65, 85, 160), 0.9))
        painter.setBrush(QColor("#0B1325"))
        painter.drawEllipse(QPointF(lens_cx, lens_cy), lens_r, lens_r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(56, 189, 248, 120))
        painter.drawEllipse(QPointF(lens_cx - lens_r * 0.28, lens_cy - lens_r * 0.28), lens_r * 0.34, lens_r * 0.34)


class BaseDeviceFrameWidget(QWidget):
    """Complete device slot combining inline-editable header label + hardware frame."""

    pick_source_requested = Signal()
    title_changed = Signal(str)

    def __init__(self, default_title: str, canvas: _DeviceDisplayCanvas, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self._header = EditableDeviceLabel(default_title, self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._header, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._canvas, 1)

        self._canvas.pick_source_requested.connect(self.pick_source_requested.emit)
        self._header.title_changed.connect(self.title_changed.emit)

    @property
    def title(self) -> str:
        return self._header.title

    def set_title(self, text: str) -> None:
        self._header.set_title(text)

    @property
    def source(self) -> Optional[SourceInfo]:
        return self._canvas.source

    @property
    def fit_mode(self) -> str:
        return self._canvas.fit_mode

    def set_source(self, source: Optional[SourceInfo], notice: str = "") -> None:
        self._canvas.set_source(source, notice=notice)

    def set_frame(self, image: QImage) -> None:
        self._canvas.set_frame(image)

    def set_fit_mode(self, mode: str) -> None:
        self._canvas.set_fit_mode(mode)

    def set_paused(self, paused: bool) -> None:
        self._canvas.set_paused(paused)

    def sizeHint(self) -> QSize:
        return QSize(480, 640)


class LaptopFrameWidget(BaseDeviceFrameWidget):
    """Left/Center Ultrabook showcase slot."""

    def __init__(self, default_title: str = "Desktop", parent: Optional[QWidget] = None) -> None:
        super().__init__(default_title, _LaptopCanvas(), parent)


class PhoneFrameWidget(BaseDeviceFrameWidget):
    """Right Smartphone showcase slot."""

    def __init__(self, default_title: str = "Mobile", parent: Optional[QWidget] = None) -> None:
        super().__init__(default_title, _PhoneCanvas(), parent)
