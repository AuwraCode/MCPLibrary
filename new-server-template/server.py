#!/usr/bin/env python3
"""
<server-name> MCP Server
========================
One-paragraph description of what this server does and what problem it solves.

Tools provided:
  - tool_one   : brief description
  - tool_two   : brief description

Transport: stdio (MCP standard)
Storage  : describe any files written (e.g. ~/.my-server-data.json), or "none"
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()

# TODO: define any file paths or constants your server needs, e.g.:
# DATA_FILE = Path.home() / ".my-server-data.json"

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] <server-name>: %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("<server-name>")

# ---------------------------------------------------------------------------
# Storage helpers  (delete this section if your server has no persistent state)
# ---------------------------------------------------------------------------


def _load() -> dict[str, Any]:
    """
    Load data from disk.

    Returns an empty dict if the file does not exist or is unreadable.
    """
    # TODO: replace DATA_FILE with your actual path constant
    # if not DATA_FILE.exists():
    #     return {}
    # try:
    #     return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    # except (json.JSONDecodeError, OSError) as exc:
    #     log.warning("Could not read data file (%s); returning empty store.", exc)
    #     return {}
    return {}


def _save(data: dict[str, Any]) -> None:
    """
    Persist data to disk atomically via a tmp-rename write.

    Args:
        data: The store dict to serialise.

    Raises:
        OSError: if the file cannot be written.
    """
    # TODO: replace DATA_FILE with your actual path constant
    # DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    # tmp = DATA_FILE.with_suffix(".tmp")
    # try:
    #     tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    #     tmp.replace(DATA_FILE)
    # except OSError:
    #     tmp.unlink(missing_ok=True)
    #     raise
    pass


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

app = Server("<server-name>")  # TODO: replace with your server name


@app.list_tools()
async def list_tools() -> list[Tool]:
    """Advertise all tools exposed by this server to the MCP client."""
    return [
        # ----------------------------------------------------------------
        # TODO: add one Tool(...) block per tool your server provides.
        # ----------------------------------------------------------------
        Tool(
            name="tool_one",
            description=(
                "One or two sentences describing what this tool does, what "
                "it returns, and any important behaviour the caller should know."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "required_arg": {
                        "type": "string",
                        "description": "Description of this argument.",
                    },
                    "optional_arg": {
                        "type": "integer",
                        "description": "Description of this argument (optional).",
                    },
                },
                "required": ["required_arg"],
            },
        ),
        Tool(
            name="tool_two",
            description="Description of tool_two.",
            inputSchema={
                "type": "object",
                "properties": {
                    "param": {
                        "type": "string",
                        "description": "Description of param.",
                    }
                },
                "required": ["param"],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def _tool_tool_one(required_arg: str, optional_arg: int = 10) -> str:
    """
    Implementation of tool_one.

    Args:
        required_arg: Description of required_arg.
        optional_arg: Description of optional_arg (default 10).

    Returns:
        A result string (plain text or JSON-formatted).
    """
    # TODO: implement
    return json.dumps({"required_arg": required_arg, "optional_arg": optional_arg})


def _tool_tool_two(param: str) -> str:
    """
    Implementation of tool_two.

    Args:
        param: Description of param.

    Returns:
        A result string.
    """
    # TODO: implement
    return f"tool_two called with param='{param}'"


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------


@app.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """
    Route an incoming tool call to the appropriate handler function.

    Args:
        name     : Tool name as advertised in list_tools().
        arguments: Validated arguments dict from the MCP client.

    Returns:
        Single-element list with a TextContent result string.
    """
    try:
        if name == "tool_one":
            result = _tool_tool_one(
                required_arg=arguments["required_arg"],
                optional_arg=int(arguments.get("optional_arg", 10)),
            )

        elif name == "tool_two":
            result = _tool_tool_two(param=arguments["param"])

        # TODO: add more elif branches as you add tools

        else:
            raise ValueError(f"Unknown tool: '{name}'")

    except KeyError as exc:
        result = f"ERROR: missing required argument {exc}."
    except (TypeError, ValueError) as exc:
        result = f"ERROR: invalid argument — {exc}."
    except Exception as exc:  # noqa: BLE001
        log.exception("Unexpected error in tool '%s'", name)
        result = f"ERROR: unexpected server error: {exc}"

    return [TextContent(type="text", text=result)]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


async def main() -> None:
    """Start the MCP server on stdio and run until the client disconnects."""
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
