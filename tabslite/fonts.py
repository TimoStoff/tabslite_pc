"""Make a proper monospace font available to Tk.

Conda's Tk is built without Xft, so it can't see fontconfig fonts (DejaVu Sans
Mono is usually installed but invisible) and falls back to the X core "gothic"
font, which lacks Latin-1 glyphs (e.g. ß, ä). To work around this we register a
bundled DejaVu Sans Mono with the X server's core font path, then verify Tk can
use it. If anything fails we fall back to the best system monospace font that
actually renders accented characters at a consistent width.
"""

import os
import shutil
import subprocess
import tkinter.font as tkfont

_ASSET_FONTS = os.path.join(os.path.dirname(__file__), "assets", "fonts")
_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".local", "share", "tabslitepc", "fonts")
_BUNDLED_FAMILY = "DejaVu Sans Mono"

# Preference order when falling back to whatever the system already exposes.
_FALLBACKS = [
    "DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono", "Ubuntu Mono",
    "Consolas", "Menlo", "Courier New", "FreeMono", "Courier 10 Pitch",
    "Latin Modern Typewriter", "Courier",
]
# characters that the broken fallback font renders at the wrong width
_PROBE = "AaMäöüßéñç0#"


def _covers(family):
    """True if `family` is monospace AND renders accented glyphs (all probe
    characters share one advance width)."""
    try:
        f = tkfont.Font(family=family, size=11)
        return len({f.measure(c) for c in _PROBE}) == 1
    except Exception:
        return False


def _register_bundled():
    """Copy the bundled TTFs into a cache dir and add it to the X font path."""
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        for ttf in ("DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"):
            src, dst = os.path.join(_ASSET_FONTS, ttf), os.path.join(_CACHE_DIR, ttf)
            if os.path.exists(src) and not os.path.exists(dst):
                shutil.copy(src, dst)
        for cmd in (["mkfontscale", _CACHE_DIR], ["mkfontdir", _CACHE_DIR],
                    ["xset", "+fp", _CACHE_DIR], ["xset", "fp", "rehash"]):
            subprocess.run(cmd, check=False, capture_output=True, timeout=10)
        return True
    except Exception:
        return False


def choose_mono_family():
    """Return the name of a usable monospace family, registering the bundled
    font first if needed."""
    available = {f.lower(): f for f in tkfont.families()}
    if _BUNDLED_FAMILY.lower() not in available:
        _register_bundled()
        available = {f.lower(): f for f in tkfont.families()}

    for pref in _FALLBACKS:
        fam = available.get(pref.lower())
        if fam and _covers(fam):
            return fam
    # last resort: any monospace family with full coverage
    for fam in sorted(available.values()):
        if _covers(fam):
            return fam
    return tkfont.nametofont("TkFixedFont").actual("family")
