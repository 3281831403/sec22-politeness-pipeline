"""Public checks for the sec22-politeness-pipeline pipeline.

The batch below is generated deterministically so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
score floor narrows a result, that the payload round-trips and that the summary
carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from politeq import cache, index, pipeline, query  # noqa: E402

GAPS = (100, 200, 800, 2000, 5000, 15000, 60000)
BURSTS = (1, 2, 5, 10, 20, 30)
WAITS = (0, 250, 1000, 5000, 20000, 60000)
AGES = (0, 3600, 86400, 604800, 2592000)
KINDS = ('probe', 'page', 'asset')
CODECS = KINDS
LAYOUTS = KINDS
TIERS = KINDS
LANGS = KINDS

FLOORS = (250, 400, 550, 700)
TIGHT_FLOORS = (0, 120, 250, 400, 550, 700, 820, 900, 960, 1000)
LIMITS = (2, 4, 6, 10)

GATES = index.GATES
GATE_BY_NAME = index.GATE_BY_NAME

_FETCH = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def make_lines(seed, n):
    """Deterministic batch of well formed manifest lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        name = rng.choice(KINDS)
        if rng.random() < 0.18:
            name = name.upper()
        lines.append(
            "f%04d|%s|%d|%d|%d|%d"
            % (
                position + 1,
                name,
                rng.choice(GAPS),
                rng.choice(BURSTS),
                rng.choice(WAITS),
                rng.choice(AGES),
            )
        )
    return lines


def bad_lines():
    """Twenty malformed manifest lines covering the rejection reasons."""
    return ['not-a-manifest-line', 'f0001|page|2000|5|3000', 'f0001|page|2000|5|3000|3600|extra', 'zzfetch|page|2000|5|3000', '', 'F0001|page|2000|5|3000|3600', '0001|page|2000|5|3000|3600', 'f|page|2000|5|3000|3600', 'f0001|crawl|2000|5|3000|3600', 'f0001||2000|5|3000|3600', 'f0001|page|99|5|3000|3600', 'f0001|page|60001|5|3000|3600', 'f0001|page|x|5|3000|3600', 'f0001|page|2000|0|3000|3600', 'f0001|page|2000|31|3000|3600', 'f0001|page|2000|5|60001|3600', 'f0001|page|2000|5|-1|3600', 'f0001|page|2000|5|3000|2592001', 'f0001|page|2000|5|3000|x', 'f0001|page|2000|5|3000|36O0']


def malformed_six():
    """One malformed line per rejection reason."""
    return ['not-a-manifest-line', 'ZZ0001|page|2000|5|3000|3600', 'f0002|crawl|2000|5|3000|3600', 'f0003|page|99|5|3000|3600', 'f0004|page|2000|0|3000|3600', 'f0005|page|2000|5|60001|3600']


def boundary_lines():
    """Accepted lines sitting exactly on the range boundaries."""
    return ['e001|probe|100|1|0|0', 'e002|asset|60000|30|60000|2592000']


def edge_lines():
    """Duplicate keys and out of range values around the edges."""
    return ['dupfetch|page|2000|5|3000|3600', 'dupfetch|page|2000|5|3000|3600', 'dupfetch|probe|5000|2|60000|86400', 'edgefetch|asset|60000|30|60000|2592000', 'edgefetch01|asset|99|5|3000|3600', 'edgefetch02|asset|60001|5|3000|3600', 'edgefetch03|asset|2000|0|3000|3600', 'edgefetch04|asset|2000|31|3000|3600']


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` lines that carries ``bad`` malformed lines."""
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    clips = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        fetch, name, gap_text, burst_text, wait_text, age_text = parts
        if not _FETCH.match(fetch):
            continue
        name = name.lower()
        if name not in (("probe", "page", "asset")):
            continue
        if not _DIGITS.match(gap_text) or not _DIGITS.match(burst_text):
            continue
        if not _DIGITS.match(wait_text) or not _DIGITS.match(age_text):
            continue
        gap, burst = int(gap_text), int(burst_text)
        wait, age = int(wait_text), int(age_text)
        if not (100 <= gap <= 60000):
            continue
        if not (1 <= burst <= 30):
            continue
        if not (0 <= wait <= 60000):
            continue
        if not (0 <= age <= 2592000):
            continue
        clips.append(
            {
                "id": len(clips),
                "fetch": fetch,
                "class": name,
                "gap": gap,
                "burst": burst,
                "wait": wait,
                "age": age,
            }
        )
    return clips


def reference_score(clip, tgt):
    """Independent score model, shared with no implementation code."""
    score = (300 + 10 * (clip["gap"] - tgt["gap"]) // 1000
        + 4 * (tgt["burst"] - clip["burst"])
        + clip["wait"] // 1000 - clip["age"] // 36000)
    if score < 0:
        return 0
    if score > 1000:
        return 1000
    return int(score)


def reference_hits(clips, spec):
    """Independent answer for one request, used as ground truth."""
    tgt = GATE_BY_NAME[spec["gate"]]
    rows = []
    for clip in clips:
        if not (clip["gap"] >= tgt["gap"] and clip["burst"] <= tgt["burst"]):
            continue
        score = reference_score(clip, tgt)
        if score < spec["min_score"]:
            continue
        rows.append((score, clip))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["fetch"]))
    return [
        {
            "id": clip["fetch"],
            "gate": tgt["name"],
            "quality": score,
            "wait": clip["wait"],
        }
        for score, clip in rows[: spec["limit"]]
    ]


def make_requests(seed, n, limit=None):
    """Deterministic requests: target, score floor and limit."""
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    requests = []
    seen = set()
    attempts = 0
    while len(requests) < n:
        attempts += 1
        if attempts > 20000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            "gate": rng.choice([tgt["name"] for tgt in GATES]),
            "min_score": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec["gate"], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        requests.append(spec)
    return requests


def expected_placements(clips):
    """How many item/target placements a correct build files."""
    total = 0
    for clip in clips:
        for tgt in GATES:
            if (clip["gap"] >= tgt["gap"] and clip["burst"] <= tgt["burst"]):
                total += 1
    return total


def top_kinds(clips, top=3):
    """Busiest kinds, count first and name as the tie breaker."""
    counts = {}
    for clip in clips:
        name = clip["class"]
        counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return [[name, count] for name, count in ranked]


def f1(got, want):
    """Identity level F1 between two answer lists."""
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["fetches"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_request_shape_and_order():
    lines = make_lines(12, 60)
    state = pipeline.build(lines)
    spec = {"gate": "g_bulk", "min_score": 0, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", "gate", "quality", "wait"}
        assert isinstance(hit["id"], str)
        assert hit["gate"] == "g_bulk"
        assert isinstance(hit["quality"], int) and not isinstance(hit["quality"], bool)
        assert isinstance(hit["wait"], int) and not isinstance(hit["wait"], bool)
    order = [(-hit["quality"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_score_floor_narrows_result():
    lines = make_lines(13, 80)
    clips = parse_reference(lines)
    state = pipeline.build(lines)
    for spec in (
        {"gate": "g_slow", "min_score": 400, "limit": 4},
        {"gate": "g_std", "min_score": 550, "limit": 3},
        {"gate": "g_fast", "min_score": 400, "limit": 6},
    ):
        got = ids(pipeline.plan(state, spec)["hits"])
        want = ids(reference_hits(clips, spec))
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    clips = parse_reference(lines)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for spec in (
        {"gate": "g_std", "min_score": 400, "limit": 4},
        {"gate": "g_fast", "min_score": 550, "limit": 2},
    ):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert ids(from_copy) == ids(reference_hits(clips, spec)), spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    state = pipeline.build(lines)
    assert pipeline.plan(state, {"gate": "g_slow", "min_score": 400, "limit": 3})["ok"] is True
    report = pipeline.summarize(state)
    expected = {
        "fetches",
        "rejected",
        "reject_reasons",
        "total",
        "gated",
        "requests",
        "emitted",
        "cache_hits",
        "cache_misses",
        "top_classes",
        "version",
    }
    assert set(report) == expected
    assert report["version"] == "1"
    assert report["requests"] == 1
    assert report["fetches"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_classes"]
    for entry in parsed["top_classes"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)
