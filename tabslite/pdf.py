"""Export one or more tabs to a PDF using ReportLab.

Supports portrait/landscape, an adjustable monospace font size, and an
n-columns-per-page layout. Long lines are wrapped to the column width while
keeping each chord line glued above its lyric line.
"""

import io
import os
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Flowable, Frame, KeepTogether,
                                NextPageTemplate, PageBreak, PageTemplate,
                                Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle, XPreformatted)
from reportlab.lib.styles import ParagraphStyle

from . import asset_path, tabparser

CHORD_COLOR = "#1565C0"
_MARGIN = 15 * mm
_COL_GAP = 8 * mm
_CHAR_W = 0.6  # monospace advance width as a fraction of the font size

# A bundled Unicode monospace font, so accented lyrics (Romanian ă/ș/ț, etc.)
# render instead of falling back to Courier's missing-glyph box. Falls back to
# the built-in Type1 fonts if registration fails for any reason.
_FONT_DIR = asset_path("fonts")
_MONO = "Courier"
_MONO_BOLD = "Courier-Bold"
_fonts_registered = False


def _register_fonts():
    global _fonts_registered, _MONO, _MONO_BOLD
    if _fonts_registered:
        return
    _fonts_registered = True
    try:
        pdfmetrics.registerFont(TTFont("DejaVuSansMono",
                                       os.path.join(_FONT_DIR, "DejaVuSansMono.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVuSansMono-Bold",
                                       os.path.join(_FONT_DIR, "DejaVuSansMono-Bold.ttf")))
        pdfmetrics.registerFontFamily("DejaVuSansMono", normal="DejaVuSansMono",
                                      bold="DejaVuSansMono-Bold")
        _MONO, _MONO_BOLD = "DejaVuSansMono", "DejaVuSansMono-Bold"
    except Exception:
        pass  # keep the Courier fallback

# Autofit search bounds: per song, pick a font size in [MIN, MAX] and 1..3
# columns so the song fills its page(s) as closely as possible.
_AUTOFIT_MIN = 7
_AUTOFIT_MAX = 12
_DEFAULT_FONT = 9
_AUTOFIT_MAX_COLS = 3


def _column_chars(page_width, font_size, columns):
    usable = page_width - 2 * _MARGIN - (columns - 1) * _COL_GAP
    col_width = usable / columns
    return max(8, int(col_width / (font_size * _CHAR_W)))


def _wrap_pair(chord, lyric, width):
    """Wrap an aligned (chord, lyric) pair to `width` columns, preferring to
    break where neither a chord token nor a lyric word would be split."""
    n = max(len(chord), len(lyric))
    chord, lyric = chord.ljust(n), lyric.ljust(n)
    segments = []
    start = 0
    while start < n:
        end = min(start + width, n)
        if end < n:
            brk = -1
            for col in range(end, start + 1, -1):
                if chord[col - 1] == " " and lyric[col - 1] == " ":
                    brk = col
                    break
            if brk > start:
                end = brk
        segments.append((chord[start:end].rstrip(), lyric[start:end].rstrip()))
        start = end
    return segments or [("", "")]


def _tab_flowables(tab, styles, max_chars):
    """Build the flowable list for a single tab dict."""
    title, sub, meta, header, chord_st, lyric_st = styles
    flow = [Paragraph(escape(tab.get("song_name", "Untitled")), title)]
    if tab.get("artist_name"):
        flow.append(Paragraph(escape(tab["artist_name"]), sub))

    bits = []
    capo = tab.get("capo", 0)
    if capo:
        bits.append(f"Capo {capo}")
    transpose = tab.get("transpose", 0)
    if transpose:
        bits.append(f"Transposed {transpose:+d}")
    if tab.get("tuning") and tab["tuning"] != "E A D G B E":
        bits.append(f"Tuning {tab['tuning']}")
    if bits:
        flow.append(Paragraph("   |   ".join(escape(b) for b in bits), meta))
    flow.append(Spacer(1, 4))

    for line in tabparser.render(tab.get("content", ""), tab.get("transpose", 0)):
        if line["kind"] == "blank":
            flow.append(Spacer(1, chord_st.fontSize * 0.6))
        elif line["kind"] == "header":
            flow.append(Spacer(1, 2))
            flow.append(Paragraph(escape(line["text"]), header))
        else:
            for chord, lyric in _wrap_pair(line["chord"], line["lyric"], max_chars):
                pair = []
                if chord:
                    pair.append(XPreformatted(
                        f'<font color="{CHORD_COLOR}">{escape(chord)}</font>', chord_st))
                if lyric or not chord:
                    pair.append(XPreformatted(escape(lyric), lyric_st))
                flow.append(KeepTogether(pair))
    return flow


def _styles_for(font_size):
    leading = font_size * 1.05
    chord_st = ParagraphStyle("chord", fontName=_MONO, fontSize=font_size,
                              leading=leading, spaceBefore=0, spaceAfter=0)
    lyric_st = ParagraphStyle("lyric", fontName=_MONO, fontSize=font_size,
                              leading=leading, spaceBefore=0, spaceAfter=0)
    title_st = ParagraphStyle("title", fontName=_MONO_BOLD,
                              fontSize=font_size + 5, leading=(font_size + 6))
    sub_st = ParagraphStyle("sub", fontName=_MONO,
                            fontSize=font_size + 1, leading=(font_size + 3),
                            textColor="#555555")
    meta_st = ParagraphStyle("meta", fontName=_MONO_BOLD,
                             fontSize=font_size, leading=(font_size + 2),
                             textColor=CHORD_COLOR)
    header_st = ParagraphStyle("section", fontName=_MONO_BOLD,
                               fontSize=font_size + 1, leading=(font_size + 3),
                               textColor="#333333")
    return (title_st, sub_st, meta_st, header_st, chord_st, lyric_st)


def _make_frames(page_size, columns):
    page_width, page_height = page_size
    frame_h = page_height - 2 * _MARGIN
    usable_w = page_width - 2 * _MARGIN - (columns - 1) * _COL_GAP
    col_w = usable_w / columns
    frames = []
    for i in range(columns):
        x = _MARGIN + i * (col_w + _COL_GAP)
        frames.append(Frame(x, _MARGIN, col_w, frame_h, id=f"f{i}",
                            leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0))
    return frames


def _count_pages(tab, page_size, font_size, columns):
    """Render one tab in isolation and report how many pages it takes."""
    _register_fonts()
    page_width, _ = page_size
    max_chars = _column_chars(page_width, font_size, columns)
    doc = BaseDocTemplate(io.BytesIO(), pagesize=page_size,
                          leftMargin=_MARGIN, rightMargin=_MARGIN,
                          topMargin=_MARGIN, bottomMargin=_MARGIN)
    doc.addPageTemplates([PageTemplate(id="m", frames=_make_frames(page_size, columns))])
    doc.build(_tab_flowables(tab, _styles_for(font_size), max_chars))
    return doc.page


def _autofit_for_tab(tab, page_size, min_font=_AUTOFIT_MIN, max_font=_AUTOFIT_MAX,
                     max_cols=_AUTOFIT_MAX_COLS):
    """Pick (font_size, columns) so a single tab fills its page(s) nicely.

    Across 1..max_cols columns and fonts in [min_font, max_font], prefer the
    layout with the fewest pages, then the largest font, then the fewest columns.
    So a short song grows the font to max_font, switching to extra columns when
    that lets the font get larger (a 2-column page often fits a bigger font than
    one tall column); a long song is compressed with more columns / a smaller
    font to use the fewest pages.
    """
    cache = {}

    def pages(font_size, columns):
        key = (font_size, columns)
        if key not in cache:
            cache[key] = _count_pages(tab, page_size, font_size, columns)
        return cache[key]

    # For each column count the fewest pages is reached at the smallest font, so
    # grow the font only while the page count holds.
    best = None  # ((pages, -font, columns), (font, columns))
    for columns in range(1, max_cols + 1):
        fewest = pages(min_font, columns)
        font_size = min_font
        while font_size < max_font and pages(font_size + 1, columns) <= fewest:
            font_size += 1
        key = (fewest, -font_size, columns)
        if best is None or key < best[0]:
            best = (key, (font_size, columns))
    return best[1]


def export(tabs, path, orientation="portrait", font_size=9, columns=1, autofit=False,
           autofit_min=_AUTOFIT_MIN, autofit_max=_AUTOFIT_MAX,
           autofit_max_cols=_AUTOFIT_MAX_COLS):
    """Render `tabs` (a list of tab dicts) into a PDF at `path`.

    Each tab dict needs song_name, artist_name, content and optionally
    capo / transpose / tuning. Each tab starts on a new page. With `autofit`,
    the font size (within [autofit_min, autofit_max]) and column count (up to
    autofit_max_cols) are chosen per song to fill its page(s), ignoring the
    `font_size` / `columns` arguments.
    """
    _register_fonts()
    page_size = landscape(A4) if orientation == "landscape" else A4
    page_width, _ = page_size
    columns = max(1, int(columns))
    autofit_min = max(4, int(autofit_min))
    autofit_max = max(autofit_min, int(autofit_max))
    autofit_max_cols = max(1, int(autofit_max_cols))

    settings = [_autofit_for_tab(tab, page_size, autofit_min, autofit_max, autofit_max_cols)
                if autofit else (font_size, columns)
                for tab in tabs]

    # One page template per distinct column count, with the first tab's layout
    # first so it governs page 1; tabs switch templates via NextPageTemplate.
    distinct = []
    for _, cols in settings:
        if cols not in distinct:
            distinct.append(cols)
    if not distinct:
        distinct = [1]

    doc = BaseDocTemplate(path, pagesize=page_size,
                          leftMargin=_MARGIN, rightMargin=_MARGIN,
                          topMargin=_MARGIN, bottomMargin=_MARGIN)
    doc.addPageTemplates([PageTemplate(id=f"col{c}", frames=_make_frames(page_size, c))
                          for c in distinct])

    story = []
    for i, (tab, (fs, cols)) in enumerate(zip(tabs, settings)):
        if i > 0:
            story.append(NextPageTemplate(f"col{cols}"))
            story.append(PageBreak())
        max_chars = _column_chars(page_width, fs, cols)
        story.extend(_tab_flowables(tab, _styles_for(fs), max_chars))
    doc.build(story)


# region chord cheat sheet

class _ChordDiagram(Flowable):
    """A single chord fingering chart: the chord name above a fretboard grid.

    `variation` is a fingering dict from api.fetch_chord_variations (or None when
    no chart was found, in which case a placeholder is drawn). Strings are indexed
    0..n-1 with index 0 the highest string; in the chart they read left-to-right
    from the lowest string, matching a player's view of the fretboard.
    """

    def __init__(self, name, variation, width, height):
        super().__init__()
        self.name = name
        self.var = variation
        self.width = width
        self.height = height

    def wrap(self, *_args):
        return self.width, self.height

    def _string_x(self, index, n, grid_left, sp):
        return grid_left + ((n - 1) - index) * sp  # index 0 (highest) on the right

    def draw(self):
        c = self.canv
        w, h = self.width, self.height
        name_h = min(12, h * 0.15)
        c.setFont(_MONO_BOLD, name_h)
        c.setFillColor(HexColor(CHORD_COLOR))
        c.drawCentredString(w / 2, h - name_h, self.name)

        frets = (self.var or {}).get("frets") or []
        if not frets:
            c.setFont(_MONO, name_h * 0.75)
            c.setFillColor(HexColor("#999999"))
            c.drawCentredString(w / 2, h * 0.45, "(no chart)")
            return

        n = len(frets)
        fingers = (self.var.get("fingers") or [0] * n)
        capos = self.var.get("capos") or []

        # Choose the fret window: from the nut when the chord sits low, otherwise
        # a window starting at the lowest fretted note (labelled with its number).
        positives = [f for f in frets if f > 0]
        num_frets = 4
        if positives:
            max_f, min_f = max(positives), min(positives)
            base = 1 if max_f <= num_frets else min_f
            num_frets = max(4, max_f - base + 1)
        else:
            base = 1

        marker_h = name_h * 0.9
        pad = w * 0.14
        grid_left, grid_right = pad, w - pad
        grid_w = grid_right - grid_left
        grid_top = h - name_h - marker_h - 2
        grid_bottom = h * 0.05
        grid_h = grid_top - grid_bottom
        sp = grid_w / (n - 1)
        fh = grid_h / num_frets
        dot_r = min(sp, fh) * 0.30

        c.setStrokeColor(black)
        c.setLineWidth(0.6)
        for col in range(n):
            x = grid_left + col * sp
            c.line(x, grid_top, x, grid_bottom)
        for r in range(num_frets + 1):
            y = grid_top - r * fh
            c.line(grid_left, y, grid_right, y)

        if base == 1:
            c.setLineWidth(2.2)
            c.line(grid_left, grid_top, grid_right, grid_top)
            c.setLineWidth(0.6)
        else:
            c.setFont(_MONO, fh * 0.5)
            c.setFillColor(black)
            c.drawRightString(grid_left - 2, grid_top - fh * 0.7, f"{base}fr")

        # Open/muted markers above the nut.
        c.setFont(_MONO, marker_h * 0.8)
        c.setFillColor(black)
        my = grid_top + marker_h * 0.35
        for i, f in enumerate(frets):
            x = self._string_x(i, n, grid_left, sp)
            if f < 0:
                c.drawCentredString(x, my, "×")   # muted
            elif f == 0:
                c.drawCentredString(x, my, "○")   # open

        # Fingered dots (notes covered by a barre carry no finger and are drawn
        # as part of the barre below instead).
        for i, f in enumerate(frets):
            if f <= 0 or (i < len(fingers) and fingers[i] <= 0):
                continue
            x = self._string_x(i, n, grid_left, sp)
            y = grid_top - (f - base + 0.5) * fh
            c.setFillColor(black)
            c.circle(x, y, dot_r, fill=1, stroke=0)
            c.setFillColor(white)
            c.setFont(_MONO_BOLD, dot_r * 1.4)
            c.drawCentredString(x, y - dot_r * 0.5, str(fingers[i]))

        # Barres.
        c.setLineCap(1)  # round caps
        for cap in capos:
            row = cap["fret"] - base
            if row < 0 or row >= num_frets:
                continue
            y = grid_top - (row + 0.5) * fh
            xa = self._string_x(cap["last"], n, grid_left, sp)
            xb = self._string_x(cap["start"], n, grid_left, sp)
            c.setStrokeColor(black)
            c.setLineWidth(dot_r * 2)
            c.line(xa, y, xb, y)
            if cap.get("finger"):
                c.setFillColor(white)
                c.setFont(_MONO_BOLD, dot_r * 1.4)
                c.drawCentredString((xa + xb) / 2, y - dot_r * 0.5, str(cap["finger"]))
        c.setLineCap(0)


def export_chord_sheet(entries, path, orientation="portrait", columns=5, title=None):
    """Render a one-page-or-more chord cheat sheet to a PDF at `path`.

    `entries` is a list of {"name": str, "variation": dict|None} (one per distinct
    chord); each is drawn as a fingering chart in a `columns`-wide grid.
    """
    _register_fonts()
    page_size = landscape(A4) if orientation == "landscape" else A4
    page_width, _ = page_size
    columns = max(1, int(columns))

    cell_w = (page_width - 2 * _MARGIN) / columns
    diag_w = cell_w - 4
    diag_h = diag_w * 1.3

    cells = [_ChordDiagram(e["name"], e.get("variation"), diag_w, diag_h)
             for e in entries]
    cells += [""] * ((-len(cells)) % columns)  # pad the final row
    rows = [cells[i:i + columns] for i in range(0, len(cells), columns)]

    doc = SimpleDocTemplate(path, pagesize=page_size, leftMargin=_MARGIN,
                            rightMargin=_MARGIN, topMargin=_MARGIN, bottomMargin=_MARGIN)
    story = []
    if title:
        story.append(Paragraph(escape(title), ParagraphStyle(
            "ct", fontName=_MONO_BOLD, fontSize=15, leading=19, spaceAfter=10)))
    table = Table(rows, colWidths=[cell_w] * columns, rowHeights=[diag_h + 6] * len(rows))
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    doc.build(story)

# endregion
