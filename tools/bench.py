"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from politeq import Meter, cache, index, pipeline  # noqa: E402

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

CORPUS = 200
BAD = 20
REQUESTS = 36
CAPACITY = 8

SCALE_CORPUS = 2000
SCALE_BAD = 200

BUILD_OPS_MAX = 399
BYTES_MAX = 2582
PLAN_OPS_MAX = 404
TIGHT_OPS_MAX = 70
WARM_RATIO_MAX = 0.05
SCORE_MIN = 0.98
SCALE_BUILD_OPS_MAX = 3990
SCALE_BYTES_MAX = 24339
SCALE_PLAN_OPS_MAX = 416
SCALE_TIGHT_OPS_MAX = 71
ACCEPTED_EXPECT = CORPUS - BAD
SCALE_ACCEPTED_EXPECT = SCALE_CORPUS - SCALE_BAD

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


def rows():
    out = []
    lines = batch_with_rejects(49, CORPUS, BAD)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("intake ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("items filed", len(state["records"]), "==", ACCEPTED_EXPECT))
    out.append(("items accepted", report.get("fetches"), "==", ACCEPTED_EXPECT))
    out.append(("lines rejected", report.get("rejected"), "==", BAD))

    payload_lines = batch_with_rejects(48, CORPUS, BAD)
    payload_state = pipeline.build(payload_lines, capacity=CAPACITY)
    out.append(("serialized bytes", len(index.serialize(payload_state["index"])), "<=", BYTES_MAX))

    plan_lines = batch_with_rejects(44, CORPUS, BAD)
    plan_reference = parse_reference(plan_lines)
    plan_state = pipeline.build(plan_lines, capacity=CAPACITY)
    requests = make_requests(103, REQUESTS)
    scores = []
    for spec in requests:
        got = pipeline.plan(plan_state, spec)["hits"]
        scores.append(f1(got, reference_hits(plan_reference, spec)))
    out.append(("mean hit f1", round(sum(scores) / len(scores), 4), ">=", SCORE_MIN))
    out.append(("request ops (%d)" % REQUESTS, plan_state["meter"].ops, "<=", PLAN_OPS_MAX))

    under_filled = 0
    below_floor = 0
    seen_scores = []
    for spec in requests:
        got = pipeline.plan(plan_state, spec)["hits"]
        want_n = len(reference_hits(plan_reference, spec))
        if len(got) < want_n:
            under_filled += 1
        for hit in got:
            if hit["quality"] < spec["min_score"]:
                below_floor += 1
        seen_scores.extend(hit["quality"] for hit in got)
    out.append(("requests under-filled", under_filled, "==", 0))
    out.append(("results below floor", below_floor, "==", 0))
    out.append(("max reported score", max(seen_scores) if seen_scores else None, "<=", 1000))
    out.append(("min reported score", min(seen_scores) if seen_scores else None, ">=", 0))

    tight_lines = batch_with_rejects(45, CORPUS, BAD)
    tight_state = pipeline.build(tight_lines, capacity=CAPACITY)
    for spec in make_requests(111, REQUESTS, limit=1):
        pipeline.plan(tight_state, spec)
    out.append(("request ops (limit 1)", tight_state["meter"].ops, "<=", TIGHT_OPS_MAX))

    warm_lines = batch_with_rejects(46, CORPUS, BAD)
    warm_reference = parse_reference(warm_lines)
    warm_state = pipeline.build(warm_lines, capacity=CAPACITY)
    warm_specs = [
        {
            "gate": GATES[position % len(GATES)]["name"],
            "min_score": FLOORS[position % len(FLOORS)],
            "limit": 5,
        }
        for position in range(8)
    ]
    before = warm_state["meter"].ops
    first = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    first_cost = warm_state["meter"].ops - before
    before = warm_state["meter"].ops
    second = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    second_cost = warm_state["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ops ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(warm_reference, spec)) < 1.0
    )
    out.append(("warm requests wrong", warm_wrong, "==", 0))

    cold = pipeline.build(plan_lines, capacity=CAPACITY)
    mismatches = 0
    for spec in requests[:12]:
        want = reference_hits(plan_reference, spec)
        a = pipeline.plan(cold, spec)["hits"]
        b = pipeline.plan(cold, spec)["hits"]
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    capacity_wrong = 0
    for capacity in (0, 1, 3, 8):
        probe = pipeline.build(plan_lines, capacity=capacity)
        for spec in requests[:8]:
            if pipeline.plan(probe, spec)["hits"] != reference_hits(plan_reference, spec):
                capacity_wrong += 1
    out.append(("answers vs capacity", capacity_wrong, "==", 0))

    store = pipeline.build(plan_lines, capacity=4)
    for spec in make_requests(33, 20):
        pipeline.plan(store, spec)
    out.append(("store size at cap 4", store["cache"].stats()["size"], "<=", 4))

    zero_store = pipeline.build(plan_lines, capacity=0)
    for spec in make_requests(34, 8):
        pipeline.plan(zero_store, spec)
    out.append(("store size at cap 0", zero_store["cache"].stats()["size"], "<=", 0))

    def _roundtrip():
        payload = index.serialize(plan_state["index"])
        restored = index.deserialize(payload)
        return 1 if index.serialize(restored) == payload else 0

    try:
        _payload = _roundtrip()
    except Exception:
        _payload = 0
    out.append(("payload roundtrip", _payload, "==", 1))

    poisoned = pipeline.build(
        make_lines(24, CORPUS - BAD)[:90]
        + ["zzclip|h265|1920|1080|9000|60000"]
        + make_lines(24, CORPUS - BAD)[90:],
        capacity=CAPACITY,
    )
    poison_report = pipeline.summarize(poisoned)
    out.append(("items kept", poison_report.get("fetches"), "==", ACCEPTED_EXPECT))

    probe = pipeline.build(plan_lines, capacity=CAPACITY)
    before_text = pipeline.text(probe)
    before_bytes = index.serialize(probe["index"])
    leaked = 0
    for spec in (
        {"gate": GATES[0]["name"], "min_score": 0, "limit": 5, "extra": 1},
        {"gate": "r999", "min_score": 0, "limit": 5},
        {"gate": GATES[0]["name"], "min_score": -1, "limit": 5},
        {"gate": GATES[0]["name"], "min_score": 0, "limit": 0},
        {"gate": GATES[0]["name"], "min_score": 0, "limit": 99},
        {"gate": GATES[0]["name"], "min_score": True, "limit": 5},
        {"gate": GATES[0]["name"], "min_score": 0, "limit": "5"},
        {"gate": 7, "min_score": 0, "limit": 5},
        {"gate": GATES[0]["name"], "min_score": 0},
        "not a request",
    ):
        try:
            answer = pipeline.plan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if pipeline.text(probe) != before_text or index.serialize(probe["index"]) != before_bytes:
        leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))

    malformed_state = pipeline.build(bad_lines(), capacity=CAPACITY)
    malformed_report = pipeline.summarize(malformed_state)
    out.append(("malformed rejected", malformed_report.get("rejected"), "==", len(bad_lines())))

    one = pipeline.build(plan_lines, capacity=CAPACITY)
    two = pipeline.build(plan_lines, capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))

    scale_lines = batch_with_rejects(71, SCALE_CORPUS, SCALE_BAD)
    scale_meter = Meter()
    scale_state = pipeline.build(scale_lines, capacity=CAPACITY, meter=scale_meter)
    out.append(("intake ops (2000)", scale_meter.ops, "<=", SCALE_BUILD_OPS_MAX))
    out.append(
        (
            "items accepted (2000)",
            pipeline.summarize(scale_state).get("fetches"),
            "==",
            SCALE_ACCEPTED_EXPECT,
        )
    )
    out.append(
        ("serialized bytes (2000)", len(index.serialize(scale_state["index"])), "<=", SCALE_BYTES_MAX)
    )
    scale_reference = parse_reference(scale_lines)
    for spec in make_requests(72, REQUESTS):
        pipeline.plan(scale_state, spec)
    out.append(("request ops (2000, %d)" % REQUESTS, scale_state["meter"].ops, "<=", SCALE_PLAN_OPS_MAX))
    scale_scores = []
    for spec in make_requests(72, REQUESTS):
        got = pipeline.plan(scale_state, spec)["hits"]
        scale_scores.append(f1(got, reference_hits(scale_reference, spec)))
    out.append(("mean hit f1 (2000)", round(sum(scale_scores) / len(scale_scores), 4), ">=", SCORE_MIN))
    scale_tight = pipeline.build(scale_lines, capacity=CAPACITY)
    for spec in make_requests(73, REQUESTS, limit=1):
        pipeline.plan(scale_tight, spec)
    out.append(("request ops (2000, limit 1)", scale_tight["meter"].ops, "<=", SCALE_TIGHT_OPS_MAX))
    return out


def main():
    print("%-26s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    measured = rows()
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value is not None and value <= limit
        elif op == ">=":
            ok = value is not None and value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-26s %14s %5s %-10s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
