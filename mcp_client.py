"""
Synchronous-friendly wrapper around the MCP Python SDK's stdio client, so
the harness loop can propose a tool call and get back a plain result
without every caller needing to know it's talking to a subprocess over a
JSON-RPC protocol underneath.

One MCPToolClient per ticket: mcp_server.py is launched with the ticket's
authorized customer_id baked into its environment, so permission scoping
is enforced by the server itself — never trusted from anything the model
says, and never bypassable by rewording a request.

Tool schemas (name, description, input schema) are read from the server at
connect time, not hand-written here — FastMCP derives them from
mcp_server.py's type hints, so the two sides can't drift out of sync.

Implementation note: the MCP SDK's session/transport use anyio task groups,
which require __aenter__/__aexit__ to happen in the same asyncio task. So
the whole session (connect, serve calls, close) runs as one coroutine on a
dedicated background thread; the synchronous methods below just hand work
to it over a plain queue.Queue and block for the reply.
"""

import asyncio
import queue
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

_STOP = object()


class MCPToolClient:
    def __init__(self, customer_id: str):
        self._customer_id = customer_id
        self._tools: list[dict] = []
        self._requests: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._error: Exception | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def connect(self) -> None:
        self._thread.start()
        self._ready.wait()
        if self._error is not None:
            raise self._error

    def _run(self) -> None:
        asyncio.run(self._session_main())

    async def _session_main(self) -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=["mcp_server.py"],
            env={"ORDERCARE_CUSTOMER_ID": self._customer_id},
        )
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    listed = await session.list_tools()
                    self._tools = [
                        {"name": t.name, "description": t.description or "", "input_schema": t.inputSchema}
                        for t in listed.tools
                    ]
                    self._ready.set()

                    loop = asyncio.get_event_loop()
                    while True:
                        job = await loop.run_in_executor(None, self._requests.get)
                        if job is _STOP:
                            break
                        name, arguments, response_q = job
                        try:
                            result = await session.call_tool(name, arguments)
                            text = "\n".join(b.text for b in result.content if hasattr(b, "text"))
                            response_q.put(("ok", f"Error: {text}" if result.isError else text))
                        except Exception as e:
                            response_q.put(("err", e))
        except Exception as e:
            self._error = e
            self._ready.set()

    def anthropic_tools(self) -> list[dict]:
        return [
            {"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
            for t in self._tools
        ]

    def groq_tools(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["input_schema"],
                },
            }
            for t in self._tools
        ]

    def call_tool(self, name: str, arguments: dict) -> str:
        response_q: queue.Queue = queue.Queue()
        self._requests.put((name, arguments, response_q))
        status, payload = response_q.get()
        if status == "err":
            raise payload
        return payload

    def close(self) -> None:
        self._requests.put(_STOP)
        self._thread.join(timeout=5)
