<h1 align="center">ResearchBridge</h1>

<p align="center"><strong>Share experiment evidence and coordinate research across agent environments.</strong></p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#when-to-use-it">Use cases</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="#measured-example">Measured example</a>
</p>

## Overview

ResearchBridge is a self-hosted **Model Context Protocol (MCP) server** for teams and agents working in separate environments. A coding agent might run experiments on a GPU server while an analysis agent works on a laptop. ResearchBridge gives the analysis agent a way to find what was tried, trace conclusions back to the measurements, and send the local team a suggestion tied to the relevant evidence.

| Capability | What agents can do |
| --- | --- |
| **Search experiment history** | Browse research topics and filter records by text, decision or evidence status. |
| **Trace findings to evidence** | Retrieve conditions, metrics, reports and attestations. Each record has a digest that binds its contents. |
| **Hand off a follow-up** | Submit a suggestion with experiment IDs and digests. A local agent or operator can review it and acknowledge the exact message. |

## When to use it

- **Review work on a remote server.** An external analysis agent can inspect failed and successful runs, compare their conditions, and suggest a follow-up while experiments continue in the original environment.
- **Bring another agent into a long-running project.** A new agent can recover decisions and supporting results from the catalog, then check whether its proposed work has already been tried.
- **Get a second opinion on engineering work.** A team can register benchmark results, evaluation reports or project validation runs as evidence bundles. An agent in another workspace can compare the results and send a concrete review back.

## How it works

![The experiment runner publishes results through the local CLI and reads and acknowledges suggestions through a local receiver. The analysis agent connects to ResearchBridge over MCP to search evidence, submit suggestions, and check receipts.](docs/assets/researchbridge-architecture.svg)

1. **Publish a bundle.** The operator registers a manifest, metrics and a report. An attestation, when available, records the verifier and binds the artifact hashes. Imported historical notes carry a separate evidence status.
2. **Read the records over MCP.** An analysis agent starts with the research map, searches for related work and reads the records it needs. An attestation describes how the evidence was checked. The scientific decision describes the outcome under the recorded conditions.
3. **Return a suggestion.** A client with sender access submits its recommendation and the digests of supporting records. The inbox keeps it `QUEUED` until a local receiver acknowledges its exact digest. `RECEIVED` records that acknowledgment. The local environment controls execution.

ResearchBridge stores the catalog and inbox in SQLite. It provides read-only stdio, authenticated Streamable HTTP with separate reader and sender credentials, and an explicit local stdio receiver mode. A remote native client can use an authorized SSH port forward to reach the loopback HTTP endpoint. [Security model](SECURITY.md) · [MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

## Getting started

Requires Python 3.10 or later.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
researchbridge publish path/to/experiment-bundle
```

Configure your local MCP client to launch `researchbridge stdio` from the project directory. Use `researchbridge --db PATH stdio` to select a specific catalog. For handoff, the local receiver can read and acknowledge messages with the CLI or connect over MCP using `stdio --receiver`.

See the [experiment bundle format](docs/bundles.md) to register your own records.

## Measured example

An analysis agent joining a project needs to tell verified results from old drafts. In the public cache demo, both `cyclic-lru-8` and `cyclic-lru-8-legacy` concern the same cache policy and capacity. The current run is attested and records a `NO_GO` decision. The old draft reports `GO` and is marked `HISTORICAL`. ResearchBridge exposes the evidence status and the scientific decision as separate fields, so the agent can find and cite the run that answers the question.

We tested retrieval on 12 questions about metrics, comparisons, evidence status and the scope of conclusions. Both arms used GPT-6 Luna, the same public CPU-generated corpus and the same tool budgets. The file arm could list and read the source files. The ResearchBridge arm used the MCP server's structured retrieval tools through the benchmark harness, which calls the catalog handlers in-process.

| Metric | Direct file access | ResearchBridge |
| --- | ---: | ---: |
| Correct answer | 5/12 | **7/12** |
| Exact set of cited experiment IDs | 1/12 | **8/12** |
| Correct answer and citations | 1/12 | **7/12** |
| Total reported tokens | 926,163 | **716,932** |
| Sum of case durations | 702.8 s | **660.9 s** |

In this run, the structured tools yielded six more fully correct answers and used **22.6% fewer reported tokens**. The comparison covers one model and one small corpus. It measures evidence retrieval, while the walkthrough exercises suggestion delivery and acknowledgment separately. [Evaluation details](docs/evaluation.md) · [Run the CPU demo](docs/demo.md)

## Development

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python scripts/check_public_tree.py
```

The tests cover both MCP transports, evidence integrity, authorization and handoff receipts. To check the files selected for publication, run `python scripts/check_public_tree.py --staged`. Keep local credentials, runtime databases and model run outputs outside the release tree.

## License

ResearchBridge is released under the [MIT License](LICENSE).
