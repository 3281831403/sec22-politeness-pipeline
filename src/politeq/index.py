"""Filing and scoring for fetches.

A crawler keeps a small ladder of politeness gates, each with a minimum
request gap and a parallel allowance.  An item is filed under a target gate
only when the gate can hold it (the item's gap and burst fit the gate's
allowance), so a request walks a short, already-ordered list instead of the
whole table.  Each posting list is sorted best first — falling score, then
fetch name — so a request reads it straight off the top and can stop as soon
as the score floor or the limit is reached.

The score is the documented integer comfort estimate, clamped to the
0..1000 range.

Serialisation writes a canonical, compressed payload: records are sorted by
their content before encoding, so the same batch lands as the same bytes no
matter what order the lines arrived in.  Postings are rebuilt on load rather
than stored, and the payload carries no clock reading.

One unit is charged per accepted item filed.
"""

from __future__ import annotations

import json
import zlib

from . import Meter

GATES = (
    {"name": "g_slow", "gap": 5000, "burst": 2},
    {"name": "g_std", "gap": 2000, "burst": 5},
    {"name": "g_fast", "gap": 800, "burst": 10},
    {"name": "g_bulk", "gap": 200, "burst": 30},
)

GATE_BY_NAME = {tgt["name"]: tgt for tgt in GATES}


SCORE_MAX = 1000

_MAGIC = "POL1"

_RECORD_SORT_KEY = ("fetch", "class", "gap", "burst", "wait", "age")


def score_of(record, tgt):
    """Predicted integer score for one item at one target, clamped 0..1000."""
    score = (300 + 10 * (record["gap"] - tgt["gap"]) // 1000
        + 4 * (tgt["burst"] - record["burst"])
        + record["wait"] // 1000 - record["age"] // 36000)
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def feeds(record, tgt):
    """True when the item can be handled at all by this target."""
    return record["gap"] >= tgt["gap"] and record["burst"] <= tgt["burst"]


def _structure(records, postings):
    return {
        "records": list(records),
        "gates": [dict(tgt) for tgt in GATES],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every item under the gates that can hold it.

    One unit is charged per accepted item (not per placement).  Posting lists
    are ordered by best score first, with the fetch name as the tie breaker.
    """
    meter = meter if meter is not None else Meter()
    by_id = {}
    postings = {tgt["name"]: [] for tgt in GATES}
    for record in records:
        meter.charge(1)
        by_id[record["id"]] = record
        for tgt in GATES:
            if feeds(record, tgt):
                postings[tgt["name"]].append(record["id"])
    for tgt in GATES:
        name = tgt["name"]
        postings[name].sort(
            key=lambda rid: (-score_of(by_id[rid], tgt), by_id[rid]["fetch"])
        )
    return _structure(records, postings)


def _canonical_records(records):
    """Records in a content-defined order, independent of arrival order."""
    rows = sorted(records, key=lambda r: tuple(r[key] for key in _RECORD_SORT_KEY))
    return [
        [r["fetch"], r["class"], r["gap"], r["burst"], r["wait"], r["age"]]
        for r in rows
    ]


def serialize(index):
    """Write the index out as deterministic, compressed bytes."""
    payload = {
        "magic": _MAGIC,
        "records": _canonical_records(index["records"]),
    }
    raw = json.dumps(
        payload, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return zlib.compress(raw, 9)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    try:
        payload = json.loads(zlib.decompress(data).decode("utf-8"))
    except Exception:
        raise ValueError("unknown index payload")
    if not isinstance(payload, dict) or payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = []
    for position, row in enumerate(payload["records"]):
        fetch, klass, gap, burst, wait, age = row
        records.append(
            {
                "id": position,
                "fetch": fetch,
                "class": klass,
                "gap": gap,
                "burst": burst,
                "wait": wait,
                "age": age,
            }
        )
    return build(records)
