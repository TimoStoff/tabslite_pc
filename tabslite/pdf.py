"""Export one or more tabs to a PDF using ReportLab.

Supports portrait/landscape, an adjustable monospace font size, and an
n-columns-per-page layout. Long lines are wrapped to the column width while
keeping each chord line glued above its lyric line.
"""

from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageBreak,
                                PageTemplate, Paragraph, Spacer, XPreformatted)
from reportlab.lib.styles import ParagraphStyle

from . import tabparser

CHORD_COLOR = "#1565C0"
_MARGIN = 15 * mm
_COL_GAP = 8 * mm
_MONO = "Courier"
_CHAR_W = 0.6  # Courier advance width as a fraction of the font size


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


def export(tabs, path, orientation="portrait", font_size=9, columns=1):
    """Render `tabs` (a list of tab dicts) into a PDF at `path`.

    Each tab dict needs song_name, artist_name, content and optionally
    capo / transpose / tuning. Each tab starts on a new page.
    """
    page_size = landscape(A4) if orientation == "landscape" else A4
    page_width, page_height = page_size
    columns = max(1, int(columns))
    max_chars = _column_chars(page_width, font_size, columns)

    leading = font_size * 1.05
    chord_st = ParagraphStyle("chord", fontName=_MONO, fontSize=font_size,
                              leading=leading, spaceBefore=0, spaceAfter=0)
    lyric_st = ParagraphStyle("lyric", fontName=_MONO, fontSize=font_size,
                              leading=leading, spaceBefore=0, spaceAfter=0)
    title_st = ParagraphStyle("title", fontName="Helvetica-Bold",
                              fontSize=font_size + 5, leading=(font_size + 6))
    sub_st = ParagraphStyle("sub", fontName="Helvetica",
                            fontSize=font_size + 1, leading=(font_size + 3),
                            textColor="#555555")
    meta_st = ParagraphStyle("meta", fontName="Helvetica-Bold",
                             fontSize=font_size, leading=(font_size + 2),
                             textColor=CHORD_COLOR)
    header_st = ParagraphStyle("section", fontName="Helvetica-Bold",
                               fontSize=font_size + 1, leading=(font_size + 3),
                               textColor="#333333")
    styles = (title_st, sub_st, meta_st, header_st, chord_st, lyric_st)

    frame_h = page_height - 2 * _MARGIN
    usable_w = page_width - 2 * _MARGIN - (columns - 1) * _COL_GAP
    col_w = usable_w / columns
    frames = []
    for i in range(columns):
        x = _MARGIN + i * (col_w + _COL_GAP)
        frames.append(Frame(x, _MARGIN, col_w, frame_h, id=f"col{i}",
                            leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0))

    doc = BaseDocTemplate(path, pagesize=page_size,
                          leftMargin=_MARGIN, rightMargin=_MARGIN,
                          topMargin=_MARGIN, bottomMargin=_MARGIN)
    doc.addPageTemplates([PageTemplate(id="cols", frames=frames)])

    story = []
    for i, tab in enumerate(tabs):
        if i > 0:
            story.append(PageBreak())
        story.extend(_tab_flowables(tab, styles, max_chars))
    doc.build(story)
