"""Make a curated set of monospace fonts available to Tk.

Conda's Tk is built without Xft, so it can't see fontconfig fonts and falls back
to the X core "gothic" font, which lacks Latin-1 glyphs (e.g. ß, ä). To work
around this we register the bundled TTFs (in assets/fonts) with the X server's
core font path, then let the app pick among the ones Tk can actually use.
"""

import os
import shutil
import subprocess
import tkinter.font as tkfont

_ASSET_FONTS = os.path.join(os.path.dirname(__file__), "assets", "fonts")
_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".local", "share", "tabslitepc", "fonts")

# Curated, preference-ordered list of bundled families (the dropdown shows these).
_FAMILIES = [
    "DejaVu Sans Mono", "JetBrains Mono", "Source Code Pro",
    "Ubuntu Mono", "Liberation Mono",
]
# characters a broken fallback font renders at the wrong width
_PROBE = "AaMäöüßéñç0#"
_registered = False


def _covers(family):
    """True if `family` is monospace AND renders accented glyphs (all probe
    characters share a single advance width)."""
    try:
        f = tkfont.Font(family=family, size=11)
        return len({f.measure(c) for c in _PROBE}) == 1
    except Exception:
        return False


def _register_bundled():
    """Copy bundled TTFs into a cache dir and add it to the X core font path."""
    global _registered
    if _registered:
        return
    _registered = True
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        for ttf in os.listdir(_ASSET_FONTS):
            if ttf.lower().endswith(".ttf"):
                dst = os.path.join(_CACHE_DIR, ttf)
                if not os.path.exists(dst):
                    shutil.copy(os.path.join(_ASSET_FONTS, ttf), dst)
        for cmd in (["mkfontscale", _CACHE_DIR], ["mkfontdir", _CACHE_DIR],
                    ["xset", "+fp", _CACHE_DIR], ["xset", "fp", "rehash"]):
            subprocess.run(cmd, check=False, capture_output=True, timeout=10)
    except Exception:
        pass  # fall back to whatever fonts Tk already has


def available_families():
    """The usable monospace families to offer, best first. Always non-empty."""
    _register_bundled()
    present = {f.lower() for f in tkfont.families()}
    # return our nicely-cased names (Tk matches family names case-insensitively)
    usable = [f for f in _FAMILIES if f.lower() in present and _covers(f)]
    if usable:
        return usable
    # nothing bundled worked: fall back to any covered monospace family
    for fam in sorted(present.values()):
        if _covers(fam):
            return [fam]
    return [tkfont.nametofont("TkFixedFont").actual("family")]
