"""Export one or more tabs to a PDF using ReportLab.

Supports portrait/landscape, an adjustable monospace font size, and an
n-columns-per-page layout. Long lines are wrapped to the column width while
keeping each chord line glued above its lyric line.
"""

import io
import os
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether,
                                NextPageTemplate, PageBreak, PageTemplate,
                                Paragraph, Spacer, XPreformatted)
from reportlab.lib.styles import ParagraphStyle

from . import tabparser

CHORD_COLOR = "#1565C0"
_MARGIN = 15 * mm
_COL_GAP = 8 * mm
_CHAR_W = 0.6  # monospace advance width as a fraction of the font size

# A bundled Unicode monospace font, so accented lyrics (Romanian ă/ș/ț, etc.)
# render instead of falling back to Courier's missing-glyph box. Falls back to
# the built-in Type1 fonts if registration fails for any reason.
_FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")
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

    Short songs grow toward one wide column at the largest font (<= max_font);
    long songs are compressed by adding columns (up to max_cols) and/or shrinking
    the font (down to min_font) to use the fewest pages possible.
    """
    cache = {}

    def pages(font_size, columns):
        key = (font_size, columns)
        if key not in cache:
            cache[key] = _count_pages(tab, page_size, font_size, columns)
        return cache[key]

    # Fits on one page in a single column: grow the font to fill the page.
    if pages(min_font, 1) <= 1:
        font_size = min_font
        while font_size < max_font and pages(font_size + 1, 1) <= 1:
            font_size += 1
        return font_size, 1

    # Overflows: prefer the layout with the fewest pages, then the largest font,
    # then the fewest columns. For each column count the fewest pages is reached at
    # the smallest font, so grow the font only while the page count holds.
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
