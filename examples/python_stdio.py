"""Read one demo experiment using the official Python MCP client."""

import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    python_path = os.environ.get("PYTHONPATH")
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "researchbridge.cli", "stdio"],
        env={"PYTHONPATH": python_path} if python_path else None,
    )
    async with stdio_client(parameters) as (incoming, outgoing):
        async with ClientSession(incoming, outgoing) as session:
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert "read_experiment" in names and "submit_handoff" not in names
            result = await session.call_tool("read_experiment", {"experiment_id": "cyclic-lru-8"})
            assert not result.is_error and result.structured_content
            item = result.structured_content
            print(item["manifest"]["experiment_id"], item["evidence_status"], item["manifest"]["decision"])


if __name__ == "__main__":
    asyncio.run(main())
