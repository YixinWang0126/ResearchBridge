"""Expose the evidence catalog and optional handoff inbox over MCP."""

import asyncio
from contextvars import ContextVar
import hmac
import os

from jsonschema import Draft202012Validator, ValidationError
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from .evidence import DECISIONS, ID_PATTERN, STORED_ID_PATTERN, encode


ROLE = ContextVar("researchbridge_role", default=None)
ID = {"type": "string", "pattern": ID_PATTERN}
STORED_ID = {"type": "string", "pattern": STORED_ID_PATTERN}
DIGEST = {"type": "string", "pattern": "^[0-9a-f]{64}$"}


def schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TOOLS = {
    "read_research_map": ("List topics and evidence counts by status and decision.", schema({})),
    "search_experiments": (
        "Search experiment IDs, reports, manifest text and metrics. Filter by topic, decision and evidence status. "
        "Continue with next_after and the same filters.",
        schema({
            "query": {"type": "string", "maxLength": 200},
            "topic": STORED_ID,
            "decision": {"enum": list(DECISIONS)},
            "evidence_status": {"enum": ["ATTESTED", "HISTORICAL"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 25},
            "after": STORED_ID,
        }),
    ),
    "read_experiment": (
        "Return the manifest, conditions, report, metrics, audit and digest for one exact experiment ID.",
        schema({"experiment_id": STORED_ID}, ("experiment_id",)),
    ),
    "submit_handoff": (
        "Queue a suggestion with the experiment IDs and exact digests read from the catalog. "
        "A receipt records a queue write; it grants no execution permission.",
        schema({
            "request_id": ID,
            "message": {"type": "string", "minLength": 1, "maxLength": 4000},
            "references": {"type": "array", "minItems": 1, "maxItems": 8,
                           "items": schema({"experiment_id": STORED_ID, "digest": DIGEST}, ("experiment_id", "digest"))},
        }, ("request_id", "message", "references")),
    ),
    "read_handoff_receipt": (
        "Read a receipt by request ID. RECEIVED records exact-digest acknowledgment by the local receiver.",
        schema({"request_id": ID}, ("request_id",)),
    ),
    "read_pending_handoffs": (
        "Read unacknowledged suggestions and their evidence references as the local receiver. "
        "Pass next_after as after to continue.",
        schema({"limit": {"type": "integer", "minimum": 1, "maximum": 25}, "after": ID}),
    ),
    "acknowledge_handoff": (
        "Acknowledge receipt of an exact suggestion digest. Execution has its own authorization.",
        schema({"request_id": ID, "checksum": DIGEST}, ("request_id", "checksum")),
    ),
}
TOOL_ROLES = {
    "submit_handoff": "sender", "read_handoff_receipt": "sender",
    "read_pending_handoffs": "receiver", "acknowledge_handoff": "receiver",
}
WRITE_TOOLS = {"submit_handoff", "acknowledge_handoff"}


def permitted(name):
    return name in TOOLS and (name not in TOOL_ROLES or TOOL_ROLES[name] == ROLE.get())


def build_server(store):
    handlers = {
        "read_research_map": store.research_map,
        "search_experiments": store.search,
        "read_experiment": store.read,
        "submit_handoff": store.submit,
        "read_handoff_receipt": store.receipt,
        "read_pending_handoffs": store.inbox_page,
        "acknowledge_handoff": store.acknowledge,
    }

    async def list_tools(_context, _params):
        return types.ListToolsResult(tools=[
            types.Tool(
                name=name, description=description, input_schema=input_schema,
                annotations=types.ToolAnnotations(
                    read_only_hint=name not in WRITE_TOOLS, destructive_hint=False, idempotent_hint=True,
                ),
            )
            for name, (description, input_schema) in TOOLS.items()
            if permitted(name)
        ])

    async def call_tool(_context, params):
        try:
            name = params.name
            if not permitted(name):
                raise ValueError("Tool is unavailable for this identity")
            arguments = params.arguments or {}
            Draft202012Validator(TOOLS[name][1]).validate(arguments)
            result = await asyncio.to_thread(handlers[name], **arguments)
            return types.CallToolResult(
                structured_content=result, content=[types.TextContent(type="text", text=encode(result))],
            )
        except ValidationError:
            return types.CallToolResult(
                is_error=True, content=[types.TextContent(type="text", text="Arguments failed schema validation")],
            )
        except ValueError as exc:
            return types.CallToolResult(
                is_error=True, content=[types.TextContent(type="text", text=str(exc))],
            )

    return Server("researchbridge", version="0.1.0", on_list_tools=list_tools, on_call_tool=call_tool)


class BearerAuth:
    def __init__(self, app, reader, sender=None):
        values = (reader,) if sender is None else (reader, sender)
        if any(not value or len(value) < 32 or not value.isascii() or not value.isalnum() for value in values):
            raise ValueError("Configure separate alphanumeric bearer tokens of at least 32 characters")
        if sender is not None and hmac.compare_digest(reader, sender):
            raise ValueError("Reader and sender must use separate bearer tokens")
        self.app = app
        self.tokens = {"reader": ("Bearer " + reader).encode()}
        if sender:
            self.tokens["sender"] = ("Bearer " + sender).encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if any(name.lower() == b"origin" for name, _ in scope["headers"]):
            return await JSONResponse({"error": "Browser origins are disabled"}, status_code=403)(scope, receive, send)
        headers = [value for name, value in scope["headers"] if name.lower() == b"authorization"]
        role = next((key for key, token in self.tokens.items()
                     if len(headers) == 1 and hmac.compare_digest(headers[0], token)), None)
        if role is None:
            return await JSONResponse(
                {"error": "Authentication required"}, status_code=401, headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
        context = ROLE.set(role)
        try:
            await self.app(scope, receive, send)
        finally:
            ROLE.reset(context)


def create_app(store, reader=None, sender=None):
    server = build_server(store)
    app = server.streamable_http_app(
        json_response=True, stateless_http=True, max_request_body_size=32768,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*"],
            allowed_origins=[],
        ),
    )
    return BearerAuth(app, reader or os.getenv("RESEARCHBRIDGE_READ_TOKEN"),
                      sender if sender is not None else os.getenv("RESEARCHBRIDGE_HANDOFF_TOKEN"))


async def run_stdio(store, *, receiver=False):
    context = ROLE.set("receiver" if receiver else "reader")
    try:
        server = build_server(store)
        async with stdio_server() as (incoming, outgoing):
            await server.run(incoming, outgoing, server.create_initialization_options())
    finally:
        ROLE.reset(context)
