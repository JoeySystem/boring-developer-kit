"""The one Qt look every Console entry point uses: Fusion and the bundled font.

The stylesheets in `sheets.py` set colours, radii and font sizes, but every
sub-control they leave out (combo-box arrows, scroll-bar handles, check marks,
slider grooves, focus frames) is still drawn by the platform style. Without a
fixed style the offscreen snapshots (Fusion), a source run on macOS and the
macOS / Windows installers (each their native style) drew those differently.
Fusion is built into Qt, so it needs no plugin and looks the same everywhere.
The first family in tokens.FONT_FAMILY, HarmonyOS Sans SC, ships in the assets
(style/fonts.py), so every one of those also draws the same letters.
"""

from __future__ import annotations

import logging

from controller_config.style.fonts import register_console_fonts

CONSOLE_QT_STYLE = "Fusion"

_LOG = logging.getLogger(__name__)


def apply_console_look(app) -> bool:
    """Register the bundled fonts and set Fusion on `app`, before any window or
    stylesheet exists.

    Returns False and keeps the current style if Qt cannot create Fusion.
    """
    from PySide6.QtWidgets import QStyleFactory

    register_console_fonts()
    style = QStyleFactory.create(CONSOLE_QT_STYLE)
    if style is None:
        _LOG.warning("Qt style %s unavailable; keeping %s", CONSOLE_QT_STYLE,
                     app.style().name() if app.style() is not None else "none")
        return False
    app.setStyle(style)
    return True
