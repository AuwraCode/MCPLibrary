#!/usr/bin/env python3
"""
project-memory MCP Server
=========================
Provides persistent project memory across Claude Code sessions by storing
structured context in a single JSON file at ~/.claude-memory.json.

Each project entry holds:
  - decisions : append-only list of architectural/design decisions
  - notes     : freeform list of notes
  - todo      : active to-do items
  - completed : items moved from todo with completion date
  - key_files : important file paths worth remembering
  - last_session : ISO-8601 date of the most recent update

Transport: stdio (MCP standard)
Storage  : ~/.claude-memory.json  (created automatically on first write)
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import date, datetime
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

MEMORY_FILE = Path.home() / ".claude-memory.json"

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] project-memory: %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("project-memory")

# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------


def _today() -> str:
    """Return today's date as an ISO-8601 string (YYYY-MM-DD)."""
    return date.today().isoformat()


def _load() -> dict[str, Any]:
    """
    Load the memory store from disk.

    Returns an empty dict if the file does not exist or contains invalid JSON,
    so callers never have to deal with I/O errors on reads.
    """
    if not MEMORY_FILE.exists():
        return {}
    try:
        text = MEMORY_FILE.read_text(encoding="utf-8")
        data = json.loads(text)
        if not isinstance(data, dict):
            log.warning("Memory file contained non-dict JSON; resetting to empty store.")
            return {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("Could not read memory file (%s); returning empty store.", exc)
        return {}


def _save(data: dict[str, Any]) -> None:
    """
    Persist the memory store to disk atomically.

    Writes to a sibling `.tmp` file first, then renames to avoid corruption
    if the process is interrupted mid-write.

    Raises:
        OSError: if the file cannot be written (permissions, disk full, etc.).
    """
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MEMORY_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(MEMORY_FILE)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _empty_project(project: str) -> dict[str, Any]:
    """
    Return a blank project template.

    Args:
        project: The project name to embed in the template.

    Returns:
        A dict with all expected keys set to their zero values.
    """
    return {
        "project": project,
        "last_session": None,
        "decisions": [],
        "notes": [],
        "todo": [],
        "completed": [],
        "key_files": [],
    }


def _get_or_create(data: dict[str, Any], project: str) -> dict[str, Any]:
    """
    Retrieve an existing project entry or insert and return a fresh template.

    Mutates *data* in-place when a new project is created, so callers can
    save after calling this function without an extra existence check.

    Args:
        data   : The full in-memory store (modified in-place).
        project: The project name to look up or create.

    Returns:
        The project dict (either existing or newly created).
    """
    if project not in data:
        data[project] = _empty_project(project)
    return data[project]


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

app = Server("project-memory")


@app.list_tools()
async def list_tools() -> list[Tool]:
    """Advertise all tools exposed by this server to the MCP client."""
    return [
        Tool(
            name="get_project_context",
            description=(
                "Return the full stored context for a project: decisions, notes, "
                "todo items, completed tasks, key files, and the date of the last "
                "session. If the project has never been saved an empty template is "
                "returned so the caller always receives a consistent shape."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "The unique project identifier (e.g. 'my-app').",
                    }
                },
                "required": ["project"],
            },
        ),
        Tool(
            name="update_project",
            description=(
                "Update stored context for a project. "
                "decisions and key_files are *appended* to any existing values. "
                "todo *replaces* the existing list. "
                "note is appended as a new entry in the notes list. "
                "last_session is always set to today's date. "
                "The project is created if it does not yet exist."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "The unique project identifier.",
                    },
                    "decisions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "New decision strings to append to the decisions list.",
                    },
                    "note": {
                        "type": "string",
                        "description": "A single note to append to the notes list.",
                    },
                    "todo": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Full replacement list of active to-do items.",
                    },
                    "key_files": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "File paths to append to the key_files list (duplicates ignored).",
                    },
                },
                "required": ["project"],
            },
        ),
        Tool(
            name="list_projects",
            description=(
                "Return a summary of every project in the memory store: project name, "
                "last session date, number of open to-do items, and the most recent "
                "note (if any) as a one-line summary."
            ),
            inputSchema={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
        Tool(
            name="add_todo",
            description=(
                "Append a single to-do item to a project without touching the rest of "
                "the todo list. Creates the project if it does not exist. "
                "Duplicate items are silently ignored."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "The unique project identifier.",
                    },
                    "item": {
                        "type": "string",
                        "description": "The to-do item text to add.",
                    },
                },
                "required": ["project", "item"],
            },
        ),
        Tool(
            name="complete_todo",
            description=(
                "Mark a to-do item as done: removes it from the active todo list and "
                "appends it to the completed list with today's completion date. "
                "Returns an error message if the item is not found."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "The unique project identifier.",
                    },
                    "item": {
                        "type": "string",
                        "description": "The exact to-do item text to mark as complete.",
                    },
                },
                "required": ["project", "item"],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def _tool_get_project_context(project: str) -> str:
    """
    Load and return the full context for *project*.

    If the project does not exist in the store, an empty template is returned
    along with a hint message so the caller knows this is a new project.

    Args:
        project: The project identifier to retrieve.

    Returns:
        A JSON-formatted string of the project context.
    """
    data = _load()
    is_new = project not in data
    entry = _get_or_create(data, project)

    result: dict[str, Any] = dict(entry)
    if is_new:
        result["_info"] = (
            f"Project '{project}' has no saved context yet. "
            "Use update_project() to start recording decisions, notes, and tasks."
        )

    return json.dumps(result, indent=2, ensure_ascii=False)


def _tool_update_project(
    project: str,
    decisions: list[str] | None = None,
    note: str | None = None,
    todo: list[str] | None = None,
    key_files: list[str] | None = None,
) -> str:
    """
    Apply one or more updates to *project* and persist to disk.

    - decisions : each string is appended individually.
    - note      : appended as a single entry to the notes list.
    - todo      : the active todo list is *replaced* wholesale.
    - key_files : each path is appended; existing paths are kept (no duplicates).
    - last_session is always updated to today.

    Args:
        project   : The project identifier to update or create.
        decisions : Optional list of new decision strings to append.
        note      : Optional single note string to append.
        todo      : Optional replacement todo list.
        key_files : Optional file paths to append (deduped).

    Returns:
        A confirmation message summarising what was changed.
    """
    data = _load()
    entry = _get_or_create(data, project)
    changes: list[str] = []

    if decisions:
        entry["decisions"].extend(decisions)
        changes.append(f"appended {len(decisions)} decision(s)")

    if note is not None:
        entry["notes"].append(note)
        changes.append("added 1 note")

    if todo is not None:
        entry["todo"] = list(todo)
        changes.append(f"replaced todo list ({len(todo)} item(s))")

    if key_files:
        existing = set(entry["key_files"])
        new_files = [f for f in key_files if f not in existing]
        entry["key_files"].extend(new_files)
        if new_files:
            changes.append(f"added {len(new_files)} key file(s)")
        else:
            changes.append("no new key files (all already present)")

    entry["last_session"] = _today()

    try:
        _save(data)
    except OSError as exc:
        return f"ERROR: could not save memory file: {exc}"

    summary = "; ".join(changes) if changes else "no field updates (last_session refreshed)"
    return f"Project '{project}' updated — {summary}. Last session set to {entry['last_session']}."


def _tool_list_projects() -> str:
    """
    Return a tabular summary of all known projects.

    Each entry includes project name, last_session date, open todo count,
    and the most recent note truncated to 80 characters.

    Returns:
        A JSON-formatted list of summary dicts, or a human-readable message
        if the store is empty.
    """
    data = _load()
    if not data:
        return "No projects found. Use update_project() to create the first one."

    summaries = []
    for name, entry in sorted(data.items()):
        latest_note = ""
        if entry.get("notes"):
            raw = entry["notes"][-1]
            latest_note = raw[:80] + ("…" if len(raw) > 80 else "")

        summaries.append(
            {
                "project": name,
                "last_session": entry.get("last_session"),
                "open_todos": len(entry.get("todo", [])),
                "completed_todos": len(entry.get("completed", [])),
                "decisions": len(entry.get("decisions", [])),
                "latest_note": latest_note or None,
            }
        )

    return json.dumps(summaries, indent=2, ensure_ascii=False)


def _tool_add_todo(project: str, item: str) -> str:
    """
    Append *item* to the active todo list of *project*.

    Creates the project if it does not exist. Silently ignores duplicate items
    (case-sensitive comparison).

    Args:
        project: The project identifier.
        item   : The to-do item text.

    Returns:
        A confirmation string or duplicate-notice string.
    """
    item = item.strip()
    if not item:
        return "ERROR: todo item cannot be empty."

    data = _load()
    entry = _get_or_create(data, project)

    if item in entry["todo"]:
        return f"'{item}' is already in the todo list for '{project}'. No change made."

    entry["todo"].append(item)
    entry["last_session"] = _today()

    try:
        _save(data)
    except OSError as exc:
        return f"ERROR: could not save memory file: {exc}"

    return f"Added todo to '{project}': \"{item}\" (total open: {len(entry['todo'])})."


def _tool_complete_todo(project: str, item: str) -> str:
    """
    Move *item* from the active todo list to the completed list with today's date.

    Performs an exact (case-sensitive) match. If the item is not found, returns
    a descriptive error that includes the current active todo list to help the
    caller supply the correct text.

    Args:
        project: The project identifier.
        item   : The exact to-do item text to complete.

    Returns:
        A confirmation string, or an error with the current todo list on mismatch.
    """
    item = item.strip()
    if not item:
        return "ERROR: todo item cannot be empty."

    data = _load()

    if project not in data:
        return f"ERROR: project '{project}' not found. Use list_projects() to see available projects."

    entry = data[project]
    todo: list[str] = entry.get("todo", [])

    if item not in todo:
        current = json.dumps(todo, ensure_ascii=False)
        return (
            f"ERROR: '{item}' not found in the todo list for '{project}'.\n"
            f"Current todo list: {current}"
        )

    todo.remove(item)
    entry["todo"] = todo

    completed_entry = {"item": item, "completed_on": _today()}
    entry.setdefault("completed", []).append(completed_entry)
    entry["last_session"] = _today()

    try:
        _save(data)
    except OSError as exc:
        return f"ERROR: could not save memory file: {exc}"

    return (
        f"Completed: \"{item}\" in '{project}' (marked done {_today()}). "
        f"{len(todo)} item(s) remaining."
    )


# ---------------------------------------------------------------------------
# Tool dispatcher
# ---------------------------------------------------------------------------


@app.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """
    Route an incoming tool call to the appropriate handler function.

    All handlers are synchronous and CPU-bound (file I/O only), so they are
    called directly without offloading to a thread pool.

    Args:
        name     : The tool name as advertised in list_tools().
        arguments: The validated arguments dict from the MCP client.

    Returns:
        A single-element list containing a TextContent with the result string.

    Raises:
        ValueError: if *name* does not match any known tool.
    """
    try:
        if name == "get_project_context":
            result = _tool_get_project_context(project=arguments["project"])

        elif name == "update_project":
            result = _tool_update_project(
                project=arguments["project"],
                decisions=arguments.get("decisions"),
                note=arguments.get("note"),
                todo=arguments.get("todo"),
                key_files=arguments.get("key_files"),
            )

        elif name == "list_projects":
            result = _tool_list_projects()

        elif name == "add_todo":
            result = _tool_add_todo(
                project=arguments["project"],
                item=arguments["item"],
            )

        elif name == "complete_todo":
            result = _tool_complete_todo(
                project=arguments["project"],
                item=arguments["item"],
            )

        else:
            raise ValueError(f"Unknown tool: '{name}'")

    except KeyError as exc:
        result = f"ERROR: missing required argument {exc}."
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
