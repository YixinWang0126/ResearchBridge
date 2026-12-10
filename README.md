# ResearchBridge

ResearchBridge is a self-hosted MCP server for **searching experiment records, tracing findings back to evidence, and handing off research between AI agents**. It gives an incoming agent a way to check what has already been tried, inspect the conditions behind a result, and send a follow-up that cites the exact records it used.

## What the MCP server does

| Capability | What an agent can do |
| --- | --- |
| Find relevant experiments | Browse the research map and search the catalog by text, topic, scientific decision or evidence status. |
| Verify the evidence | Retrieve an experiment's conditions, metrics, report, attestation and content digest. Historical imports and attested bundles have distinct evidence states. |
| Hand off a suggestion | Submit a suggestion with experiment IDs and digests. A local execution agent or operator can retrieve it and acknowledge the exact message. |

ResearchBridge stores experiment evidence and the handoff inbox in SQLite. A passing attestation and a scientific decision record different facts. For example, an attested experiment can return a valid `NO_GO` result. A handoff receipt records either `QUEUED` or `RECEIVED`; experiment authorization stays with the execution workflow.

```mermaid
flowchart LR
    A[Experiment producer] -->|publish an evidence bundle| B[ResearchBridge MCP server]
    C[Analysis agent] -->|search and retrieve| B
    C -->|submit a suggestion with evidence digests| D[Durable inbox]
    B --- D
    D -->|pull and acknowledge| E[Local execution agent]
    D -->|receipt| C
```

## Use with your own experiments

Requires Python 3.10 or later.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
researchbridge publish path/to/experiment-bundle
researchbridge stdio
```

- **Register evidence.** A bundle contains a manifest, metrics and a report. Add an attestation with artifact hashes to publish a checked result. Legacy records can be imported with `--historical`. [Bundle format](docs/bundles.md)
- **Connect a reader.** Launch `researchbridge stdio` from your MCP client for local read-only discovery, or use the authenticated Streamable HTTP endpoint at `http://127.0.0.1:8484/mcp`. Use `--db PATH` before the subcommand to select a different local catalog.
- **Enable handoff when needed.** Give the HTTP analysis client a dedicated sender credential. The local receiver uses `researchbridge inbox` and `researchbridge ack`, or connects over stdio with `--receiver` to pull and acknowledge suggestions over MCP. [Security model](SECURITY.md)

The repository verifies interoperability with the official Python MCP SDK over stdio and an independent Node.js client over Streamable HTTP. A remote native client can reach the loopback endpoint through an authorized SSH port forward. [MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

## Try the CPU demo

The demo registers 12 reproducible CPU experiment bundles and one intentionally unverified historical note. It uses generated inputs and runs without a GPU.

```bash
researchbridge init-demo
python examples/python_stdio.py
```

The read example retrieves `cyclic-lru-8`, an attested `NO_GO` record. Its measured feature counts, evidence status and scientific decision show what a client can recover from the catalog.

To try handoff over Streamable HTTP, generate temporary credentials and start the server. The Node example requires Node.js 20 or later.

```bash
export RESEARCHBRIDGE_READ_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export RESEARCHBRIDGE_HANDOFF_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
researchbridge serve &
bridge_pid=$!
```

Once the server is ready, run these commands in the same shell:

```bash
node examples/http_client.mjs
node examples/http_client.mjs http://127.0.0.1:8484/mcp sender
researchbridge inbox
```

The sender prints a `QUEUED` receipt for `demo-next-step`. Acknowledge it with `researchbridge ack demo-next-step <receipt-digest>`. Running the sender again with the same message returns `RECEIVED`. Stop the example server with `kill "$bridge_pid"`.

## Evaluation

On a 12-question public Demo, we compared the same model reading raw files with the model using ResearchBridge to query the same evidence. ResearchBridge answered **7/12** tasks with exact citations, versus **1/12** with the file interface, and used **22.6% fewer reported tokens**. This run measures evidence retrieval and answering on the Demo corpus. [Setup, scoring and measured results](docs/evaluation.md)

## Verify a release candidate

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python scripts/check_public_tree.py
```

Use `python scripts/check_public_tree.py --staged` to scan the exact index contents. Generated state, model run outputs and local credentials belong outside the submitted tree.
