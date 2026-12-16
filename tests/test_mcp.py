import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

import pytest
from starlette.testclient import TestClient

from researchbridge.demo import generate
from researchbridge.mcp_server import create_app
from researchbridge.store import Store


ROOT = Path(__file__).resolve().parents[1]


def seed(directory):
    store = Store(directory / ".researchbridge" / "state.sqlite")
    for row in generate(directory / ".researchbridge" / "corpus").values():
        store.publish(row)
    return store


def test_http_auth_and_schema(tmp_path):
    store = seed(tmp_path)
    reader, sender = (secrets.token_hex(32) for _ in range(2))
    endpoint = "/mcp"
    with TestClient(create_app(store, reader=reader, sender=sender), base_url="http://127.0.0.1:8484") as client:
        def request(method, args=None, bearer=reader, origin=None):
            headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
            if bearer:
                headers["Authorization"] = "Bearer " + bearer
            if origin:
                headers["Origin"] = origin
            return client.post(endpoint, headers=headers,
                               json={"jsonrpc": "2.0", "id": 1, "method": method, "params": args or {}})

        assert request("tools/list", bearer=False).status_code == 401
        assert request("tools/list", origin="https://example.invalid").status_code == 403
        reader_tools = {x["name"] for x in request("tools/list").json()["result"]["tools"]}
        sender_tools = {x["name"] for x in request("tools/list", bearer=sender).json()["result"]["tools"]}
        assert "read_experiment" in reader_tools and "submit_handoff" not in reader_tools
        assert "submit_handoff" in sender_tools
        denied = request("tools/call", {"name": "submit_handoff"}).json()["result"]
        assert denied["isError"]
        malformed = request("tools/call", {"name": "read_experiment",
                            "arguments": {"experiment_id": "../private"}}, bearer=sender).json()["result"]
        assert malformed["isError"]


def test_python_stdio_client(tmp_path):
    seed(tmp_path)
    result = subprocess.run([sys.executable, str(ROOT / "examples" / "python_stdio.py")], cwd=tmp_path,
                            text=True, capture_output=True, timeout=30, check=True)
    assert "cyclic-lru-8 ATTESTED NO_GO" in result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for the HTTP example")
def test_node_http_round_trip(tmp_path):
    store = seed(tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {**os.environ, "RESEARCHBRIDGE_READ_TOKEN": secrets.token_hex(32),
           "RESEARCHBRIDGE_HANDOFF_TOKEN": secrets.token_hex(32)}
    endpoint = f"http://127.0.0.1:{port}/mcp"
    server_command = [sys.executable, "-m", "researchbridge.cli", "serve", "--port", str(port)]
    with subprocess.Popen(server_command, cwd=tmp_path, env=env, stderr=subprocess.DEVNULL) as server:
        try:
            for _ in range(100):
                if server.poll() is not None:
                    pytest.fail("MCP process exited before accepting connections")
                try:
                    request = Request(endpoint, headers={"Authorization": "Bearer " + env["RESEARCHBRIDGE_READ_TOKEN"],
                                                          "Accept": "text/event-stream"})
                    with urlopen(request, timeout=0.1):
                        break
                except URLError as exc:
                    if getattr(exc, "code", None) == 405:
                        break
                    time.sleep(0.05)
            result = subprocess.run(["node", str(ROOT / "examples" / "http_client.mjs"), endpoint, "sender"],
                                    env=env, text=True, capture_output=True, timeout=25, check=True)
            assert "cyclic-lru-8 ATTESTED NO_GO" in result.stdout
            assert '"status":"QUEUED"' in result.stdout
            queued = store.receipt("demo-next-step")
            assert store.acknowledge("demo-next-step", queued["digest"])["status"] == "RECEIVED"
        finally:
            server.terminate()
            server.wait(timeout=10)


def test_local_agent_receives_and_acknowledges_exact_message(tmp_path):
    import asyncio

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    store = seed(tmp_path)
    record = store.read("cyclic-lru-8")
    reference = {"experiment_id": "cyclic-lru-8", "digest": record["digest"]}
    store.submit("local-receipt", "Review the failed cyclic run", [reference])

    async def receive():
        args = ["-m", "researchbridge.cli", "--db", str(store.path), "stdio", "--receiver"]
        path = os.getenv("PYTHONPATH")
        params = StdioServerParameters(command=sys.executable, args=args,
                                       env={"PYTHONPATH": path} if path else None)
        async with stdio_client(params) as (incoming, outgoing):
            async with ClientSession(incoming, outgoing) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                assert "acknowledge_handoff" in names and "submit_handoff" not in names
                response = await session.call_tool("read_pending_handoffs", {})
                item, = response.structured_content["items"]
                assert item["evidence"] == [reference]
                acknowledged = await session.call_tool("acknowledge_handoff", {
                    "request_id": item["request_id"], "checksum": item["digest"],
                })
                assert acknowledged.structured_content["status"] == "RECEIVED"
                assert store.inbox() == []

                receipts = [store.submit(f"queued-{i:02d}", "Pending suggestion", [reference]) for i in range(64)]
                with store.connection() as db:
                    db.execute("UPDATE handoffs SET created_at = 1 WHERE received_at IS NULL")

                async def page(**args):
                    result = await session.call_tool("read_pending_handoffs", {"limit": 25, **args})
                    assert not result.is_error
                    return result.structured_content

                first = await page()
                assert len(first["items"]) == 25
                anchor = first["items"][-1]
                assert first["next_after"] == anchor["request_id"]
                store.acknowledge(anchor["request_id"], anchor["digest"])
                second = await page(after=first["next_after"])
                third = await page(after=second["next_after"])
                assert len(second["items"]) == 25 and len(third["items"]) == 14
                assert third["next_after"] is None
                ids = [row["request_id"] for part in (first, second, third) for row in part["items"]]
                assert ids == [row["request_id"] for row in receipts]

    asyncio.run(receive())
    assert store.receipt("local-receipt")["status"] == "RECEIVED"
