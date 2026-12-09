"""Crawl politeness gate scheduling pipeline

A crawler keeps a small ladder of politeness gates, each with a minimum
request gap and a parallel allowance.  Every queued fetch is filed under
the gates that can hold it, and a request picks the fetches with the best
comfort score for one gate.

Stages talk to each other through plain dicts.  The shapes below are part of the
public contract and must stay stable:

    Record = {"id": int, "fetch": str, "class": str, "gap": int,
              "burst": int, "wait": int, "age": int}
    Hit    = {"id": str, "gate": str, "quality": int, "wait": int}
    Request = {"gate": str, "min_score": int, "limit": int}
    State  = see :mod:`politeq.pipeline`

Target gates are ``g_slow``, ``g_std``, ``g_fast`` and ``g_bulk``; the gate
table lives in :mod:`politeq.index`.

Work is accounted in abstract units.  Every stage charges a unit for each item
it touches (a manifest line, a filed item, a posting entry, an emitted hit).
When a caller supplies a meter the stage charges that one, otherwise it charges
a throw-away meter; that keeps the accounting free of module level state and
reproducible from run to run.
"""

__all__ = ["Meter", "__version__"]

__version__ = "1"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops
