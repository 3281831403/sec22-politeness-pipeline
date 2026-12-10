"""Intake for raw manifest lines.

Intake is strict: a line is kept only when it splits into the six documented
segments and every segment passes its own check (fetch spelling, kind, digit
shape and inclusive range).  Anything else is dropped and counted under
exactly one reason code, so the reason tallies always add up to the rejected
count.  The checks mirror the independent batch reader used by the counts.

Each line is charged one unit, kept or dropped; the failing check ends the
work on that line.
"""

from __future__ import annotations

import re

from . import Meter

CLASSES = ('probe', 'page', 'asset')

GAP_MIN, GAP_MAX = 100, 60000
BURST_MIN, BURST_MAX = 1, 30
WAIT_MIN, WAIT_MAX = 0, 60000
AGE_MIN, AGE_MAX = 0, 2592000

_FETCH = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def clean_class(kind):
    """Normalise a kind spelling for display and filing."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _number(text, low, high):
    """Return the value of a digit field, or ``None`` when it is unusable."""
    if not _DIGITS.match(text):
        return None
    value = int(text)
    if not (low <= value <= high):
        return None
    return value


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; record ids are assigned in acceptance
    order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        parts = line.strip().split("|")
        if len(parts) != 6:
            _bump(reasons, "bad_fields")
            continue
        fetch, name, gap_text, burst_text, wait_text, age_text = parts
        if not _FETCH.match(fetch):
            _bump(reasons, "bad_fetch")
            continue
        klass = clean_class(name)
        if klass not in CLASSES:
            _bump(reasons, "bad_class")
            continue
        gap = _number(gap_text, GAP_MIN, GAP_MAX)
        if gap is None:
            _bump(reasons, "bad_gap")
            continue
        burst = _number(burst_text, BURST_MIN, BURST_MAX)
        if burst is None:
            _bump(reasons, "bad_burst")
            continue
        wait = _number(wait_text, WAIT_MIN, WAIT_MAX)
        if wait is None:
            _bump(reasons, "bad_wait")
            continue
        age = _number(age_text, AGE_MIN, AGE_MAX)
        if age is None:
            _bump(reasons, "bad_age")
            continue
        records.append(
            {
                "id": len(records),
                "fetch": fetch,
                "class": klass,
                "gap": gap,
                "burst": burst,
                "wait": wait,
                "age": age,
            }
        )
    return records, reasons
