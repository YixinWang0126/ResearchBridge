# ResearchBridge

ResearchBridge lets an incoming agent recover the evidence behind an experiment and hand a grounded suggestion to the next operator. It is a small MCP server backed by SQLite, with a reproducible CPU example and a paired evaluation harness.

```mermaid
flowchart LR
    A[Local experiment] -->|register a bundle| B[Evidence catalog]
    B -->|query and verify| C[MCP client]
    C -->|suggestion with evidence digests| D[Durable inbox]
    D -->|local pull and exact-digest acknowledgment| E[Operator or execution agent]
    D -->|receipt| C
```

The demo follows a real CPU experiment with generated inputs. It compares FIFO and LRU caching on three traces, checks output equality and counts feature evaluations with a second implementation. A deliberately unverified historical record exposes a common research handoff error: applying a promising old note to a different measured condition.

## Run the demo

Requires Python 3.10 or later. The HTTP client example also needs Node.js 20 or later.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
researchbridge init-demo
python examples/python_stdio.py
```

The demo registers 12 attested run bundles and one historical note. The Python MCP client finds `cyclic-lru-8`, which has a passing attestation and a scientific decision of `NO_GO`. Its workload uses nine keys in order, and a capacity of eight produces no hits. The cost is feature evaluations and the output hash is checked against the uncached baseline.

In a local shell, generate temporary credentials and start the HTTP server:

```bash
export RESEARCHBRIDGE_READ_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export RESEARCHBRIDGE_HANDOFF_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
researchbridge serve &
bridge_pid=$!
```

Once the server has started, run the independent Node HTTP client from that shell:

```bash
node examples/http_client.mjs
node examples/http_client.mjs http://127.0.0.1:8484/mcp sender
researchbridge inbox
```

The sender example prints a `QUEUED` receipt for `demo-next-step`. As the local receiver, inspect its contents and run `researchbridge ack demo-next-step <receipt-digest>`. Calling the sender example again with the same request ID and contents returns `RECEIVED`. This records the receiver's acknowledgment of the exact message. Experiments still require their own approval and execution path. Stop the demo with `kill "$bridge_pid"`.

A local execution agent can also connect over stdio with the explicit `--receiver` flag. This lets it pull pending suggestions and acknowledge the exact digest over MCP.

For your own bundle, use `researchbridge publish PATH`. [Bundle format](docs/bundles.md)

## Connect a client

The stdio server command is `researchbridge --db PATH stdio`. It offers local read-only discovery. The HTTP endpoint is `http://127.0.0.1:8484/mcp` and accepts the read or sender bearer in the Authorization header. For access from another machine, an existing authorized SSH connection can forward the loopback port. Keep the file with client credentials outside source control. [Security model](SECURITY.md) · [MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

The repository checks interoperability with an official Python SDK stdio client and an independent Node Streamable HTTP client. A provider-specific client needs its own configuration and integration check.

## Evaluate a handoff

The benchmark has 12 cases covering numeric claims, scientific decisions, evidence status, scope, prior experiments and matched comparisons. Both arms use the same source corpus. The files arm can list and read raw bundle files. The bridge arm uses the same read handlers as the MCP tools. Exact answers and evidence IDs are scored separately, with a combined grounded-success score. [Evaluation instructions](docs/evaluation.md)

## Verify a release candidate

```bash
python -m pytest -q
python scripts/check_public_tree.py
```

Run `python scripts/check_public_tree.py --staged` after staging to inspect the exact index contents. Review the diff before publishing. Demo state, generated outputs and local credentials belong outside the submitted tree.
