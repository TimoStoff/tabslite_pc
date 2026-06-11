"""Turn raw tab content into rendered lines (chords positioned above lyrics).

Raw content uses the Ultimate Guitar markup the Android app stores:
  * [tab]...[/tab]  wraps monospace-aligned blocks (we just strip the tags)
  * {ch:NAME}       marks a chord positioned before the following character
  * [ch]NAME[/ch]   is an older equivalent of the above
Section labels such as [Intro] or [Verse 1] appear as bare bracketed lines.
"""

import re

from .chords import transpose_chord

_CH = re.compile(r"\{ch:(.*?)\}")
_OLD_CH = re.compile(r"\[ch\](.*?)\[/ch\]")
_TAB_TAGS = re.compile(r"\[/?tab\]")
_HEADER = re.compile(r"^\[[^\[\]{}]+\]$")


def normalize(content):
    """Convert any legacy [ch] markup to the {ch:} form and drop [tab] tags."""
    content = _OLD_CH.sub(r"{ch:\1}", content)
    content = _TAB_TAGS.sub("", content)
    return content.replace("\r\n", "\n").replace("\r", "\n")


def apply_transpose(content, half_steps, use_flats=False):
    if not half_steps:
        return content
    return _CH.sub(lambda m: "{ch:" + transpose_chord(m.group(1), half_steps, use_flats) + "}", content)


def chords_used(content):
    """Set of distinct chord names appearing in the (normalized) content."""
    return set(_CH.findall(content))


def split_line(line):
    """Split one line into (chord_line, lyric_line).

    Chord names are placed in chord_line at the column of the character they
    precede in lyric_line, so the two strings line up in a monospace font.
    Returns (chord_line, lyric_line); either may be empty.
    """
    lyric_parts = []
    chords = []  # (column, name)
    col = 0
    pos = 0
    for m in _CH.finditer(line):
        seg = line[pos:m.start()]
        lyric_parts.append(seg)
        col += len(seg)
        chords.append((col, m.group(1)))
        pos = m.end()
    lyric_parts.append(line[pos:])
    lyric = "".join(lyric_parts)

    chord_line = ""
    for column, name in chords:
        if len(chord_line) < column:
            chord_line += " " * (column - len(chord_line))
        elif chord_line:
            chord_line += " "  # keep at least one gap between adjacent chords
        chord_line += name
    return chord_line.rstrip(), lyric.rstrip()


def to_internal(text):
    """Convert user-entered content into the stored {ch:} markup.

    Inline chords are written in [brackets] (e.g. [Am], [G/B]); a line that is
    nothing but a bracketed label (e.g. [Chorus]) is kept as a section header.
    """
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _HEADER.match(line.strip()):
            out.append(line)
        else:
            out.append(re.sub(r"\[([^\[\]]+)\]", r"{ch:\1}", line))
    return "\n".join(out)


def to_editable(content):
    """Inverse of to_internal: render stored markup back into [bracket] form."""
    return _CH.sub(r"[\1]", normalize(content))


def render(content, transpose=0, use_flats=False):
    """Return a list of rendered line dicts for display/printing.

    Each item is one of:
      {"kind": "header", "text": str}
      {"kind": "line", "chord": str, "lyric": str}
      {"kind": "blank"}
    """
    content = apply_transpose(normalize(content), transpose, use_flats)
    out = []
    for raw in content.split("\n"):
        stripped = raw.strip()
        if not stripped:
            out.append({"kind": "blank"})
        elif "{ch:" not in raw and _HEADER.match(stripped):
            out.append({"kind": "header", "text": stripped[1:-1]})
        else:
            chord, lyric = split_line(raw)
            out.append({"kind": "line", "chord": chord, "lyric": lyric})
    return out
