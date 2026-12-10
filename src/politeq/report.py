"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: the eleven documented counters plus the busiest kinds.  It carries no
clock reading, so the same run always renders as the same text, and the text
is rendered with sorted keys so the layout does not depend on the order
anything arrived in.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["class"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted(
        per_kind.items(), key=lambda pair: (-pair[1], pair[0])
    )[:3]

    cache_stats = state["cache"].stats()
    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "fetches": accepted,
        "rejected": rejected,
        "reject_reasons": dict(sorted(stats.get("reject_reasons", {}).items())),
        "total": accepted + rejected,
        "gated": int(state["index"]["indexed"]),
        "requests": int(stats.get("requests", 0)),
        "emitted": int(stats.get("emitted", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_classes": [[name, count] for name, count in busiest],
        "version": "1",
    }


def render(report):
    """Render a summary as deterministic text."""
    return json.dumps(report, indent=1, sort_keys=True)
