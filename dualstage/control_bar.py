"""Auto-hiding glassmorphic floating control dock, Crop/Clean Mode popover, and config store."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QTimer, Qt, Signal
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .capture_engine import CropMargins
from .theme import Palette, apply_soft_shadow, make_font


@dataclass
class DeviceProfile:
    """Persisted display & crop preferences for a single device slot."""

    label: str
    clean_mode: bool
    crop_top: int
    crop_bottom: int
    crop_left: int
    crop_right: int
    fit_mode: str = "cover"  # "cover" or "contain"

    def effective_crop(self) -> CropMargins:
        if not self.clean_mode:
            return CropMargins(0, 0, 0, 0)
        return CropMargins(
            top=self.crop_top,
            bottom=self.crop_bottom,
            left=self.crop_left,
            right=self.crop_right,
        )


def default_device_profile(slot: str) -> DeviceProfile:
    """Return studio defaults: Laptop trims browser tabs (~85px) + taskbar (~48px)."""
    if slot == "laptop":
        return DeviceProfile(
            label="Desktop",
            clean_mode=True,
            crop_top=85,
            crop_bottom=48,
            crop_left=0,
            crop_right=0,
            fit_mode="cover",
        )
    return DeviceProfile(
        label="Mobile",
        clean_mode=False,
        crop_top=32,
        crop_bottom=0,
        crop_left=0,
        crop_right=0,
        fit_mode="cover",
    )


class ConfigStore:
    """Simple JSON persistence for custom labels, Clean Mode presets, and fit modes."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or (Path(__file__).resolve().parent.parent / "config.json")

    def load(self) -> dict[str, DeviceProfile]:
        profiles = {
            "laptop": default_device_profile("laptop"),
            "phone": default_device_profile("phone"),
        }
        if not self.path.exists():
            return profiles
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return profiles
            for slot in ("laptop", "phone"):
                entry = raw.get(slot)
                if not isinstance(entry, dict):
                    continue
                default = profiles[slot]
                fit = entry.get("fit_mode", default.fit_mode)
                if fit not in ("cover", "contain"):
                    fit = default.fit_mode
                profiles[slot] = DeviceProfile(
                    label=str(entry.get("label", default.label)).strip() or default.label,
                    clean_mode=bool(entry.get("clean_mode", default.clean_mode)),
                    crop_top=max(0, min(300, int(entry.get("crop_top", default.crop_top)))),
                    crop_bottom=max(0, min(300, int(entry.get("crop_bottom", default.crop_bottom)))),
                    crop_left=max(0, min(300, int(entry.get("crop_left", default.crop_left)))),
                    crop_right=max(0, min(300, int(entry.get("crop_right", default.crop_right)))),
                    fit_mode=fit,
                )
        except Exception:
            pass
        return profiles

    def save(self, profiles: dict[str, DeviceProfile]) -> None:
        try:
            payload = {slot: asdict(profile) for slot, profile in profiles.items()}
            self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass


def _make_pill_button(
    text: str,
    tooltip: str = "",
    checkable: bool = False,
    accent: bool = False,
    danger: bool = False,
    parent: Optional[QWidget] = None,
) -> QPushButton:
    btn = QPushButton(text, parent)
    btn.setCheckable(checkable)
    btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
    btn.setFont(make_font(9, QFont.Weight.DemiBold))
    btn.setFixedHeight(32)
    if tooltip:
        btn.setToolTip(tooltip)

    if accent:
        style = f"""
        QPushButton {{
            background: rgba(99, 102, 241, 0.24);
            color: #E0E7FF;
            border: 1px solid rgba(99, 102, 241, 0.55);
            border-radius: 16px;
            padding: 0 13px;
        }}
        QPushButton:hover {{
            background: rgba(99, 102, 241, 0.42);
            color: #FFFFFF;
            border-color: {Palette.ACCENT_HOVER};
        }}
        QPushButton:checked {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {Palette.ACCENT_PRIMARY}, stop:1 #0EA5E9);
            color: #FFFFFF;
            border-color: rgba(165, 243, 252, 0.65);
        }}
        """
    elif danger:
        style = """
        QPushButton {
            background: transparent;
            color: #CBD5E1;
            border: 1px solid transparent;
            border-radius: 16px;
            padding: 0 11px;
        }
        QPushButton:hover {
            background: rgba(244, 63, 94, 0.22);
            color: #FDA4AF;
            border-color: rgba(244, 63, 94, 0.45);
        }
        """
    else:
        style = f"""
        QPushButton {{
            background: transparent;
            color: #CBD5E1;
            border: 1px solid transparent;
            border-radius: 16px;
            padding: 0 12px;
        }}
        QPushButton:hover {{
            background: rgba(148, 163, 184, 0.14);
            color: #F8FAFC;
            border-color: rgba(148, 163, 184, 0.20);
        }}
        QPushButton:checked {{
            background: rgba(99, 102, 241, 0.30);
            color: #E0E7FF;
            border-color: rgba(99, 102, 241, 0.65);
        }}
        """
    btn.setStyleSheet(style)
    return btn


class CropPopover(QFrame):
    """Sleek dark glass popover for Clean Mode, Fill/Fit aspect, and pixel crop sliders."""

    profile_changed = Signal(str, object)  # slot, DeviceProfile
    pick_source_requested = Signal(str)    # slot
    clear_source_requested = Signal(str)   # slot

    def __init__(self, profiles: dict[str, DeviceProfile], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._profiles = profiles
        self._active_slot = "laptop"
        self._updating_ui = False

        self.setObjectName("cropPopover")
        self.setFixedWidth(416)
        self.setStyleSheet(
            f"""
            QFrame#cropPopover {{
                background: {Palette.GLASS_BG_STRONG};
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 16px;
            }}
            """
        )
        apply_soft_shadow(self, blur_radius=38, y_offset=14, alpha=190)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Header + Device Selector tabs
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("Display & Smart Crop", self)
        title.setFont(make_font(10, QFont.Weight.DemiBold))
        title.setStyleSheet("color: #F8FAFC; background: transparent;")
        header.addWidget(title, 1)

        self._tab_laptop = _make_pill_button("Desktop", checkable=True, parent=self)
        self._tab_laptop.setFixedHeight(26)
        self._tab_phone = _make_pill_button("Mobile", checkable=True, parent=self)
        self._tab_phone.setFixedHeight(26)
        self._tab_laptop.clicked.connect(lambda: self.select_slot("laptop"))
        self._tab_phone.clicked.connect(lambda: self.select_slot("phone"))
        header.addWidget(self._tab_laptop)
        header.addWidget(self._tab_phone)
        root.addLayout(header)

        # Clean Mode one-click toggle row
        clean_row = QHBoxLayout()
        clean_row.setSpacing(10)
        clean_info = QVBoxLayout()
        clean_info.setSpacing(1)
        clean_title = QLabel("Clean Mode", self)
        clean_title.setFont(make_font(9, QFont.Weight.DemiBold))
        clean_title.setStyleSheet("color: #E2E8F0; background: transparent;")
        self._clean_hint = QLabel("Trims browser tabs & taskbar", self)
        self._clean_hint.setFont(make_font(8, QFont.Weight.Normal))
        self._clean_hint.setStyleSheet("color: #94A3B8; background: transparent;")
        clean_info.addWidget(clean_title)
        clean_info.addWidget(self._clean_hint)
        clean_row.addLayout(clean_info, 1)

        self._clean_toggle = _make_pill_button("Off", checkable=True, accent=True, parent=self)
        self._clean_toggle.setFixedWidth(74)
        self._clean_toggle.setFixedHeight(28)
        self._clean_toggle.toggled.connect(self._on_clean_toggled)
        clean_row.addWidget(self._clean_toggle)
        root.addLayout(clean_row)

        # Fill / Fit Aspect Mode row
        fit_row = QHBoxLayout()
        fit_row.setSpacing(8)
        fit_lbl = QLabel("Aspect Mode", self)
        fit_lbl.setFont(make_font(9, QFont.Weight.DemiBold))
        fit_lbl.setStyleSheet("color: #E2E8F0; background: transparent;")
        fit_row.addWidget(fit_lbl, 1)

        self._btn_cover = _make_pill_button("Fill (Cover)", checkable=True, parent=self)
        self._btn_cover.setFixedHeight(28)
        self._btn_contain = _make_pill_button("Fit (Contain)", checkable=True, parent=self)
        self._btn_contain.setFixedHeight(28)
        self._btn_cover.clicked.connect(lambda: self._on_fit_changed("cover"))
        self._btn_contain.clicked.connect(lambda: self._on_fit_changed("contain"))
        fit_row.addWidget(self._btn_cover)
        fit_row.addWidget(self._btn_contain)
        root.addLayout(fit_row)

        # Collapsible Fine-Tune Crop Sliders
        self._sliders_toggle = QPushButton("Fine-Tune Crop (px)  ▸", self)
        self._sliders_toggle.setCheckable(True)
        self._sliders_toggle.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._sliders_toggle.setFont(make_font(9, QFont.Weight.Medium))
        self._sliders_toggle.setStyleSheet(
            """
            QPushButton {
                text-align: left;
                color: #94A3B8;
                background: rgba(15, 23, 42, 0.55);
                border: 1px solid rgba(148, 163, 184, 0.14);
                border-radius: 8px;
                padding: 6px 10px;
            }
            QPushButton:hover {
                color: #F1F5F9;
                border-color: rgba(148, 163, 184, 0.30);
            }
            """
        )
        self._sliders_toggle.toggled.connect(self._on_sliders_expanded)
        root.addWidget(self._sliders_toggle)

        self._sliders_box = QWidget(self)
        sliders_layout = QVBoxLayout(self._sliders_box)
        sliders_layout.setContentsMargins(2, 2, 2, 2)
        sliders_layout.setSpacing(8)

        self._sliders: dict[str, QSlider] = {}
        self._value_labels: dict[str, QLabel] = {}
        for key, label in (("top", "Top"), ("bottom", "Bottom"), ("left", "Left"), ("right", "Right")):
            row = QHBoxLayout()
            row.setSpacing(10)
            name_lbl = QLabel(label, self._sliders_box)
            name_lbl.setFixedWidth(48)
            name_lbl.setFont(make_font(8, QFont.Weight.Medium))
            name_lbl.setStyleSheet("color: #CBD5E1; background: transparent;")

            slider = QSlider(Qt.Orientation.Horizontal, self._sliders_box)
            slider.setRange(0, 300)
            slider.setSingleStep(1)
            slider.setPageStep(10)
            slider.valueChanged.connect(lambda val, k=key: self._on_slider_changed(k, val))

            val_lbl = QLabel("0 px", self._sliders_box)
            val_lbl.setFixedWidth(44)
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val_lbl.setFont(make_font(8, QFont.Weight.Medium))
            val_lbl.setStyleSheet("color: #94A3B8; background: transparent;")

            row.addWidget(name_lbl)
            row.addWidget(slider, 1)
            row.addWidget(val_lbl)
            sliders_layout.addLayout(row)

            self._sliders[key] = slider
            self._value_labels[key] = val_lbl

        self._sliders_box.hide()
        root.addWidget(self._sliders_box)

        # Divider + Device Action Footer
        sep = QFrame(self)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: rgba(148, 163, 184, 0.14); border: none;")
        root.addWidget(sep)

        footer = QHBoxLayout()
        footer.setSpacing(6)

        btn_reset = _make_pill_button("Reset Crop", "Restore default Clean Mode preset", parent=self)
        btn_reset.setFixedHeight(28)
        btn_reset.clicked.connect(self._on_reset_preset)

        btn_change = _make_pill_button("Change Source", "Pick a screen or window", parent=self)
        btn_change.setFixedHeight(28)
        btn_change.clicked.connect(lambda: self.pick_source_requested.emit(self._active_slot))

        btn_clear = _make_pill_button("Clear", "Stop streaming on this device", danger=True, parent=self)
        btn_clear.setFixedHeight(28)
        btn_clear.clicked.connect(lambda: self.clear_source_requested.emit(self._active_slot))

        footer.addWidget(btn_reset)
        footer.addStretch(1)
        footer.addWidget(btn_change)
        footer.addWidget(btn_clear)
        root.addLayout(footer)

        self.select_slot("laptop")
        self.hide()

    def sync_profiles(self, profiles: dict[str, DeviceProfile]) -> None:
        self._profiles = profiles
        self._refresh_fields()

    def select_slot(self, slot: str) -> None:
        self._active_slot = slot
        self._refresh_fields()

    def _refresh_fields(self) -> None:
        self._updating_ui = True
        try:
            profile = self._profiles[self._active_slot]
            self._tab_laptop.setChecked(self._active_slot == "laptop")
            self._tab_phone.setChecked(self._active_slot == "phone")
            self._tab_laptop.setText(self._profiles["laptop"].label[:12])
            self._tab_phone.setText(self._profiles["phone"].label[:12])

            self._clean_toggle.setChecked(profile.clean_mode)
            self._clean_toggle.setText("On" if profile.clean_mode else "Off")
            self._clean_hint.setText(
                "Trims browser tabs (85px) & taskbar (48px)"
                if self._active_slot == "laptop"
                else "Trims window title bar for borderless phone view"
            )

            self._btn_cover.setChecked(profile.fit_mode == "cover")
            self._btn_contain.setChecked(profile.fit_mode == "contain")

            values = {
                "top": profile.crop_top,
                "bottom": profile.crop_bottom,
                "left": profile.crop_left,
                "right": profile.crop_right,
            }
            for key, val in values.items():
                self._sliders[key].setValue(val)
                self._value_labels[key].setText(f"{val} px")
        finally:
            self._updating_ui = False
        self.adjustSize()

    def _on_sliders_expanded(self, expanded: bool) -> None:
        self._sliders_toggle.setText("Fine-Tune Crop (px)  ▾" if expanded else "Fine-Tune Crop (px)  ▸")
        self._sliders_box.setVisible(expanded)
        self.adjustSize()
        # Ask parent to re-anchor popover upward cleanly
        if self.parentWidget() is not None and hasattr(self.parentWidget(), "reposition_overlays"):
            self.parentWidget().reposition_overlays()

    def _on_clean_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        profile = self._profiles[self._active_slot]
        profile.clean_mode = checked
        self._clean_toggle.setText("On" if checked else "Off")
        self.profile_changed.emit(self._active_slot, profile)

    def _on_fit_changed(self, mode: str) -> None:
        if self._updating_ui:
            return
        profile = self._profiles[self._active_slot]
        profile.fit_mode = mode
        self._btn_cover.setChecked(mode == "cover")
        self._btn_contain.setChecked(mode == "contain")
        self.profile_changed.emit(self._active_slot, profile)

    def _on_slider_changed(self, key: str, value: int) -> None:
        self._value_labels[key].setText(f"{value} px")
        if self._updating_ui:
            return
        profile = self._profiles[self._active_slot]
        setattr(profile, f"crop_{key}", value)
        if not profile.clean_mode and value > 0:
            profile.clean_mode = True
            self._updating_ui = True
            self._clean_toggle.setChecked(True)
            self._clean_toggle.setText("On")
            self._updating_ui = False
        self.profile_changed.emit(self._active_slot, profile)

    def _on_reset_preset(self) -> None:
        default = default_device_profile(self._active_slot)
        current = self._profiles[self._active_slot]
        current.clean_mode = default.clean_mode
        current.crop_top = default.crop_top
        current.crop_bottom = default.crop_bottom
        current.crop_left = default.crop_left
        current.crop_right = default.crop_right
        current.fit_mode = default.fit_mode
        self._refresh_fields()
        self.profile_changed.emit(self._active_slot, current)


class FloatingControlBar(QFrame):
    """Auto-hiding glassmorphic floating pill dock at the bottom center of the stage."""

    pick_laptop_requested = Signal()
    pick_phone_requested = Signal()
    toggle_clean_mode_requested = Signal()
    toggle_crop_popover_requested = Signal()
    toggle_pause_requested = Signal()
    swap_sources_requested = Signal()
    clear_all_requested = Signal()
    toggle_fullscreen_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._is_hovered = False
        self._pinned_open = False
        self._visible_target = True

        self.setObjectName("floatingControlBar")
        self.setFixedHeight(48)
        self.setStyleSheet(
            f"""
            QFrame#floatingControlBar {{
                background: {Palette.GLASS_BG};
                border: 1px solid rgba(148, 163, 184, 0.22);
                border-radius: 24px;
            }}
            """
        )

        # Opacity animation for smooth 2.5s auto-hide fade out / wake fade in
        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_effect)

        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(260)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.finished.connect(self._on_fade_finished)

        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(2500)
        self._idle_timer.timeout.connect(self._try_auto_hide)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(4)

        self._btn_laptop = _make_pill_button("Desktop Source", "Choose screen or window for Desktop", parent=self)
        self._btn_phone = _make_pill_button("Mobile Source", "Choose screen or window for Mobile", parent=self)
        self._btn_clean = _make_pill_button(
            "Clean Mode", "Toggle smart crop (hides browser tabs & taskbar)", checkable=True, accent=True, parent=self
        )
        self._btn_crop = _make_pill_button(
            "Crop && Fit", "Fine-tune crop sliders & Fill/Fit aspect mode", checkable=True, parent=self
        )
        self._btn_pause = _make_pill_button("Pause", "Pause or resume live streams", checkable=True, parent=self)
        self._btn_swap = _make_pill_button("Swap", "Swap Desktop and Mobile sources", parent=self)
        self._btn_clear = _make_pill_button("Clear", "Clear all active streams", danger=True, parent=self)
        self._btn_fullscreen = _make_pill_button("Fullscreen", "Toggle Borderless Fullscreen (F11)", parent=self)

        self._btn_laptop.clicked.connect(self.pick_laptop_requested.emit)
        self._btn_phone.clicked.connect(self.pick_phone_requested.emit)
        self._btn_clean.clicked.connect(self.toggle_clean_mode_requested.emit)
        self._btn_crop.clicked.connect(self.toggle_crop_popover_requested.emit)
        self._btn_pause.clicked.connect(self.toggle_pause_requested.emit)
        self._btn_swap.clicked.connect(self.swap_sources_requested.emit)
        self._btn_clear.clicked.connect(self.clear_all_requested.emit)
        self._btn_fullscreen.clicked.connect(self.toggle_fullscreen_requested.emit)

        layout.addWidget(self._btn_laptop)
        layout.addWidget(self._btn_phone)
        layout.addWidget(self._make_divider())
        layout.addWidget(self._btn_clean)
        layout.addWidget(self._btn_crop)
        layout.addWidget(self._make_divider())
        layout.addWidget(self._btn_pause)
        layout.addWidget(self._btn_swap)
        layout.addWidget(self._btn_clear)
        layout.addWidget(self._make_divider())
        layout.addWidget(self._btn_fullscreen)

        self.adjustSize()
        self._idle_timer.start()

    def _make_divider(self) -> QFrame:
        div = QFrame(self)
        div.setFixedSize(1, 20)
        div.setStyleSheet("background: rgba(148, 163, 184, 0.20); border: none;")
        return div

    # -- State Synchronization --------------------------------------------
    def set_clean_mode_active(self, active: bool) -> None:
        self._btn_clean.setChecked(active)

    def set_crop_popover_open(self, opened: bool) -> None:
        self._pinned_open = opened
        self._btn_crop.setChecked(opened)
        if opened:
            self.notify_activity()
            self._idle_timer.stop()
        else:
            self._idle_timer.start()

    def set_paused(self, paused: bool) -> None:
        self._btn_pause.setChecked(paused)
        self._btn_pause.setText("Resume" if paused else "Pause")
        self.adjustSize()

    def set_fullscreen(self, is_fullscreen: bool) -> None:
        self._btn_fullscreen.setText("Exit Fullscreen" if is_fullscreen else "Fullscreen")
        self.adjustSize()

    # -- Auto-Hide Activity Logic -----------------------------------------
    def notify_activity(self) -> None:
        """Wake the floating bar smoothly and restart the 2.5s inactivity timer."""
        if not self._visible_target or not self.isVisible():
            self._visible_target = True
            self.show()
            self._fade_anim.stop()
            self._fade_anim.setStartValue(self._opacity_effect.opacity())
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        if not self._is_hovered and not self._pinned_open:
            self._idle_timer.start()

    def _try_auto_hide(self) -> None:
        if self._is_hovered or self._pinned_open:
            return
        self._visible_target = False
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self._opacity_effect.opacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_finished(self) -> None:
        if not self._visible_target and self._opacity_effect.opacity() <= 0.02:
            self.hide()

    def enterEvent(self, event) -> None:
        self._is_hovered = True
        self._idle_timer.stop()
        self.notify_activity()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._is_hovered = False
        if not self._pinned_open:
            self._idle_timer.start()
        super().leaveEvent(event)
