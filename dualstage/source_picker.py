"""Zoom-style dark glassmorphic visual source picker modal for DualStage.

Displays live snapshot thumbnail cards for connected monitors (top section)
and open user windows (responsive scrollable grid below) with instant search,
background thumbnail loading, and single-click selection.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .capture_engine import SourceInfo, ThumbnailLoaderWorker
from .theme import Palette, apply_soft_shadow, make_font


class _ThumbnailViewport(QWidget):
    """Rounded preview canvas rendering a monitor/window thumbnail or loading placeholder."""

    def __init__(self, kind: str, parent: Optional[QWidget] = None) -> None:
        """Initialize the thumbnail canvas.

        Args:
            kind: Source kind (``"monitor"`` or ``"window"``), used for placeholder text.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self._kind = kind
        self._image: Optional[QImage] = None
        self.setFixedHeight(136)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_image(self, image: QImage) -> None:
        """Set the captured preview thumbnail and schedule a repaint.

        Args:
            image: Scaled ``QImage`` thumbnail.
        """
        self._image = image
        self.update()

    def paintEvent(self, event) -> None:
        """Paint the clipped rounded thumbnail using aspect-preserving letterbox scaling.

        Args:
            event: Qt paint event.
        """
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 9.0, 9.0)

        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor("#070B14"))

        if self._image is not None and not self._image.isNull():
            iw = float(self._image.width())
            ih = float(self._image.height())
            scale = min(rect.width() / iw, rect.height() / ih)
            tw = iw * scale
            th = ih * scale
            dx = rect.x() + (rect.width() - tw) * 0.5
            dy = rect.y() + (rect.height() - th) * 0.5
            painter.drawImage(QRectF(dx, dy, tw, th), self._image)
        else:
            painter.setPen(QColor(148, 163, 184, 110))
            painter.setFont(make_font(9, QFont.Weight.Normal))
            placeholder = "Capturing screen…" if self._kind == "monitor" else "Capturing preview…"
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, placeholder)

        painter.restore()
        painter.setPen(QPen(QColor(148, 163, 184, 32), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip)


class SourcePreviewCard(QFrame):
    """Single-click preview card displaying a source's thumbnail, title, and resolution."""

    clicked = Signal(object)  # Emits SourceInfo

    def __init__(
        self,
        source: SourceInfo,
        is_active: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        """Build a preview card for a monitor or window source.

        Args:
            source: ``SourceInfo`` descriptor represented by this card.
            is_active: ``True`` if this source is currently streaming in the target slot.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.source = source
        self._is_active = is_active
        self._hovered = False

        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedHeight(204)
        self.setMinimumWidth(235)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setObjectName("sourceCard")
        self._apply_style()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self._thumb = _ThumbnailViewport(source.kind, self)
        if source.thumbnail is not None:
            self._thumb.set_image(source.thumbnail)
        layout.addWidget(self._thumb)

        # Title + optional ACTIVE badge row
        meta_top = QHBoxLayout()
        meta_top.setContentsMargins(2, 0, 2, 0)
        meta_top.setSpacing(6)

        title_text = source.title
        if len(title_text) > 34:
            title_text = title_text[:32] + "…"
        self._title_lbl = QLabel(title_text, self)
        self._title_lbl.setFont(make_font(9, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet("color: #F1F5F9; background: transparent;")
        self._title_lbl.setToolTip(source.title)
        meta_top.addWidget(self._title_lbl, 1)

        if is_active:
            active_pill = QLabel("ACTIVE", self)
            active_pill.setFont(make_font(7, QFont.Weight.Bold))
            active_pill.setStyleSheet(
                """
                QLabel {
                    color: #A5F3FC;
                    background: rgba(6, 182, 212, 0.22);
                    border: 1px solid rgba(34, 211, 238, 0.45);
                    border-radius: 7px;
                    padding: 1px 6px;
                }
                """
            )
            meta_top.addWidget(active_pill, 0)

        layout.addLayout(meta_top)

        self._sub_lbl = QLabel(source.subtitle, self)
        self._sub_lbl.setFont(make_font(8, QFont.Weight.Normal))
        self._sub_lbl.setStyleSheet("color: #94A3B8; background: transparent; padding-left: 2px;")
        layout.addWidget(self._sub_lbl)

    def set_thumbnail(self, image: QImage) -> None:
        """Store and render an asynchronously captured thumbnail on this card.

        Args:
            image: Scaled preview ``QImage``.
        """
        self.source.thumbnail = image
        self._thumb.set_image(image)

    def _apply_style(self) -> None:
        """Update card border and background colors based on hover and active states."""
        if self._hovered:
            border = "1.5px solid rgba(99, 102, 241, 0.92)"
            bg = "rgba(30, 41, 59, 0.88)"
        elif self._is_active:
            border = "1.5px solid rgba(34, 211, 238, 0.65)"
            bg = "rgba(22, 33, 54, 0.84)"
        else:
            border = "1px solid rgba(148, 163, 184, 0.16)"
            bg = "rgba(15, 23, 42, 0.70)"

        self.setStyleSheet(
            f"""
            QFrame#sourceCard {{
                background: {bg};
                border: {border};
                border-radius: 13px;
            }}
            """
        )

    def enterEvent(self, event) -> None:
        """Highlight the card border when hovered.

        Args:
            event: Qt enter event.
        """
        self._hovered = True
        self._apply_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        """Restore resting card border style on pointer exit.

        Args:
            event: Qt leave event.
        """
        self._hovered = False
        self._apply_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Emit ``clicked`` with this card's ``SourceInfo`` on left click.

        Args:
            event: Qt mouse press event.
        """
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.source)
            event.accept()
            return
        super().mousePressEvent(event)


class SourcePickerDialog(QDialog):
    """Frameless glassmorphic modal dialog for selecting a live monitor or open window."""

    def __init__(
        self,
        target_label: str,
        active_source_id: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        """Initialize the source picker dialog and immediately start background enumeration.

        Args:
            target_label: Display name of the destination slot (e.g. ``"Desktop"`` or ``"Mobile"``).
            active_source_id: Optional ``source_id`` currently active in that slot to badge as ``ACTIVE``.
            parent: Parent window used for centering the modal.
        """
        super().__init__(parent)
        self._target_label = target_label
        self._active_source_id = active_source_id
        self._selected_source: Optional[SourceInfo] = None

        self._monitors: list[SourceInfo] = []
        self._windows: list[SourceInfo] = []
        self._cards_by_id: dict[str, SourcePreviewCard] = {}
        self._loader: Optional[ThumbnailLoaderWorker] = None

        self.setWindowTitle("Select a Screen or Window")
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(920, 640)
        self.setMinimumSize(760, 520)

        self._build_ui()
        self.refresh_sources()

    @property
    def selected_source(self) -> Optional[SourceInfo]:
        """Return the ``SourceInfo`` chosen by the user, or ``None`` if canceled.

        Returns:
            Selected ``SourceInfo`` or ``None``.
        """
        return self._selected_source

    def _build_ui(self) -> None:
        """Construct the modal panel, search/refresh header, scrollable card grids, and footer."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)

        self._panel = QFrame(self)
        self._panel.setObjectName("pickerPanel")
        self._panel.setStyleSheet(
            f"""
            QFrame#pickerPanel {{
                background: {Palette.GLASS_BG_STRONG};
                border: 1px solid rgba(148, 163, 184, 0.22);
                border-radius: 18px;
            }}
            """
        )
        apply_soft_shadow(self._panel, blur_radius=44, y_offset=16, alpha=190)
        outer.addWidget(self._panel)

        root = QVBoxLayout(self._panel)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # -- Header Row ---------------------------------------------------
        header = QHBoxLayout()
        header.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Select a Screen or Window", self._panel)
        title_lbl.setFont(make_font(14, QFont.Weight.DemiBold))
        title_lbl.setStyleSheet("color: #F8FAFC; background: transparent;")
        title_col.addWidget(title_lbl)

        sub_lbl = QLabel(f"Click any preview to stream live to {self._target_label}", self._panel)
        sub_lbl.setFont(make_font(9, QFont.Weight.Normal))
        sub_lbl.setStyleSheet("color: #94A3B8; background: transparent;")
        title_col.addWidget(sub_lbl)
        header.addLayout(title_col, 1)

        # Live filter input
        self._search_input = QLineEdit(self._panel)
        self._search_input.setPlaceholderText("Search windows or screens…")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setFixedWidth(250)
        self._search_input.setFixedHeight(34)
        self._search_input.setFont(make_font(9, QFont.Weight.Normal))
        self._search_input.setStyleSheet(
            """
            QLineEdit {
                background: rgba(15, 23, 42, 0.85);
                color: #F1F5F9;
                border: 1px solid rgba(148, 163, 184, 0.22);
                border-radius: 10px;
                padding: 0 12px;
            }
            QLineEdit:focus {
                border: 1px solid rgba(99, 102, 241, 0.85);
            }
            """
        )
        self._search_input.textChanged.connect(self._render_cards)
        header.addWidget(self._search_input)

        # Refresh sources button
        self._refresh_btn = QPushButton("Refresh", self._panel)
        self._refresh_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._refresh_btn.setFixedHeight(34)
        self._refresh_btn.setFont(make_font(9, QFont.Weight.DemiBold))
        self._refresh_btn.setStyleSheet(
            """
            QPushButton {
                background: rgba(30, 41, 59, 0.85);
                color: #E2E8F0;
                border: 1px solid rgba(148, 163, 184, 0.22);
                border-radius: 10px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background: rgba(51, 65, 85, 0.92);
                border-color: rgba(148, 163, 184, 0.45);
                color: #FFFFFF;
            }
            """
        )
        self._refresh_btn.clicked.connect(self.refresh_sources)
        header.addWidget(self._refresh_btn)

        # Close button
        close_btn = QPushButton("✕", self._panel)
        close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_btn.setFixedSize(34, 34)
        close_btn.setFont(make_font(10, QFont.Weight.DemiBold))
        close_btn.setToolTip("Close (Esc)")
        close_btn.setStyleSheet(
            """
            QPushButton {
                background: rgba(30, 41, 59, 0.60);
                color: #94A3B8;
                border: 1px solid rgba(148, 163, 184, 0.16);
                border-radius: 10px;
            }
            QPushButton:hover {
                background: rgba(244, 63, 94, 0.25);
                border-color: rgba(244, 63, 94, 0.55);
                color: #FDA4AF;
            }
            """
        )
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)

        root.addLayout(header)

        # Divider line
        divider = QFrame(self._panel)
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: rgba(148, 163, 184, 0.14); border: none;")
        root.addWidget(divider)

        # -- Scrollable Body ----------------------------------------------
        self._scroll = QScrollArea(self._panel)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._content = QWidget()
        self._content.setStyleSheet("background: transparent;")
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(2, 4, 8, 8)
        self._content_layout.setSpacing(16)

        # Section 1: Screens / Monitors
        self._monitors_header = self._make_section_header("Screens / Monitors")
        self._content_layout.addWidget(self._monitors_header)

        self._monitors_grid_host = QWidget(self._content)
        self._monitors_grid = QGridLayout(self._monitors_grid_host)
        self._monitors_grid.setContentsMargins(0, 0, 0, 0)
        self._monitors_grid.setSpacing(14)
        self._content_layout.addWidget(self._monitors_grid_host)

        # Section 2: Open Windows
        self._windows_header = self._make_section_header("Open Windows")
        self._content_layout.addWidget(self._windows_header)

        self._windows_grid_host = QWidget(self._content)
        self._windows_grid = QGridLayout(self._windows_grid_host)
        self._windows_grid.setContentsMargins(0, 0, 0, 0)
        self._windows_grid.setSpacing(14)
        self._content_layout.addWidget(self._windows_grid_host)

        # Empty-state label when search matches nothing
        self._empty_lbl = QLabel("No matching screens or open windows found.", self._content)
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setFont(make_font(10, QFont.Weight.Normal))
        self._empty_lbl.setStyleSheet("color: #64748B; padding: 36px 0;")
        self._empty_lbl.hide()
        self._content_layout.addWidget(self._empty_lbl)

        self._content_layout.addStretch(1)
        self._scroll.setWidget(self._content)
        root.addWidget(self._scroll, 1)

        # Bottom keyboard/interaction hint
        footer = QLabel("Single-click any card to start streaming immediately  ·  Press Esc to cancel", self._panel)
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setFont(make_font(8, QFont.Weight.Normal))
        footer.setStyleSheet("color: #64748B; background: transparent;")
        root.addWidget(footer)

    def _make_section_header(self, text: str) -> QLabel:
        """Create a styled section heading for the monitor or window grid.

        Args:
            text: Section heading label.

        Returns:
            Configured ``QLabel``.
        """
        lbl = QLabel(text, self._content)
        lbl.setFont(make_font(10, QFont.Weight.DemiBold))
        lbl.setStyleSheet("color: #CBD5E1; letter-spacing: 0.4px; background: transparent;")
        return lbl

    # -- Source Loading & Filtering ---------------------------------------
    def refresh_sources(self) -> None:
        """Cancel any active scan and launch a fresh ``ThumbnailLoaderWorker`` thread."""
        self._stop_loader()
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.setText("Refreshing…")

        self._loader = ThumbnailLoaderWorker(parent=self)
        self._loader.sources_enumerated.connect(self._on_sources_enumerated)
        self._loader.thumbnail_ready.connect(self._on_thumbnail_ready)
        self._loader.finished_all.connect(self._on_loading_finished)
        self._loader.start()

    def _stop_loader(self) -> None:
        """Cancel, disconnect, and clean up the background thumbnail loader if running."""
        if self._loader is not None:
            self._loader.cancel()
            try:
                self._loader.sources_enumerated.disconnect()
                self._loader.thumbnail_ready.disconnect()
                self._loader.finished_all.disconnect()
            except Exception:
                pass
            if self._loader.isRunning():
                self._loader.wait(1000)
            self._loader.deleteLater()
            self._loader = None

    def _on_sources_enumerated(self, monitors: list[SourceInfo], windows: list[SourceInfo]) -> None:
        """Store discovered monitors/windows and render placeholder cards immediately.

        Args:
            monitors: Enumerated monitor ``SourceInfo`` list.
            windows: Enumerated window ``SourceInfo`` list.
        """
        self._monitors = monitors
        self._windows = windows
        self._render_cards()

    def _on_thumbnail_ready(self, source_id: str, thumb: QImage) -> None:
        """Attach a newly captured thumbnail to its matching ``SourceInfo`` and visible card.

        Args:
            source_id: Unique source identifier (``"monitor:<idx>"`` or ``"window:<hwnd>"``).
            thumb: Captured preview ``QImage``.
        """
        for src in self._monitors + self._windows:
            if src.source_id == source_id:
                src.thumbnail = thumb
                break
        card = self._cards_by_id.get(source_id)
        if card is not None:
            card.set_thumbnail(thumb)

    def _on_loading_finished(self) -> None:
        """Re-enable the Refresh button after all thumbnails have finished loading."""
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("Refresh")

    def _clear_grid(self, grid: QGridLayout) -> None:
        """Remove and schedule deletion for all widgets inside a ``QGridLayout``.

        Args:
            grid: Target grid layout to clear.
        """
        while grid.count():
            item = grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _matches_query(self, src: SourceInfo, query: str) -> bool:
        """Check whether a source matches the current case-insensitive search substring.

        Args:
            src: Candidate ``SourceInfo``.
            query: Lowercased search text.

        Returns:
            ``True`` if ``query`` is empty or appears in title, app name, or resolution.
        """
        if not query:
            return True
        haystack = f"{src.title} {src.app_name} {src.resolution_text}".lower()
        return query in haystack

    def _render_cards(self) -> None:
        """Rebuild the 3-column monitor and window card grids filtered by the search input."""
        query = self._search_input.text().strip().lower()
        self._clear_grid(self._monitors_grid)
        self._clear_grid(self._windows_grid)
        self._cards_by_id.clear()

        cols = 3
        filtered_monitors = [m for m in self._monitors if self._matches_query(m, query)]
        filtered_windows = [w for w in self._windows if self._matches_query(w, query)]

        # Monitors section
        self._monitors_header.setVisible(bool(filtered_monitors))
        self._monitors_grid_host.setVisible(bool(filtered_monitors))
        self._monitors_header.setText(f"Screens / Monitors ({len(filtered_monitors)})")
        for idx, src in enumerate(filtered_monitors):
            card = SourcePreviewCard(src, is_active=(src.source_id == self._active_source_id), parent=self._monitors_grid_host)
            card.clicked.connect(self._select_source)
            self._cards_by_id[src.source_id] = card
            self._monitors_grid.addWidget(card, idx // cols, idx % cols)
        for c in range(cols):
            self._monitors_grid.setColumnStretch(c, 1)

        # Open Windows section
        self._windows_header.setVisible(bool(filtered_windows))
        self._windows_grid_host.setVisible(bool(filtered_windows))
        self._windows_header.setText(f"Open Windows ({len(filtered_windows)})")
        for idx, src in enumerate(filtered_windows):
            card = SourcePreviewCard(src, is_active=(src.source_id == self._active_source_id), parent=self._windows_grid_host)
            card.clicked.connect(self._select_source)
            self._cards_by_id[src.source_id] = card
            self._windows_grid.addWidget(card, idx // cols, idx % cols)
        for c in range(cols):
            self._windows_grid.setColumnStretch(c, 1)

        self._empty_lbl.setVisible(not filtered_monitors and not filtered_windows)

    def _select_source(self, source: SourceInfo) -> None:
        """Record the clicked source, stop background loading, and accept the dialog.

        Args:
            source: ``SourceInfo`` selected by the user.
        """
        self._selected_source = source
        self._stop_loader()
        self.accept()

    # -- Events -----------------------------------------------------------
    def showEvent(self, event) -> None:
        """Center the frameless modal over its parent window when displayed.

        Args:
            event: Qt show event.
        """
        super().showEvent(event)
        if self.parentWidget() is not None:
            parent_geo = self.parentWidget().frameGeometry()
            self.move(parent_geo.center() - self.rect().center())

    def closeEvent(self, event) -> None:
        """Ensure the thumbnail worker thread stops before the dialog closes.

        Args:
            event: Qt close event.
        """
        self._stop_loader()
        super().closeEvent(event)

    def reject(self) -> None:
        """Stop background thumbnail loading before dismissing the dialog."""
        self._stop_loader()
        super().reject()

    def sizeHint(self) -> QSize:
        """Return the preferred default modal size.

        Returns:
            Suggested ``QSize(920, 640)``.
        """
        return QSize(920, 640)
