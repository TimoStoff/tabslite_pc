"""Chord transposition, ported from the Android app's Chord.kt."""

_UP = {
    "A#": "B", "Ab": "A", "A": "A#", "Bb": "B", "B": "C", "C#": "D", "C": "C#",
    "D#": "E", "Db": "D", "D": "D#", "Eb": "E", "E": "F", "F#": "G", "F": "F#",
    "G#": "A", "Gb": "G", "G": "G#",
}
_DOWN = {
    "A#": "A", "Ab": "G", "A": "G#", "Bb": "A", "B": "A#", "C#": "C", "C": "B",
    "D#": "D", "Db": "C", "D": "C#", "Eb": "D", "E": "D#", "F#": "F", "F": "E",
    "G#": "G", "Gb": "F", "G": "F#",
}
_TO_FLAT = {"A#": "Bb", "C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab"}
_TO_SHARP = {v: k for k, v in _TO_FLAT.items()}


def _shift_one(root_part, table):
    """root_part is a single chord like 'A#m7'; transpose its root by the table."""
    for prefix in (root_part[:2], root_part[:1]):
        if prefix in table:
            return table[prefix] + root_part[len(prefix):]
    return root_part  # not a recognised chord, leave as-is


def _apply_flats(part, use_flats):
    for two in (part[:2],):
        if use_flats and two in _TO_FLAT:
            return _TO_FLAT[two] + part[2:]
        if not use_flats and two in _TO_SHARP:
            return _TO_SHARP[two] + part[2:]
    return part


def transpose_chord(chord, half_steps, use_flats=False):
    """Transpose a chord name (e.g. 'G/B') by half_steps, picking flats or sharps."""
    table = _UP if half_steps > 0 else _DOWN
    steps = abs(half_steps)
    out = []
    for part in chord.split("/"):
        if part:
            for _ in range(steps):
                part = _shift_one(part, table)
            part = _apply_flats(part, use_flats)
        out.append(part)
    return "/".join(out)
