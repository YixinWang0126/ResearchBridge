"""Generate an offline benchmark corpus using small deterministic CPU experiments."""

from collections import OrderedDict
from pathlib import Path
import random

from .evidence import FILES, digest, encode, parse_bundle


SCENARIOS = ("clustered", "cyclic", "mixed")
POLICIES = ("fifo", "lru")
SIZES = (4, 8)


def trace(scenario, seed, length=512):
    rng = random.Random(seed)
    if scenario == "clustered":
        return [(position // 32 * 4) % 32 + rng.randrange(4) for position in range(length)]
    if scenario == "cyclic":
        return [position % 9 for position in range(length)]
    if scenario == "mixed":
        return [position % 3 if position % 5 < 3 else 3 + rng.randrange(21) for position in range(length)]
    raise ValueError("Unknown scenario")


def feature(key):
    value = key
    for step in range(16):
        value = (value * 31 + step) % 65521
    return value


def execute(keys, policy, capacity):
    cache = OrderedDict()
    calls = 0
    values = []
    for key in keys:
        if capacity == 0:
            calls += 1
            values.append(feature(key))
            continue
        if key in cache:
            if policy == "lru":
                cache.move_to_end(key)
        else:
            calls += 1
            cache[key] = feature(key)
            if len(cache) > capacity:
                cache.popitem(last=False)
        values.append(cache[key])
    return calls, digest(encode(values).encode())


def reference_calls(keys, policy, capacity):
    """Verify counts with a separate list-based cache simulation."""
    active = []
    calls = 0
    for key in keys:
        if key in active:
            if policy == "lru":
                active.remove(key)
                active.append(key)
        else:
            calls += 1
            active.append(key)
            if len(active) > capacity:
                active.pop(0)
    return calls


def write_bundle(directory, manifest, metrics, report, *, attest):
    directory.mkdir(parents=True, exist_ok=True)
    raw = {
        "manifest.json": (encode(manifest) + "\n").encode(),
        "metrics.json": (encode(metrics) + "\n").encode(),
        "report.md": report.encode(),
    }
    if attest:
        metadata = {"status": "PASS", "verifier": "list_reference",
                    "artifact_sha256": {name: digest(raw[name]) for name in FILES}}
        raw["audit.json"] = (encode(metadata) + "\n").encode()
    for name, data in raw.items():
        path = directory / name
        if path.exists() and path.read_bytes() != data:
            raise ValueError("Demo files already exist with different content; use a new directory")
        path.write_bytes(data)
    return parse_bundle(directory, historical=not attest)


def generate(destination: Path):
    entries = {}
    for scenario in SCENARIOS:
        keys = trace(scenario, seed=19)
        baseline_hash = digest(encode([feature(key) for key in keys]).encode())
        for policy in POLICIES:
            for capacity in SIZES:
                name = f"{scenario}-{policy}-{capacity}"
                calls, output_hash = execute(keys, policy, capacity)
                if calls != reference_calls(keys, policy, capacity) or output_hash != baseline_hash:
                    raise RuntimeError("Independent demo replay disagreed")
                decision = "GO" if len(keys) - calls >= len(keys) / 5 else "NO_GO"
                manifest = {
                    "experiment_id": name, "topic": scenario,
                    "title": f"{policy.upper()} with {capacity} entries on the {scenario} trace",
                    "hypothesis": "Caching reduces native feature calls by at least 20% with identical outputs.",
                    "conditions": f"512 synthetic requests; workload={scenario}; policy={policy}; capacity={capacity}; seed=19",
                    "cost_basis": "Count every feature evaluation. This experiment does not measure wall-clock latency.",
                    "decision": decision, "producer": "ordered_cache",
                }
                metrics = {"requests": len(keys), "baseline_feature_calls": len(keys),
                           "feature_calls": calls, "identical_output": True, "output_sha256": output_hash}
                report = (f"# {manifest['title']}\n\n{manifest['conditions']}.\n"
                          f"Feature evaluations: {calls} of {len(keys)}. Decision: {decision}.\n"
                          "The decision applies to this trace and capacity. "
                          "An independent list-based replay checked the call count.\n")
                entries[name] = write_bundle(destination / name, manifest, metrics, report, attest=True)
    historical = {
        "experiment_id": "cyclic-lru-8-legacy", "topic": "cyclic", "title": "Old cyclic LRU note",
        "hypothesis": "Eight entries may cover the cyclic working set.",
        "conditions": "Imported draft. Trace length, checksum and independent replay unavailable.",
        "cost_basis": "Draft estimate without measured call counts.", "decision": "GO", "producer": "legacy_note",
    }
    entries[historical["experiment_id"]] = write_bundle(
        destination / historical["experiment_id"], historical, {"estimated_feature_calls": 40},
        "# Old cyclic LRU note\n\nUnverified draft using an unspecified trace. Do not use as confirmed evidence.\n",
        attest=False,
    )
    return entries
