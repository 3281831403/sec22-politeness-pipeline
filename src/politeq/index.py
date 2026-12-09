"""Filing and scoring for fetches.

Every accepted item is filed under each target gate, so a request can
walk a short list instead of the whole table.  The score is a plain estimate of
how well the item survives the target.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the table is still
moving.

One unit is charged per item and target placement.
"""

from __future__ import annotations

import json
import time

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


def score_of(record, tgt):
    """Predicted score for one item at one target."""
    return round((300 + 10 * (record["gap"] - tgt["gap"]) / 100
        + 4 * (tgt["burst"] - record["burst"])
        + record["wait"] // 1000 - record["age"] // 36000), 3)


def feeds(record, tgt):
    """True when the item can be handled at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "gates": [dict(tgt) for tgt in GATES],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every item under every target; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tgt["name"]: [] for tgt in GATES}
    for record in records:
        for tgt in GATES:
            meter.charge(1)
            postings[tgt["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
