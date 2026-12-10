// Streamable HTTP smoke client. Requires Node.js 20+ and no npm dependencies.
import assert from 'node:assert/strict';

const endpoint = new URL(process.argv[2] ?? 'http://127.0.0.1:8484/mcp');
const role = process.argv[3] ?? 'reader';
assert.ok(['127.0.0.1', 'localhost'].includes(endpoint.hostname));
assert.ok(['reader', 'sender'].includes(role));
const bearer = process.env[role === 'sender' ? 'RESEARCHBRIDGE_HANDOFF_TOKEN' : 'RESEARCHBRIDGE_READ_TOKEN'];
assert.ok(bearer, 'Set the bearer in the client environment');
let version;
let id = 0;

async function rpc(method, params, notification = false) {
  const headers = {
    Authorization: 'Bearer ' + bearer,
    'Content-Type': 'application/json',
    Accept: 'application/json, text/event-stream',
  };
  if (version) headers['MCP-Protocol-Version'] = version;
  const body = { jsonrpc: '2.0', method, ...(params ? { params } : {}) };
  if (!notification) body.id = ++id;
  const response = await fetch(endpoint, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    redirect: 'error',
    signal: AbortSignal.timeout(10000),
  });
  assert.ok(response.ok, 'MCP HTTP status ' + response.status);
  if (notification) return;
  const data = await response.json();
  assert.ok(!data.error, JSON.stringify(data.error));
  return data.result;
}

const initialized = await rpc('initialize', {
  protocolVersion: '2025-11-25',
  capabilities: {},
  clientInfo: { name: 'researchbridge-node-example', version: '0.1.0' },
});
version = initialized.protocolVersion;
await rpc('notifications/initialized', undefined, true);
const { tools } = await rpc('tools/list');
assert.equal(tools.some(tool => tool.name === 'submit_handoff'), role === 'sender');

const reply = await rpc('tools/call', {
  name: 'read_experiment',
  arguments: { experiment_id: 'cyclic-lru-8' },
});
assert.ok(!reply.isError);
const item = reply.structuredContent;
assert.equal(item.evidence_status, 'ATTESTED');
assert.equal(item.manifest.decision, 'NO_GO');
console.log(item.manifest.experiment_id, item.evidence_status, item.manifest.decision);

if (role === 'sender') {
  const submitted = await rpc('tools/call', {
    name: 'submit_handoff',
    arguments: {
      request_id: 'demo-next-step',
      message: 'The verified cyclic trace is a NO_GO at capacity 8. Test a larger capacity as a separate condition.',
      references: [{ experiment_id: item.manifest.experiment_id, digest: item.digest }],
    },
  });
  assert.ok(!submitted.isError);
  console.log(JSON.stringify(submitted.structuredContent));
}
