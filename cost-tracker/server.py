#!/usr/bin/env python3
"""
cost-tracker MCP Server
=======================
Tracks Claude API token usage and cost across all projects, persisted in
~/.claude-costs.json.

Each logged entry records the project name, model used, token counts,
calculated cost in USD, and a UTC timestamp.  Summary tools let you review
spending by month, project, or day.

Pricing reference (as of 2026-04-09, verify at
https://platform.claude.com/docs/en/about-claude/models/overview):

    Model               Input ($/MTok)   Output ($/MTok)
    ─────────────────   ──────────────   ───────────────
    claude-haiku-4-5        1.00              5.00
    claude-sonnet-4-6       3.00             15.00
    claude-opus-4-6         5.00             25.00

Currency conversion: 1 USD = 3.65 PLN (update USD_TO_PLN if needed).

Transport: stdio (MCP standard)
Storage  : ~/.claude-costs.json (created automatically on first write)
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import uuid
from collections import defaultdict
from datetime import datetime, timezone, date, timedelta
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

COSTS_FILE = Path.home() / ".claude-costs.json"
USD_TO_PLN: float = 3.65

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] cost-tracker: %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("cost-tracker")

# ---------------------------------------------------------------------------
# Pricing table
# Keys are canonical model aliases (no snapshot suffix).
# Values: (input_price_per_token, output_price_per_token) in USD.
# ---------------------------------------------------------------------------

_PER_MILLION = 1_000_000

PRICING: dict[str, tuple[float, float]] = {
    # claude-haiku-4-5  →  $1.00 / $5.00 per MTok
    "claude-haiku-4-5":          (1.00 / _PER_MILLION,  5.00 / _PER_MILLION),
    # claude-sonnet-4-6  →  $3.00 / $15.00 per MTok
    "claude-sonnet-4-6":         (3.00 / _PER_MILLION, 15.00 / _PER_MILLION),
    # claude-opus-4-6  →  $5.00 / $25.00 per MTok
    "claude-opus-4-6":           (5.00 / _PER_MILLION, 25.00 / _PER_MILLION),
}

# Snapshot-suffixed aliases resolve to their canonical form.
_MODEL_ALIASES: dict[str, str] = {
    "claude-haiku-4-5-20251001": "claude-haiku-4-5",
}


def _resolve_model(raw: str) -> str | None:
    """
    Normalise a model identifier to its canonical pricing key.

    Accepts exact canonical names, snapshot-suffixed variants, and
    case-insensitive matches.  Returns None if the model is unknown.

    Args:
        raw: Any model string supplied by the caller.

    Returns:
        The canonical pricing key, or None if unrecognised.
    """
    normalised = raw.strip().lower()
    # Direct hit
    if normalised in PRICING:
        return normalised
    # Alias table (snapshot suffixes, etc.)
    if normalised in _MODEL_ALIASES:
        return _MODEL_ALIASES[normalised]
    # Prefix match: "claude-sonnet-4-6-20260101" → "claude-sonnet-4-6"
    for canonical in PRICING:
        if normalised.startswith(canonical):
            return canonical
    return None


def _calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """
    Compute the USD cost for a single API call.

    Args:
        model        : Canonical model key (output of _resolve_model).
        input_tokens : Number of input tokens billed.
        output_tokens: Number of output tokens billed.

    Returns:
        Cost in USD as a float, rounded to 8 decimal places.
    """
    in_rate, out_rate = PRICING[model]
    return round(in_rate * input_tokens + out_rate * output_tokens, 8)


# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------


def _load() -> dict[str, Any]:
    """
    Load the cost store from disk.

    Returns a dict with an ``entries`` list.  If the file is absent or
    unreadable, an empty store is returned so callers never encounter I/O
    errors on reads.

    Returns:
        Dict with shape ``{"entries": [...]}``
    """
    if not COSTS_FILE.exists():
        return {"entries": []}
    try:
        text = COSTS_FILE.read_text(encoding="utf-8")
        data = json.loads(text)
        if not isinstance(data, dict) or "entries" not in data:
            log.warning("Costs file has unexpected structure; resetting.")
            return {"entries": []}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("Could not read costs file (%s); returning empty store.", exc)
        return {"entries": []}


def _save(data: dict[str, Any]) -> None:
    """
    Persist the cost store to disk atomically via a tmp-rename write.

    Args:
        data: The full store dict to serialise.

    Raises:
        OSError: if the file cannot be written.
    """
    COSTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = COSTS_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(COSTS_FILE)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with 'Z' suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usd_pln(usd: float) -> tuple[str, str]:
    """
    Format a USD cost as display strings for both USD and PLN.

    Args:
        usd: Cost in US dollars.

    Returns:
        Tuple of (usd_string, pln_string) e.g. ("$0.0045", "0.0164 zł").
    """
    pln = usd * USD_TO_PLN
    return f"${usd:.6f}", f"{pln:.6f} zł"


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

app = Server("cost-tracker")


@app.list_tools()
async def list_tools() -> list[Tool]:
    """Advertise all tools exposed by this server to the MCP client."""
    return [
        Tool(
            name="log_usage",
            description=(
                "Record a single Claude API call. Calculates the USD cost from "
                "current Anthropic pricing, attaches a UTC timestamp, and appends "
                "the entry to ~/.claude-costs.json.\n\n"
                "Supported models: claude-haiku-4-5, claude-sonnet-4-6, "
                "claude-opus-4-6 (snapshot suffixes like -20251001 are accepted)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "Project name this usage belongs to.",
                    },
                    "model": {
                        "type": "string",
                        "description": "Model ID, e.g. 'claude-sonnet-4-6'.",
                    },
                    "input_tokens": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "Number of input tokens billed.",
                    },
                    "output_tokens": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "Number of output tokens billed.",
                    },
                },
                "required": ["project", "model", "input_tokens", "output_tokens"],
            },
        ),
        Tool(
            name="get_monthly_summary",
            description=(
                "Return the current calendar month's total spend and a breakdown "
                "by project and by model.  Costs are shown in both USD and PLN "
                f"(1 USD = {USD_TO_PLN} PLN)."
            ),
            inputSchema={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
        Tool(
            name="get_project_costs",
            description=(
                "Return the complete cost history for one project: every logged "
                "entry in chronological order plus an all-time total."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "description": "The project name to query.",
                    }
                },
                "required": ["project"],
            },
        ),
        Tool(
            name="get_daily_spend",
            description=(
                "Return a day-by-day spending table for the last N days "
                "(default 7).  Each row shows date, total cost, and the "
                "breakdown by model."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 365,
                        "description": "Number of past days to include (default 7).",
                    }
                },
                "required": [],
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def _tool_log_usage(
    project: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> str:
    """
    Validate inputs, calculate cost, and append a new usage entry to disk.

    Args:
        project      : Project identifier string.
        model        : Model identifier (canonical or snapshot-suffixed).
        input_tokens : Input token count (must be >= 0).
        output_tokens: Output token count (must be >= 0).

    Returns:
        A confirmation string with the calculated cost, or an ERROR string
        if validation fails or the file cannot be written.
    """
    project = project.strip()
    if not project:
        return "ERROR: project name cannot be empty."

    canonical = _resolve_model(model)
    if canonical is None:
        supported = ", ".join(sorted(PRICING))
        return (
            f"ERROR: unknown model '{model}'. "
            f"Supported models: {supported}."
        )

    if input_tokens < 0 or output_tokens < 0:
        return "ERROR: token counts must be non-negative integers."

    cost_usd = _calculate_cost(canonical, input_tokens, output_tokens)
    usd_str, pln_str = _usd_pln(cost_usd)

    entry: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "timestamp": _now_iso(),
        "project": project,
        "model": canonical,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
    }

    data = _load()
    data["entries"].append(entry)

    try:
        _save(data)
    except OSError as exc:
        return f"ERROR: could not save costs file: {exc}"

    total_tokens = input_tokens + output_tokens
    return (
        f"Logged usage for '{project}' ({canonical}): "
        f"{input_tokens:,} in + {output_tokens:,} out = {total_tokens:,} tokens → "
        f"{usd_str} / {pln_str}."
    )


def _tool_get_monthly_summary() -> str:
    """
    Aggregate all entries in the current calendar month (UTC).

    Produces:
    - Grand total in USD and PLN.
    - Per-project breakdown with token counts and costs.
    - Per-model breakdown with token counts and costs.

    Returns:
        JSON-formatted summary dict, or a plain message if no data exists.
    """
    data = _load()
    entries = data.get("entries", [])

    now = datetime.now(timezone.utc)
    month_prefix = now.strftime("%Y-%m")

    monthly = [e for e in entries if e.get("timestamp", "").startswith(month_prefix)]

    if not monthly:
        return f"No usage recorded for {now.strftime('%B %Y')} yet."

    total_usd = sum(e["cost_usd"] for e in monthly)
    total_in   = sum(e["input_tokens"] for e in monthly)
    total_out  = sum(e["output_tokens"] for e in monthly)

    # --- per-project ---
    by_project: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "calls": 0}
    )
    for e in monthly:
        p = by_project[e["project"]]
        p["input_tokens"]  += e["input_tokens"]
        p["output_tokens"] += e["output_tokens"]
        p["cost_usd"]      += e["cost_usd"]
        p["calls"]         += 1

    # --- per-model ---
    by_model: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "calls": 0}
    )
    for e in monthly:
        m = by_model[e["model"]]
        m["input_tokens"]  += e["input_tokens"]
        m["output_tokens"] += e["output_tokens"]
        m["cost_usd"]      += e["cost_usd"]
        m["calls"]         += 1

    def _fmt_section(raw: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        rows = []
        for name, vals in sorted(raw.items(), key=lambda kv: kv[1]["cost_usd"], reverse=True):
            usd_s, pln_s = _usd_pln(vals["cost_usd"])
            rows.append({
                "name": name,
                "calls": vals["calls"],
                "input_tokens": vals["input_tokens"],
                "output_tokens": vals["output_tokens"],
                "cost_usd": usd_s,
                "cost_pln": pln_s,
            })
        return rows

    usd_s, pln_s = _usd_pln(total_usd)
    summary = {
        "month": now.strftime("%B %Y"),
        "total_calls": len(monthly),
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "total_cost_usd": usd_s,
        "total_cost_pln": pln_s,
        "by_project": _fmt_section(by_project),
        "by_model": _fmt_section(by_model),
    }
    return json.dumps(summary, indent=2, ensure_ascii=False)


def _tool_get_project_costs(project: str) -> str:
    """
    Return the full usage history for one project.

    Entries are listed in chronological order.  An all-time total is
    included at the top level.

    Args:
        project: The exact project name to query (case-sensitive).

    Returns:
        JSON-formatted dict with ``entries`` list and aggregate totals,
        or an error/empty message.
    """
    project = project.strip()
    if not project:
        return "ERROR: project name cannot be empty."

    data = _load()
    entries = [e for e in data.get("entries", []) if e.get("project") == project]

    if not entries:
        return f"No usage recorded for project '{project}' yet."

    total_usd = sum(e["cost_usd"] for e in entries)
    total_in  = sum(e["input_tokens"] for e in entries)
    total_out = sum(e["output_tokens"] for e in entries)
    usd_s, pln_s = _usd_pln(total_usd)

    # Format each entry for display
    display_entries = []
    for e in entries:
        eu, ep = _usd_pln(e["cost_usd"])
        display_entries.append({
            "timestamp":     e["timestamp"],
            "model":         e["model"],
            "input_tokens":  e["input_tokens"],
            "output_tokens": e["output_tokens"],
            "cost_usd":      eu,
            "cost_pln":      ep,
        })

    result = {
        "project": project,
        "total_calls": len(entries),
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "all_time_cost_usd": usd_s,
        "all_time_cost_pln": pln_s,
        "entries": display_entries,
    }
    return json.dumps(result, indent=2, ensure_ascii=False)


def _tool_get_daily_spend(days: int = 7) -> str:
    """
    Build a day-by-day spending table for the last *days* calendar days (UTC).

    Days with no recorded usage are included with zero values so the table
    always has a complete date range.  Each day row lists total cost plus a
    per-model breakdown.

    Args:
        days: Number of past days to include (1–365, default 7).

    Returns:
        JSON-formatted list of daily rows, newest last.
    """
    if not (1 <= days <= 365):
        return "ERROR: days must be between 1 and 365."

    data = _load()
    entries = data.get("entries", [])

    today = date.today()
    start = today - timedelta(days=days - 1)

    # Index entries by date string
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in entries:
        ts = e.get("timestamp", "")
        entry_date_str = ts[:10]  # "YYYY-MM-DD"
        try:
            entry_date = date.fromisoformat(entry_date_str)
        except ValueError:
            continue
        if start <= entry_date <= today:
            by_date[entry_date_str].append(e)

    rows = []
    for i in range(days):
        day = start + timedelta(days=i)
        day_str = day.isoformat()
        day_entries = by_date.get(day_str, [])

        day_usd = sum(e["cost_usd"] for e in day_entries)
        usd_s, pln_s = _usd_pln(day_usd)

        # Per-model breakdown for the day
        model_breakdown: dict[str, float] = defaultdict(float)
        for e in day_entries:
            model_breakdown[e["model"]] += e["cost_usd"]

        rows.append({
            "date":        day_str,
            "calls":       len(day_entries),
            "cost_usd":    usd_s,
            "cost_pln":    pln_s,
            "by_model":    {
                m: f"${v:.6f}" for m, v in sorted(model_breakdown.items())
            } if model_breakdown else {},
        })

    grand_usd = sum(e["cost_usd"] for day_entries in by_date.values() for e in day_entries)
    grand_usd_s, grand_pln_s = _usd_pln(grand_usd)

    result = {
        "period": f"{start.isoformat()} → {today.isoformat()}",
        "total_cost_usd": grand_usd_s,
        "total_cost_pln": grand_pln_s,
        "days": rows,
    }
    return json.dumps(result, indent=2, ensure_ascii=False)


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

    Raises:
        ValueError: if *name* does not match any known tool.
    """
    try:
        if name == "log_usage":
            result = _tool_log_usage(
                project=arguments["project"],
                model=arguments["model"],
                input_tokens=int(arguments["input_tokens"]),
                output_tokens=int(arguments["output_tokens"]),
            )

        elif name == "get_monthly_summary":
            result = _tool_get_monthly_summary()

        elif name == "get_project_costs":
            result = _tool_get_project_costs(project=arguments["project"])

        elif name == "get_daily_spend":
            result = _tool_get_daily_spend(days=int(arguments.get("days", 7)))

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
