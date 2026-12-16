import io
import json
from pathlib import Path
import runpy
import subprocess
import sys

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



@pytest.mark.parametrize("exit_code", [0, 1])
def test_codex_keeps_reported_usage_when_result_is_invalid(monkeypatch, exit_code):
    usage = {"input_tokens": 120, "cached_input_tokens": 100, "output_tokens": 17}

    def fake_exec(command, **kwargs):
        path = Path(command[command.index("--output-last-message") + 1])
        path.write_text(json.dumps({"kind": "final", "answer_json": "invalid JSON", "citations": []}),
                        encoding="utf-8")
        events = event_lines({"type": "turn.completed", "usage": usage})
        return subprocess.CompletedProcess(command, exit_code, events, "")

    monkeypatch.setattr(subprocess, "run", fake_exec)
    response = adapter["model_step"]({"system": "test"}, {}, "fixture-model", "low")
    assert "_adapter_error" in response and response["_usage"] == usage


def test_ollama_keeps_reported_usage_when_result_is_invalid(monkeypatch, capsys):
    main = runpy.run_path(Path(__file__).resolve().parents[1] / "examples" / "ollama_adapter.py")["main"]
    result = {"message": {"content": "invalid JSON"}, "prompt_eval_count": 80, "eval_count": 11}

    class LocalResponse:
        def open(self, request, timeout):
            return io.StringIO(json.dumps(result))

    monkeypatch.setenv("RESEARCHBRIDGE_OLLAMA_MODEL", "fixture-model")
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"system": "test"}'))
    monkeypatch.setitem(main.__globals__, "build_opener", lambda handler: LocalResponse())
    main()
    response = json.loads(capsys.readouterr().out)
    assert response == {"_adapter_error": "JSONDecodeError", "_usage": {"input_tokens": 80, "output_tokens": 11}}
