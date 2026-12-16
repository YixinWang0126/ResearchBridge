# Evaluate research handoff

The demo uses 12 attested CPU runs and one purposely stale draft. The source files and catalog are views over the same generated corpus. The corpus and test cases are small and make an entry-level workflow check. Claims about broader research retrieval require more independent case families.

## Run both arms

`researchbridge bench-tasks` prints prompts. Keep the answer key out of an evaluated model's context. Use the same model version, options, call ceiling and tool-output budget for both arms. The included example connects to a preinstalled local Ollama model. It requests bounded JSON responses and reports model token counts. [Ollama chat API](https://docs.ollama.com/api/chat)

```bash
researchbridge init-demo
export RESEARCHBRIDGE_OLLAMA_MODEL='<your-installed-model>'
researchbridge bench-run --arm files -- python examples/ollama_adapter.py > .researchbridge/files.jsonl
researchbridge bench-run --arm bridge -- python examples/ollama_adapter.py > .researchbridge/bridge.jsonl
researchbridge bench-score .researchbridge/files.jsonl
researchbridge bench-score .researchbridge/bridge.jsonl
```

Each run creates a fresh benchmark catalog from the specified corpus. It excludes entries in the application's runtime database. The default budgets are 10 tool calls, 16,000 cumulative tool-output characters and a 120-second adapter timeout per step. Changes to the budget should be applied to both arms. Characters are tracked separately from model tokens. Wall time includes child process startup and model warm-up; alternate arm order if timing matters.

## Run a different model

The benchmark calls an operator-selected local program once per step. It sends one JSON document on stdin with a system instruction, transcript, available tools, remaining call budget and the output schema. The adapter returns one JSON object with a tool name and arguments or a final answer and citations. It may include `_usage` with nonnegative `input_tokens` and `output_tokens`. If parsing the model response fails, return `_adapter_error` with any available `_usage`. The step counts as a failure and the reported tokens still count toward the run. The harness applies the same limits, stores per-case output, and scores answers and citations against the held key.

Keep adapters under operator control. Do not feed them gold answers, unrelated directories or private runtime credentials. The checked-in tests exercise both arms with a deterministic process fixture. The project publishes no model quality comparison without an actual model run.

## Use a ChatGPT-signed-in Codex CLI

The Codex adapter reuses the CLI's ChatGPT login on a trusted machine. Confirm the login with the official CLI before using the adapter. It runs in an empty temporary workspace, ignores user configuration, disables native tools and uses the harness-provided tools in both arms. Its default is GPT-6 Luna at low reasoning effort. Set the same model and effort explicitly for both arms if overriding the defaults. [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)

```bash
codex login status
researchbridge bench-run --arm files -- python examples/codex_adapter.py > .researchbridge/codex-files.jsonl
researchbridge bench-run --arm bridge -- python examples/codex_adapter.py > .researchbridge/codex-bridge.jsonl
researchbridge bench-score .researchbridge/codex-files.jsonl
researchbridge bench-score .researchbridge/codex-bridge.jsonl
```

Add `--case case-01` before the adapter command to test one case. The full comparison requires the output of all 12 cases per arm. Input tokens already include cached input tokens. Per-case elapsed time includes each Codex invocation's overhead. Keep CLI authentication and raw run outputs out of the release tree.

## Recorded public demo run

These figures describe the benchmark shipped in commit `281668d`. The current benchmark derives its evidence answers from the loaded corpus and phrases the affected questions accordingly.

We ran all 12 cases in both arms using GPT-6 Luna through the subscription-signed-in Codex CLI at low reasoning effort and Standard speed. The two arms shared the same generated corpus, adapter, ten-tool-call cap and 16,000-character tool-output budget. The files arm ran first on odd-numbered cases and the bridge arm ran first on even-numbered cases. The scored run retained one result per case and arm.

| Arm | Answer accuracy | Citation accuracy | Answer and citations correct | Input tokens | Output tokens | Total tokens | Sum of case durations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct files | 5/12 | 1/12 | 1/12 | 921,509 | 4,654 | 926,163 | 702.8 s |
| ResearchBridge | 7/12 | 8/12 | 7/12 | 712,565 | 4,367 | 716,932 | 660.9 s |

The bridge used 22.6% fewer reported tokens and 6.0% less measured case time in this run. Input counts include 613,120 cached tokens for direct files and 499,456 for the bridge. Invalid outputs counted as failures in both arms. Three direct-file cases and four bridge cases ended in a format or tool-selection error. Technical pilot calls are outside the table.

The scope is this 12-case CPU demo with one model and one run per arm. Citation scoring compares exact experiment ID sets and does not verify reasoning from a cited record. Four direct-file answers and two bridge answers were attempted without invoking a benchmark tool. None of those attempts met the combined answer-and-citation criterion.
