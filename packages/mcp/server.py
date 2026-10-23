"""
LicenTrace — MCP Server
=================================
Exposes deterministic compliance tools as Model Context Protocol (MCP)
tools for AI IDEs (Cursor, Kiro, Claude Desktop, etc.).

Tools
-----
check_compliance          POST /v1/compliance/check equivalent (zero LLM)
search_rulepacks          List active Rule Packs by domain
get_citation              Fetch verified citations for a rule

Usage (stdio transport)
-----------------------
  python packages/mcp/server.py

MCP client config (mcp.json)::

    {
      "mcpServers": {
        "licentrace": {
          "command": "python",
          "args": ["packages/mcp/server.py"],
          "env": {}
        }
      }
    }
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure repo root is importable
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

DISCLAIMER = "Not tax advice. Verify with a Chartered Accountant."

# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "check_compliance",
        "description": (
            "Run a deterministic Indian compliance check against an active Rule Pack. "
            "Returns outcome, calculation, citations, and trace. "
            "ZERO LLM calls — all arithmetic is computed by the Phase 2 deterministic engine. "
            + DISCLAIMER
        ),
        "inputSchema": {
            "type": "object",
            "required": ["rule_id"],
            "properties": {
                "rule_id": {
                    "type": "string",
                    "description": "Rule identifier, e.g. 'gst.late_fee.gstr3b' or 'payroll_pf.employee_contribution'",
                },
                "inputs": {
                    "type": "object",
                    "description": "Input variables for the rule (e.g. {\"days_late\": 100})",
                },
                "as_of": {
                    "type": "string",
                    "description": "ISO date for effective-date resolution, e.g. '2026-04-01'",
                },
                "compare_to_version": {
                    "type": "string",
                    "description": "Compare current result against this Rule Pack version side-by-side",
                },
            },
        },
    },
    {
        "name": "search_rulepacks",
        "description": (
            "Find active Indian compliance Rule Packs by domain or slug. "
            "Returns rule IDs, versions, domains, and jurisdictions. "
            "Covers: GST (gst), TDS (income_tax_tds), PF (payroll_pf), "
            "ESIC (payroll_esic), Professional Tax (professional_tax), FSSAI (fssai)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {
                    "type": "string",
                    "description": "Filter by domain: gst, income_tax_tds, payroll_pf, payroll_esic, professional_tax",
                },
                "slug": {
                    "type": "string",
                    "description": "Filter by pack slug, e.g. 'gst_itc', 'tds_194c'",
                },
            },
        },
    },
    {
        "name": "get_citation",
        "description": (
            "Retrieve verified citations for a compliance rule. "
            "Returns verbatim quote_span, page, notification number, and source URL. "
            "All citations are cross-verified against source documents."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["rule_id"],
            "properties": {
                "rule_id": {
                    "type": "string",
                    "description": "Rule identifier to look up citations for",
                },
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------

def _exec_check_compliance(args: dict) -> str:
    from packages.sdk_py.licentrace import EmbeddedClient
    from datetime import date as _date

    client = EmbeddedClient()
    as_of = _date.fromisoformat(args["as_of"]) if args.get("as_of") else None
    result = client.check(
        rule_id=args["rule_id"],
        inputs=args.get("inputs", {}),
        as_of=as_of,
        compare_to_version=args.get("compare_to_version"),
    )
    return json.dumps(result, indent=2, default=str)


def _exec_search_rulepacks(args: dict) -> str:
    from packages.sdk_py.licentrace import EmbeddedClient

    client = EmbeddedClient()
    rules = client.list_rules(domain=args.get("domain"))
    slug_filter = args.get("slug")
    if slug_filter:
        rules = [r for r in rules if slug_filter in r.get("pack_slug", "")]
    return json.dumps({"rules": rules, "count": len(rules)}, indent=2)


def _exec_get_citation(args: dict) -> str:
    from packages.sdk_py.licentrace import EmbeddedClient

    client = EmbeddedClient()
    citations = client.get_citation(rule_id=args["rule_id"])
    return json.dumps({
        "rule_id": args["rule_id"],
        "citations": citations,
        "disclaimer": DISCLAIMER,
    }, indent=2)


DISPATCH = {
    "check_compliance": _exec_check_compliance,
    "search_rulepacks": _exec_search_rulepacks,
    "get_citation": _exec_get_citation,
}


# ---------------------------------------------------------------------------
# MCP stdio transport
# ---------------------------------------------------------------------------

def _send(obj: dict) -> None:
    line = json.dumps(obj, ensure_ascii=False)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _handle(message: dict) -> dict | None:
    method = message.get("method", "")
    msg_id = message.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "licentrace",
                    "version": "0.1.0",
                },
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "result": {"tools": TOOLS},
        }

    if method == "tools/call":
        params = message.get("params", {})
        tool_name = params.get("name", "")
        tool_args = params.get("arguments", {})
        fn = DISPATCH.get(tool_name)
        if not fn:
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "error": {"code": -32601, "message": f"Tool '{tool_name}' not found"},
            }
        try:
            content_text = fn(tool_args)
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": content_text}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    if method == "notifications/initialized":
        return None  # no response needed

    # Unknown method
    if msg_id is not None:
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "error": {"code": -32601, "message": f"Method '{method}' not supported"},
        }
    return None


def main() -> None:
    """Run MCP server over stdio (JSON-RPC 2.0)."""
    for raw_line in sys.stdin:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            message = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        response = _handle(message)
        if response is not None:
            _send(response)


if __name__ == "__main__":
    main()
