#!/usr/bin/env python3
"""
Integration test for the project-memory MCP server.

Calls the tool handler functions directly (no network/stdio required) against
the real ~/.claude-memory.json file, so the test reflects true end-to-end
behaviour including disk persistence.

Run:
    python3 project-memory/test.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Make sure we can import from this directory regardless of cwd
sys.path.insert(0, str(Path(__file__).parent))

from server import (
    _tool_add_todo,
    _tool_complete_todo,
    _tool_get_project_context,
    _tool_list_projects,
    _tool_update_project,
)

PROJECT = "auwratest"
SEP = "-" * 60


def section(title: str) -> None:
    print(f"\n{SEP}")
    print(f"  {title}")
    print(SEP)


def pretty(raw: str) -> None:
    """Print a JSON string prettily, or plain text if not JSON."""
    try:
        print(json.dumps(json.loads(raw), indent=2))
    except json.JSONDecodeError:
        print(raw)


# ---------------------------------------------------------------------------
# Step 1 — initial context (project does not exist yet)
# ---------------------------------------------------------------------------
section("STEP 1 — get_project_context (project not yet created)")
result = _tool_get_project_context(PROJECT)
pretty(result)
ctx = json.loads(result)
assert "_info" in ctx, "Expected _info hint for new project"
assert ctx["decisions"] == []
assert ctx["todo"] == []
print("\n✓ Empty template returned as expected.")

# ---------------------------------------------------------------------------
# Step 2 — update_project: add decisions, note, key_files
# ---------------------------------------------------------------------------
section("STEP 2 — update_project (3 decisions + note + key_files)")
result = _tool_update_project(
    PROJECT,
    decisions=[
        "Use JSON file storage for simplicity — no DB dependency",
        "Atomic writes via tmp-rename to prevent corruption",
        "Server name matches directory name for discoverability",
    ],
    note="Initial project scaffold created. MCP server registered at user scope.",
    key_files=[
        "~/Documents/MCP/project-memory/server.py",
        "~/.claude-memory.json",
    ],
)
print(result)
assert "appended 3 decision" in result
assert "added 1 note" in result
assert "added 2 key file" in result
print("\n✓ Decisions, note, and key_files persisted.")

# ---------------------------------------------------------------------------
# Step 3 — add_todo: 3 items one at a time
# ---------------------------------------------------------------------------
section("STEP 3 — add_todo (3 items)")
todos = [
    "Write unit tests for _tool_complete_todo edge cases",
    "Add fuzzy matching to complete_todo item lookup",
    "Document ~/.claude-memory.json schema in README",
]
for item in todos:
    result = _tool_add_todo(PROJECT, item)
    print(result)
    assert "Added todo" in result, f"Unexpected result: {result}"

# Verify duplicate is rejected
dup_result = _tool_add_todo(PROJECT, todos[0])
assert "already in" in dup_result
print(f"\n(Duplicate test) → {dup_result}")
print("\n✓ All 3 todos added; duplicate correctly rejected.")

# ---------------------------------------------------------------------------
# Step 4 — retrieve and print full context
# ---------------------------------------------------------------------------
section("STEP 4 — get_project_context (after updates)")
result = _tool_get_project_context(PROJECT)
pretty(result)
ctx = json.loads(result)
assert len(ctx["decisions"]) == 3
assert len(ctx["todo"]) == 3
assert len(ctx["notes"]) == 1
assert len(ctx["key_files"]) == 2
assert "_info" not in ctx, "Existing project should not carry _info hint"
print("\n✓ Context matches expected shape.")

# ---------------------------------------------------------------------------
# Step 5 — complete one todo
# ---------------------------------------------------------------------------
section("STEP 5 — complete_todo (mark first item done)")
target = todos[0]
result = _tool_complete_todo(PROJECT, target)
print(result)
assert "Completed" in result
assert "2 item(s) remaining" in result
print("\n✓ Todo marked complete.")

# ---------------------------------------------------------------------------
# Step 6 — attempt to complete non-existent item
# ---------------------------------------------------------------------------
section("STEP 6 — complete_todo (item not found — error path)")
result = _tool_complete_todo(PROJECT, "this item does not exist")
print(result)
assert "ERROR" in result
print("\n✓ Error returned with current todo list.")

# ---------------------------------------------------------------------------
# Step 7 — retrieve context again and confirm changes
# ---------------------------------------------------------------------------
section("STEP 7 — get_project_context (final state)")
result = _tool_get_project_context(PROJECT)
pretty(result)
ctx = json.loads(result)
assert len(ctx["todo"]) == 2,      f"Expected 2 open todos, got {len(ctx['todo'])}"
assert len(ctx["completed"]) == 1, f"Expected 1 completed, got {len(ctx['completed'])}"
assert ctx["completed"][0]["item"] == target
assert "completed_on" in ctx["completed"][0]
print("\n✓ Completed item moved correctly; 2 todos remain.")

# ---------------------------------------------------------------------------
# Step 8 — list_projects
# ---------------------------------------------------------------------------
section("STEP 8 — list_projects")
result = _tool_list_projects()
pretty(result)
projects = json.loads(result)
names = [p["project"] for p in projects]
assert PROJECT in names
entry = next(p for p in projects if p["project"] == PROJECT)
assert entry["open_todos"] == 2
assert entry["completed_todos"] == 1
assert entry["decisions"] == 3
print(f"\n✓ list_projects shows '{PROJECT}' with correct counts.")

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------
print(f"\n{'=' * 60}")
print("  ALL TESTS PASSED")
print(f"{'=' * 60}\n")
