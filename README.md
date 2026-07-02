# TabsLite PC

A lightweight Ubuntu/Linux desktop companion to the
[TabsLite](https://github.com/your/Tabs-Lite) Android app. Search guitar tabs,
save them to favorites and playlists, transpose, set a custom capo, create your
own tabs, and print to PDF.

It talks to the same two backends the Android app uses: Ultimate Guitar's public
API for search, and the `tabslite` Firebase Firestore project (public read) for
tab content. No account or API key setup is needed.

## Features

- **Search** tabs and save them to **Favorites** or named **playlists**.
- **Import/export playlists to JSON** (self-contained — tab content is included).
- **Display tabs** with chords aligned above lyrics in a monospace view.
- **Transpose** up/down by half steps.
- **Custom capo** per tab — shown at the top of the view and included in exports.
- **Print to PDF** with portrait/landscape, adjustable font size, and an
  *n*-columns-per-page layout (long lines wrap to the column width).
- **Bulk export** an entire playlist or all favorites to a single PDF.
- **Chord cheat sheet** — print a one-page-or-more PDF of fingering charts for
  every distinct chord used in a playlist or your favorites (the *Chords*
  button), with each chord's transpose applied. Fingerings come from the same
  Firestore chart data the Android app shows when you tap a chord.
- **Create your own tabs** (stored locally), then favorite, transpose, and print
  them like any other.
- **Push to Web** — publish a tab you created to the public TabsLite server
  (artist → song → tab, submitted as *pending* for moderation, same as the
  Android app).
- **Multi-select** in the Favorites/Playlists lists to remove or print several
  songs at once (Ctrl/Shift-click).
- **Import Android backups** — reads the TabsLite Android backup JSON
  (`{"playlists": [...]}`), merging into existing playlists by name and skipping
  duplicates; missing tab content is downloaded in the background.
- **Font picker** — choose among bundled monospace fonts (DejaVu Sans Mono,
  JetBrains Mono, Source Code Pro, Ubuntu Mono, Liberation Mono); the choice is
  remembered.

## Fonts

Conda's Tk is built without Xft and can't see system (fontconfig) fonts, so it
otherwise falls back to a core font that lacks accented glyphs (ß, ä, é …). The
app bundles a few monospace TTFs (`tabslite/assets/fonts/`) and registers them
with the X server's font path at startup via `mkfontscale`/`xset` (part of the
`x11-xserver-utils` and `xfonts-utils` packages, normally present on Ubuntu).
If that ever fails, it falls back to the best available system monospace font.

## Setup

Uses a conda environment. The only third-party dependency is `reportlab`
(`tkinter` and `sqlite3` ship with Python).

```bash
conda create -y -n tabslitepc python=3.11
conda activate tabslitepc
pip install -r requirements.txt
```

## Run

```bash
conda activate tabslitepc
python main.py
```

## Building a standalone executable

[PyInstaller](https://pyinstaller.org) bundles Python, Tk, reportlab and the
fonts into a single self-contained executable (no Python install needed to run
it):

```bash
pip install pyinstaller
pyinstaller tabslitepc.spec        # -> dist/TabsLitePC (or TabsLitePC.exe)
```

PyInstaller cannot cross-compile, so each platform's binary must be built on
that platform. The [`Build standalone binaries`](.github/workflows/build.yml)
GitHub Actions workflow does this automatically for Linux, macOS and Windows:
run it manually from the Actions tab to get downloadable artifacts, or push a
`vX.Y.Z` tag to also attach the binaries to a GitHub Release.

> The bundled-font registration in `fonts.py` is a Linux/conda-Tk workaround; on
> macOS and Windows those calls no-op and Tk uses its own fonts. PDF export is
> unaffected — it registers the bundled DejaVu Sans Mono with reportlab directly,
> so exported PDFs render identically on all three platforms.

## Creating tabs

In the **New Tab** dialog, write lyrics normally and put chords in square
brackets inline, e.g. `[Am]Hello [G]world`. Put a section label on its own line
in brackets, e.g. `[Verse 1]`. Created tabs are saved locally and added to
Favorites.

## Publishing tabs

For a tab you created, open it and click **Push to Web**. Pick a genre,
difficulty and tuning, then confirm. The app reuses an existing artist/song by
name if one exists, otherwise creates them, and submits the tab with
`status: "pending"`. Like the Android app, this goes through server-side
moderation before it shows up in search, and it cannot be deleted from the
client.

## Data location

Everything is stored in a single SQLite database at
`~/.local/share/tabslitepc/tabslite.db`.

## Project layout

| File | Purpose |
|------|---------|
| `tabslite/api.py` | Ultimate Guitar search + Firestore tab fetch |
| `tabslite/chords.py` | Chord transposition |
| `tabslite/tabparser.py` | Parse UG markup into chord/lyric render lines |
| `tabslite/storage.py` | SQLite storage, playlists, favorites, JSON import/export |
| `tabslite/pdf.py` | ReportLab PDF export (orientation/font/columns/wrap/bulk) |
| `tabslite/gui.py` | Tkinter UI |
| `main.py` | Entry point |
