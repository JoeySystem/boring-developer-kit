"""Fonts that ship inside the Console.

HarmonyOS Sans SC is the first family in tokens.FONT_FAMILY. It is bundled
unmodified (one variable font with every weight, Chinese, Japanese kana and
Latin) together with its licence: the HarmonyOS Sans Fonts License Agreement
allows bundling unmodified copies with software, asks for a prominent notice
in the software (Settings › 更新 › 电脑软件) and for the agreement to travel
with every copy. Do not subset, rename or re-save the font file.
"""

from __future__ import annotations

import logging
from importlib.resources import files

BUNDLED_FONTS = ("fonts/HarmonyOS_Sans_SC.ttf",)
FONT_LICENSE = "fonts/HarmonyOS_Sans_LICENSE.txt"
FONT_NOTICE_NAME = "HarmonyOS Sans"

_LOG = logging.getLogger(__name__)
_registered: list[str] | None = None


def _asset(name: str):
    return files("controller_config.assets").joinpath(name)


def register_console_fonts() -> list[str]:
    """Register the bundled fonts once per process; returns their family names.

    Needs a QGuiApplication. A missing or unreadable file is logged and skipped,
    so the next family in tokens.FONT_FAMILY takes over.
    """
    global _registered
    if _registered is not None:
        return list(_registered)
    from PySide6.QtGui import QFontDatabase

    families: list[str] = []
    for name in BUNDLED_FONTS:
        resource = _asset(name)
        if not resource.is_file():
            continue  # not shipped (community build): the next family in FONT_FAMILY takes over
        try:
            font_id = QFontDatabase.addApplicationFont(str(resource))
            if font_id < 0:  # not a plain file on disk (a zipped resource)
                font_id = QFontDatabase.addApplicationFontFromData(resource.read_bytes())
        except OSError as exc:
            _LOG.warning("Bundled font %s unreadable: %s", name, exc)
            continue
        if font_id < 0:
            _LOG.warning("Qt could not load bundled font %s", name)
            continue
        for family in QFontDatabase.applicationFontFamilies(font_id):
            if family not in families:
                families.append(family)
    _registered = families
    return list(families)


def font_bundled() -> bool:
    """True when the font and its licence ship with this build (the community kit leaves them out)."""
    return _asset(BUNDLED_FONTS[0]).is_file() and _asset(FONT_LICENSE).is_file()


def font_license_text() -> str:
    """The licence as shipped, with plain line ends and without the blank padding at the end."""
    raw = _asset(FONT_LICENSE).read_bytes()
    return raw.replace(b"\x00", b"").decode("utf-8").replace("\r\n", "\n").rstrip()
