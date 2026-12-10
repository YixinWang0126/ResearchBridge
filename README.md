<h1 align="center">ResearchBridge</h1>

<p align="center"><strong>Share experiment evidence and coordinate research across agent environments.</strong></p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#when-to-use-it">Use cases</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#getting-started">Getting started</a>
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

![ResearchBridge architecture. The local environment publishes experiment bundles to an evidence catalog. An external MCP client reads the evidence and submits suggestions to an inbox that a local receiver can acknowledge.](docs/assets/researchbridge-architecture.svg)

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

- [Experiment bundle format](docs/bundles.md)
- [CPU demo and client walkthrough](docs/demo.md)
- [Evaluation methodology and measured results](docs/evaluation.md)

The walkthrough uses public sample data to demonstrate the workflow. The evaluation compares the same model using raw file access and ResearchBridge on a 12-question sample of evidence-retrieval tasks.

## Development

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python scripts/check_public_tree.py
```

The tests cover both MCP transports, evidence integrity, authorization and handoff receipts. To check the files selected for publication, run `python scripts/check_public_tree.py --staged`. Keep local credentials, runtime databases and model run outputs outside the release tree.
