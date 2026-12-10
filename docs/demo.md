# Demo walkthrough

The public demo registers 12 reproducible CPU experiments and one intentionally unverified historical note. It compares FIFO and LRU caches on generated traces, so it runs without a GPU.

## Read experiment evidence

Run these commands from the repository root after installing ResearchBridge.

```bash
researchbridge init-demo
python examples/python_stdio.py
```

The read example retrieves `cyclic-lru-8`, an attested `NO_GO` record. The measured counts and recorded conditions show why the scientific decision and evidence status are separate.

## Send and acknowledge a handoff

Start the loopback HTTP server with temporary credentials. The Node.js client requires version 20 or later.

```bash
export RESEARCHBRIDGE_READ_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export RESEARCHBRIDGE_HANDOFF_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
researchbridge serve &
bridge_pid=$!
```

Once the server is ready, run these commands in the same shell.

```bash
node examples/http_client.mjs
node examples/http_client.mjs http://127.0.0.1:8484/mcp sender
researchbridge inbox
```

The sender prints a `QUEUED` receipt for `demo-next-step`. Acknowledge the exact message with `researchbridge ack demo-next-step <receipt-digest>`. Running the sender again reports `RECEIVED`. Stop the example server with `kill "$bridge_pid"`.

See the [bundle format](bundles.md) to register your own work and the [evaluation](evaluation.md) for the paired retrieval results.
