"""Request validation and result assembly.

Validation is strict: a request is answered only when it carries exactly the
three documented keys with sane values (a known gate, a score floor inside
0..1000, a limit inside 1..50).  Anything else is refused before it can
touch the index, the cache, the meter or the run counters.

Assembly reads the gate's posting list, which is already sorted best first,
and stops as soon as the score floor or the limit is reached.  One unit is
charged per emitted hit, and only when the answer was actually assembled —
a cache hit costs nothing.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("gate", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    gate = spec["gate"]
    if not isinstance(gate, str) or gate not in index_mod.GATE_BY_NAME:
        return False, "bad_target"
    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    if not (0 <= floor <= SCORE_MAX):
        return False, "bad_floor"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if not (1 <= limit <= LIMIT_MAX):
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["fetch"],
        "gate": name,
        "quality": int(score),
        "wait": record["wait"],
    }


def _assemble(index, spec):
    name = spec["gate"]
    limit = spec["limit"]
    floor = spec["min_score"]
    tgt = index_mod.GATE_BY_NAME[name]
    records = index["records"]
    out = []
    for rid in index["postings"][name]:
        record = records[rid]
        score = index_mod.score_of(record, tgt)
        if score < floor:
            break
        out.append(_hit(record, name, score))
        if len(out) >= limit:
            break
    return out


def run(index, cache, spec, meter=None):
    """Assemble the hits for one request."""
    meter = meter if meter is not None else Meter()
    hits = cache.get(spec)
    if hits is None:
        hits = _assemble(index, spec)
        cache.put(spec, hits)
        meter.charge(len(hits))
    return [dict(hit) for hit in hits]
