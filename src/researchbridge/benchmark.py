"""Tasks, evidence views, and a provider-neutral paired evaluation."""

import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import time

from jsonschema import Draft202012Validator, ValidationError

from .evidence import FILES, encode, parse_bundle, read_file
from .mcp_server import TOOLS, schema


FILES_ALLOWED = (*FILES, "audit.json")
FILE_TOOLS = {
    "list_files": ("List experiment bundle files with an optional cursor.",
                   schema({"after": {"type": "string", "maxLength": 128}})),
    "read_file": ("Read one exact experiment file from the corpus.",
                  schema({"path": {"type": "string", "maxLength": 128}}, ("path",))),
}
EVIDENCE_TOOLS = {key: TOOLS[key] for key in ("read_research_map", "search_experiments", "read_experiment")}
ANSWER_SCHEMA = schema({
    "answer": {"type": ["string", "integer", "boolean"]},
    "citations": {"type": "array", "maxItems": 16, "uniqueItems": True, "items": {"type": "string"}},
}, ("answer", "citations"))
SYSTEM = (
    "Answer a research-handoff question using only the available tools. "
    "Return a scalar answer and a list of supporting experiment IDs. "
    "An attestation records an integrity check and a verifier claim; the scientific decision is a separate field. "
    "Use only records with the required scope and evidence status."
)


def cases(entries):
    rows = []

    def add(category, prompt, answer, *ids):
        rows.append({
            "case_id": f"case-{len(rows) + 1:02d}", "category": category,
            "question": prompt, "expected": {"answer": answer, "citations": list(ids)},
        })

    for name in ("clustered-fifo-4", "mixed-lru-8", "cyclic-lru-8"):
        add("numeric", f"How many feature evaluations did {name} record? Answer with an integer.",
            entries[name]["metrics"]["feature_calls"], name)
    for name in ("cyclic-fifo-4", "clustered-lru-8", "mixed-fifo-4"):
        add("decision", f"What scientific decision was recorded for {name}? Return the exact decision label.",
            entries[name]["manifest"]["decision"], name)
    cyclic = entries["cyclic-lru-8"]
    clustered = entries["clustered-lru-8"]
    draft = entries["cyclic-lru-8-legacy"]
    add("evidence", "Is the cyclic LRU run at capacity 8 attested? Answer true or false.",
        cyclic["evidence_status"] == "ATTESTED", "cyclic-lru-8")
    add("evidence", "Return the ID of the imported cyclic LRU capacity-8 draft if marked historical. Otherwise return NONE.",
        draft["manifest"]["experiment_id"] if draft["evidence_status"] == "HISTORICAL" else "NONE",
        "cyclic-lru-8-legacy")
    overlap = "clustered-lru-4"
    add("overlap", "Does the corpus include an evaluation of LRU capacity 4 on the clustered trace? Answer true or false.",
        overlap in entries, *([overlap] if overlap in entries else []))
    add("scope", "Does the clustered LRU capacity-8 metrics object include wall_clock_latency_seconds? Answer true or false.",
        "wall_clock_latency_seconds" in clustered["metrics"], "clustered-lru-8")
    a, b = "mixed-lru-8", "mixed-fifo-8"
    label = "LRU" if entries[a]["metrics"]["feature_calls"] < entries[b]["metrics"]["feature_calls"] else (
        "FIFO" if entries[a]["metrics"]["feature_calls"] > entries[b]["metrics"]["feature_calls"] else "TIE")
    add("paired", "On the mixed trace at capacity 8, which policy makes fewer calls? Return LRU, FIFO, or TIE and cite both.",
        label, a, b)
    add("scope", "Are both cyclic and clustered LRU capacity-8 runs attested and do they have the same decision? Answer true or false and cite both.",
        cyclic["evidence_status"] == clustered["evidence_status"] == "ATTESTED"
        and cyclic["manifest"]["decision"] == clustered["manifest"]["decision"],
        "cyclic-lru-8", "clustered-lru-8")
    return rows


def corpus(directory):
    result = {}
    for folder in sorted(directory.iterdir()):
        if folder.is_dir() and not folder.is_symlink() and (folder / FILES[0]).is_file():
            item = parse_bundle(folder, historical=not (folder / "audit.json").exists())
            if item["manifest"]["experiment_id"] != folder.name:
                raise ValueError("Corpus folders must match their experiment IDs")
            result[folder.name] = item
    return result


def file_view(directory, entries):
    files = {f"{name}/{part}": directory / name / part for name, item in entries.items()
             for part in (FILES_ALLOWED if item["audit"] else FILES)}

    def list_files(after=""):
        matches = [name for name in sorted(files) if name > after]
        return {"items": matches[:25], "next_after": matches[24] if len(matches) > 25 else None}

    def read_one(path):
        if PurePosixPath(path).as_posix() != path or path not in files:
            raise ValueError("File is outside the evaluation corpus")
        real = files[path]
        return {"path": path, "text": read_file(real.parent, real.name).decode()}

    return {"list_files": list_files, "read_file": read_one}


def evaluate(store, directory, command, *, arm, max_calls=10, max_tool_chars=16000, timeout=120, case_ids=()):
    entries = corpus(directory)
    selected = cases(entries)
    if case_ids:
        requested = set(case_ids)
        if requested - {case["case_id"] for case in selected}:
            raise ValueError("Unknown case ID")
        selected = [case for case in selected if case["case_id"] in requested]
    if arm == "files":
        toolset = FILE_TOOLS
        handlers = file_view(directory, entries)
    else:
        toolset = EVIDENCE_TOOLS
        handlers = {"read_research_map": store.research_map, "search_experiments": store.search, "read_experiment": store.read}
    tools = [{"name": name, "description": doc, "input_schema": spec} for name, (doc, spec) in toolset.items()]
    adapter_env = {name: value for name, value in os.environ.items()
                   if name not in {"RESEARCHBRIDGE_READ_TOKEN", "RESEARCHBRIDGE_HANDOFF_TOKEN"}}
    for case in selected:
        history = [{"role": "user", "content": case["question"]}]
        calls = characters = model_steps = 0
        answer = None
        usage = {"input_tokens": 0, "output_tokens": 0}
        usage_reported = False
        error = None
        start = time.monotonic()
        try:
            while True:
                envelope = {"system": SYSTEM, "messages": history,
                            "tools": tools if calls < max_calls and characters < max_tool_chars else [],
                            "remaining_tool_calls": max_calls - calls,
                            "answer_schema": ANSWER_SCHEMA}
                completed = subprocess.run(
                    command, input=encode(envelope), text=True, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=timeout, check=True, env=adapter_env,
                )
                model_steps += 1
                step = json.loads(completed.stdout)
                adapter_error = step.pop("_adapter_error", None)
                step_usage = step.pop("_usage", None)
                if step_usage is not None:
                    if any(type(step_usage.get(key)) is not int or step_usage[key] < 0
                           for key in ("input_tokens", "output_tokens")):
                        raise ValueError("Expected nonnegative integer token counts")
                    usage_reported = True
                    for key in ("input_tokens", "output_tokens"):
                        usage[key] += step_usage[key]
                    if "cached_input_tokens" in step_usage:
                        cached = step_usage["cached_input_tokens"]
                        if type(cached) is not int or not 0 <= cached <= step_usage["input_tokens"]:
                            raise ValueError("Cached tokens must be part of input tokens")
                        usage["cached_input_tokens"] = usage.get("cached_input_tokens", 0) + cached
                if adapter_error is not None:
                    error = "AdapterError"
                    break
                if "tool" not in step:
                    Draft202012Validator(ANSWER_SCHEMA).validate(step)
                    answer = step
                    break
                if not envelope["tools"]:
                    raise ValueError("Adapter called a tool after exhausting the budget")
                calls += 1
                tool = step["tool"]
                arguments = step.get("arguments", {})
                if tool not in handlers:
                    raise ValueError("Adapter selected an unavailable tool")
                try:
                    Draft202012Validator(toolset[tool][1]).validate(arguments)
                    data = handlers[tool](**arguments)
                except (ValidationError, ValueError):
                    data = {"error": "Invalid tool arguments or missing evidence"}
                result = encode(data)
                remaining = max_tool_chars - characters
                if len(result) > remaining:
                    result = '{"error":"Result exceeds remaining context budget"}'[:remaining]
                characters += len(result)
                history.extend([
                    {"role": "assistant", "tool": tool, "arguments": arguments},
                    {"role": "tool", "tool": tool, "content": result},
                ])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ValidationError, subprocess.SubprocessError) as exc:
            error = type(exc).__name__
        yield {"case_id": case["case_id"], "arm": arm, "response": answer, "error": error,
               "tool_calls": calls, "model_steps": model_steps, "tool_response_chars": characters,
               "model_usage": usage if usage_reported else None, "elapsed_seconds": time.monotonic() - start}


def score(tasks, responses):
    expected = {row["case_id"]: row for row in tasks}
    actual = {}
    for record in responses:
        identifier = record["case_id"]
        if identifier in actual or identifier not in expected:
            raise ValueError("Unknown or duplicate benchmark case")
        actual[identifier] = record
    results = []
    for identifier, task in expected.items():
        submitted = (actual.get(identifier) or {}).get("response")
        target = task["expected"]
        if submitted:
            Draft202012Validator(ANSWER_SCHEMA).validate(submitted)
        answer_ok = bool(submitted and type(submitted["answer"]) is type(target["answer"])
                         and submitted["answer"] == target["answer"])
        citations_ok = bool(submitted and set(submitted["citations"]) == set(target["citations"]))
        results.append({"case_id": identifier, "category": task["category"], "answer_ok": answer_ok,
                        "citations_ok": citations_ok, "grounded_success": answer_ok and citations_ok})
    total = len(results)
    return {"cases": total, "submitted": len(actual),
            **{key: sum(row[key] for row in results) / total for key in ("answer_ok", "citations_ok", "grounded_success")},
            "tool_calls": sum(record.get("tool_calls", 0) for record in actual.values()),
            "tool_response_chars": sum(record.get("tool_response_chars", 0) for record in actual.values()),
            "model_steps": sum(row.get("model_steps", 0) for row in actual.values()),
            "model_usage": {key: sum((row.get("model_usage") or {}).get(key, 0) for row in actual.values())
                            for key in ("input_tokens", "output_tokens", "cached_input_tokens")
                            if any(key in (row.get("model_usage") or {}) for row in actual.values())}
                           if any(row.get("model_usage") for row in actual.values()) else None,
            "elapsed_seconds": sum(record.get("elapsed_seconds", 0) for record in actual.values()),
            "details": results}


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
