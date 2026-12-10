import json
from pathlib import Path
import runpy

import pytest


adapter = runpy.run_path(Path(__file__).resolve().parents[1] / "examples" / "codex_adapter.py")


def event_lines(*events):
    return "\n".join(json.dumps(event) for event in events)


def test_tokens_include_cached_input_as_a_subset():
    usage = {"input_tokens": 120, "cached_input_tokens": 100, "output_tokens": 17}
    output = event_lines(
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "agent_message"}},
        {"type": "turn.completed", "usage": usage},
    )
    assert adapter["turn_usage"](output) == usage


def test_native_tool_events_fail_the_isolation_check():
    output = event_lines({"type": "item.started", "item": {"type": "mcp_tool_call"}})
    with pytest.raises(ValueError, match="native Codex tool"):
        adapter["turn_usage"](output)


def test_environment_selects_cached_cli_login(monkeypatch):
    for key in adapter["AUTH_OVERRIDES"]:
        monkeypatch.setenv(key, "test-only")
    assert adapter["AUTH_OVERRIDES"].isdisjoint(adapter["subscription_environment"]())
