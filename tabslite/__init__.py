"""TabsLite PC — a lightweight desktop guitar-tab app."""

import os
import sys

__version__ = "1.0.0"


def asset_path(*parts):
    """Absolute path to a bundled asset, working both from source and from a
    PyInstaller build (where data files live under sys._MEIPASS)."""
    if getattr(sys, "frozen", False):
        base = os.path.join(sys._MEIPASS, "tabslite", "assets")  # noqa: SLF001
    else:
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    return os.path.join(base, *parts)
