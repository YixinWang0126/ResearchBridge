import sys

import pytest

from researchbridge import benchmark
from researchbridge.demo import generate
from researchbridge.evidence import parse_bundle
from researchbridge.store import Store


@pytest.fixture
def demo(tmp_path):
    directory = tmp_path / "corpus"
    entries = generate(directory)
    store = Store(tmp_path / "data" / "state.sqlite")
    for item in entries.values():
        store.publish(item)
    return directory, entries, store


def test_evidence_scope_and_search(demo):
    directory, entries, store = demo
    assert len(entries) == 13
    assert sum(item["audit"] is not None for item in entries.values()) == 12
    item = store.read("cyclic-lru-8")
    assert item["manifest"]["decision"] == "NO_GO"
    assert item["evidence_status"] == "ATTESTED"
    assert item["metrics"]["feature_calls"] == 512
    assert store.read("cyclic-lru-8-legacy")["evidence_status"] == "HISTORICAL"
    page = store.search(topic="cyclic", limit=1)
    assert page["next_after"] == page["items"][0]["experiment_id"]
    next_page = store.search(topic="cyclic", limit=1, after=page["next_after"])
    assert page["items"] != next_page["items"]
    assert [r["experiment_id"] for r in store.search(query="CLUSTERED FIFO", decision="GO")["items"]] == [
        "clustered-fifo-4", "clustered-fifo-8",
    ]
    assert store.publish(entries["cyclic-lru-8"])["digest"] == item["digest"]
    report = directory / "cyclic-lru-8" / "report.md"
    report.write_text("Modified")
    with pytest.raises(ValueError, match="Audit hashes"):
        parse_bundle(report.parent)


def test_store_detects_conflicts_and_exact_receipts(demo):
    _, entries, store = demo
    altered = {**entries["clustered-lru-8"], "report": "a different report"}
    with pytest.raises(ValueError, match="Experiment ID"):
        store.publish(altered)
    item = store.read("clustered-lru-8")
    reference = [{"experiment_id": item["manifest"]["experiment_id"], "digest": item["digest"]}]
    with pytest.raises(ValueError, match="Evidence reference"):
        store.submit("bad", "check the result", [{**reference[0], "digest": "f" * 64}])
    receipt = store.submit("demo", "check the result", reference)
    assert receipt["status"] == "QUEUED"
    assert store.submit("demo", "check the result", reference) == receipt
    with pytest.raises(ValueError, match="different handoff"):
        store.submit("demo", "replace it", reference)
    assert store.inbox()[0]["evidence"] == reference
    with pytest.raises(ValueError, match="digest"):
        store.acknowledge("demo", "a" * 64)
    accepted = store.acknowledge("demo", receipt["digest"])
    assert accepted["status"] == "RECEIVED"
    assert store.receipt("demo") == store.acknowledge("demo", receipt["digest"])
    assert store.inbox() == []
    with store.connection() as db:
        assert [r["event"] for r in db.execute("SELECT event FROM handoff_audit ORDER BY sequence")] == ["QUEUED", "RECEIVED"]


def test_eval_both_arms_and_evidence_scoring(demo, tmp_path):
    directory, entries, store = demo
    adapter = tmp_path / "adapter.py"
    adapter.write_text("""
import json, sys
request = json.load(sys.stdin)
names = {tool["name"] for tool in request["tools"]}
if len(request["messages"]) == 1:
    if "read_experiment" in names:
        output = {"tool": "read_experiment", "arguments": {"experiment_id": "cyclic-lru-8"}}
    else:
        output = {"tool": "read_file", "arguments": {"path": "cyclic-lru-8/manifest.json"}}
else:
    record = json.loads(request["messages"][-1]["content"])
    manifest = record.get("manifest") or json.loads(record["text"])
    output = {"answer": manifest["decision"], "citations": [manifest["experiment_id"]]}
print(json.dumps(output))
""")
    tasks = benchmark.cases(entries)
    assert len(tasks) == 12
    for arm in ("files", "bridge"):
        output = list(benchmark.evaluate(store, directory, [sys.executable, str(adapter)], arm=arm))
        assert all(row["error"] is None and row["tool_calls"] == 1 for row in output)
        assert all(row["response"] == {"answer": "NO_GO", "citations": ["cyclic-lru-8"]} for row in output)
        stats = benchmark.score(tasks, output)
        assert stats["submitted"] == 12
        assert stats["tool_calls"] == 12
        assert stats["grounded_success"] < 1
    gold = [{"case_id": row["case_id"], "response": row["expected"]} for row in tasks]
    assert benchmark.score(tasks, gold)["grounded_success"] == 1
    assert benchmark.score(tasks, gold[1:])["grounded_success"] == 11 / 12
    with pytest.raises(ValueError, match="outside"):
        benchmark.file_view(directory, entries)["read_file"]("../private")
