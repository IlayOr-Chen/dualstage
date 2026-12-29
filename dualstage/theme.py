"""Dark Obsidian Studio theme, color tokens, and QSS styling for DualStage."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget


class Palette:
    """Centralized color tokens for the Dark Obsidian Studio aesthetic."""

    # Studio background gradient
    BG_TOP = "#070B14"
    BG_BOTTOM = "#0F172A"
    BG_SURFACE = "#0D1424"
    BG_ELEVATED = "#131C31"

    # Ambient radial glows painted behind each device chassis
    GLOW_LAPTOP_PRIMARY = QColor(79, 70, 229, 42)    # Indigo
    GLOW_LAPTOP_SECONDARY = QColor(6, 182, 212, 24)  # Cyan
    GLOW_PHONE_TEAL = QColor(20, 184, 166, 38)       # Teal

    # Device titanium hardware palette
    BEZEL_TOP = "#2C3547"
    BEZEL_MID = "#19202E"
    BEZEL_BOTTOM = "#101521"
    BEZEL_BORDER = "rgba(148, 163, 184, 0.22)"
    BEZEL_SPECULAR = QColor(226, 232, 240, 38)
    SCREEN_BG = "#060911"
    SCREEN_EMPTY_TOP = "#0C1322"
    SCREEN_EMPTY_BOTTOM = "#080D18"

    # Accents & states
    ACCENT_PRIMARY = "#6366F1"   # Indigo-500
    ACCENT_CYAN = "#22D3EE"      # Cyan-400
    ACCENT_TEAL = "#14B8A6"      # Teal-500
    ACCENT_HOVER = "#818CF8"     # Indigo-400
    LIVE_DOT = "#F43F5E"         # Studio broadcast rose-red
    PAUSED_DOT = "#F59E0B"       # Warm amber
    SUCCESS = "#10B981"

    # Typography
    TEXT_PRIMARY = "#F1F5F9"
    TEXT_SECONDARY = "#94A3B8"
    TEXT_MUTED = "#64748B"

    # Glassmorphism surfaces
    GLASS_BG = "rgba(13, 20, 36, 0.80)"
    GLASS_BG_STRONG = "rgba(11, 17, 30, 0.92)"
    GLASS_BORDER = "rgba(148, 163, 184, 0.18)"
    GLASS_BORDER_HOVER = "rgba(99, 102, 241, 0.65)"


@lru_cache(maxsize=1)
def resolve_ui_font_family() -> str:
    """Resolve and cache the best installed modern sans-serif font on Windows.

    Memoized with ``lru_cache`` so repeated calls inside 45 FPS ``paintEvent``
    handlers do not re-query the OS font database.

    Returns:
        The first matching font family name, falling back to ``"Segoe UI"``.
    """
    available = set(QFontDatabase.families())
    preferred = [
        "Segoe UI Variable Display",
        "Segoe UI Variable Text",
        "Segoe UI Variable",
        "Inter",
        "Segoe UI",
    ]
    for family in preferred:
        if family in available:
            return family
    return "Segoe UI"


def make_font(
    size_pt: int,
    weight: QFont.Weight = QFont.Weight.Normal,
    family: str | None = None,
) -> QFont:
    """Create an anti-aliased ``QFont`` configured for the application UI.

    Args:
        size_pt: Point size of the font.
        weight: Qt font weight (e.g. ``Normal``, ``Medium``, ``DemiBold``, ``Bold``).
        family: Optional explicit font family; defaults to ``resolve_ui_font_family()``.

    Returns:
        Configured ``QFont`` instance with ``PreferAntialias`` enabled.
    """
    font = QFont(family or resolve_ui_font_family(), size_pt)
    font.setWeight(weight)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def apply_soft_shadow(
    widget: QWidget,
    blur_radius: int = 36,
    y_offset: int = 12,
    alpha: int = 150,
) -> QGraphicsDropShadowEffect:
    """Attach a smooth dark drop shadow to a floating widget or modal dialog.

    Args:
        widget: Target widget to receive the graphics effect.
        blur_radius: Shadow blur radius in logical pixels.
        y_offset: Vertical shadow offset in logical pixels.
        alpha: Shadow opacity (0–255).

    Returns:
        The installed ``QGraphicsDropShadowEffect`` instance.
    """
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(blur_radius)
    shadow.setOffset(0, y_offset)
    shadow.setColor(QColor(2, 6, 18, alpha))
    widget.setGraphicsEffect(shadow)
    return shadow


def build_app_stylesheet(font_family: str) -> str:
    """Build the global Qt stylesheet (QSS) for tooltips, scrollbars, and sliders.

    Args:
        font_family: Resolved UI font family name to embed in the root ``QWidget`` rule.

    Returns:
        Complete QSS string ready to pass to ``QApplication.setStyleSheet()``.
    """
    return f"""
    QWidget {{
        font-family: "{font_family}", "Segoe UI", sans-serif;
        color: {Palette.TEXT_PRIMARY};
    }}

    QToolTip {{
        background-color: #0F172A;
        color: #E2E8F0;
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 6px;
        padding: 5px 9px;
        font-size: 11px;
    }}

    QScrollArea {{
        border: none;
        background: transparent;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: rgba(148, 163, 184, 0.28);
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: rgba(148, 163, 184, 0.48);
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 0 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: rgba(148, 163, 184, 0.28);
        border-radius: 4px;
        min-width: 28px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: rgba(148, 163, 184, 0.48);
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: transparent;
        width: 0px;
    }}

    QSlider::groove:horizontal {{
        height: 4px;
        background: rgba(148, 163, 184, 0.22);
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {Palette.ACCENT_PRIMARY}, stop:1 {Palette.ACCENT_CYAN});
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: #F8FAFC;
        border: 2px solid {Palette.ACCENT_PRIMARY};
        width: 12px;
        height: 12px;
        margin: -5px 0;
        border-radius: 7px;
    }}
    QSlider::handle:horizontal:hover {{
        background: #FFFFFF;
        border-color: {Palette.ACCENT_CYAN};
    }}
    """
